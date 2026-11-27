"""Shared local auditing workspace for HTTP and MCP. No skill-file writes.

Records use atomic replacement under a process-shared file lock. Discovery roots
are read-only registrations, deliberately separate from manager path guards.
"""
from __future__ import annotations

from skylls.statedir import ensure_private_dir

import copy
import fcntl
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

from skylls import review_pages, stage, verdicts, safefs
from skylls.inventory import Root, build_inventory, default_roots
from skylls.scanner import FileDescriptor, FileType
from skylls.inventory import _skill_row
from skylls.workspace_files import SKIP_DIRS, fingerprint, read_file, save_version, archived_files, read_archived
from skylls import workspace_usage


class ConflictError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def library_dir() -> Path:
    override = os.environ.get('SKYLLS_LIBRARY_DIR')
    if override:
        return Path(override).expanduser().resolve()
    data_home = Path(os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local/share')).expanduser()
    if not data_home.is_absolute():
        data_home = Path.home() / '.local/share'
    return data_home / 'skylls'


def empty_review():
    return {'revision': 0, 'mark': None, 'notes': '', 'tags': [], 'findings': []}


def aliases_for(rows):
    candidates = {}
    for row in rows:
        candidates.setdefault(row['legacy_id'], []).append(row['id'])
    # Old project-relative IDs can collide. Do not invent an association.
    return {key: values[0] for key, values in candidates.items() if len(values) == 1}


def _default():
    return {'schema': 1, 'revision': 0, 'sets': [], 'sources': [], 'reviews': {}, 'locations': {}, 'presentations': [], 'requests': [], 'usage_enabled': False, 'coverage': {}, 'usage_status': 'idle', 'imported_pages': [], 'projects': [], 'usage_refresh': {'status': 'idle', 'last_success': None, 'error': None, 'sources': {}}}


def _strings(value, field):
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ValueError(f'{field} must be a list of strings')
    return list(dict.fromkeys(value))


def _text(value, field, limit=100_000):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f'{field} must be text of at most {limit} characters')
    return value


def validate_rules(rules):
    if not isinstance(rules, dict):
        raise ValueError('rules must be an object')
    result = {}
    allowed = {'text', 'folder', 'sources', 'installation', 'verdicts', 'tags', 'findings', 'usage'}
    if set(rules) - allowed:
        raise ValueError('unknown search rule')
    for key, value in rules.items():
        result[key] = _text(value, key, 1000) if key in ('text', 'folder') else _strings(value, key)
    return result


def matches(row, rules, findings):
    text = rules.get('text', '').strip().lower()
    if text and text not in f"{row['name']} {row.get('description', '')}".lower():
        return False
    folder = rules.get('folder', '').rstrip('/')
    if folder and row['path'] != folder and not row['path'].startswith(folder + '/'):
        return False
    verdict = row['review']['mark'] or ('needs-review' if row['previous_review'] else 'unreviewed')
    for key, value in [('sources', row['source']), ('installation', row['installation']), ('verdicts', verdict)]:
        if rules.get(key) and value not in rules[key]:
            return False
    if rules.get('tags') and not set(rules['tags']).intersection(row.get('tags', []) + row['review']['tags']):
        return False
    if rules.get('findings') and not any(value == 'any' and row['finding_count'] > 0 or any(f['category'] == value and row['id'] in f['members'] and f['state'] == 'open' for f in findings) for value in rules['findings']):
        return False
    usage = row['usage']
    if rules.get('usage'):
        projection = workspace_usage.usage_projection(usage)
        if not any((value == 'unavailable' and not projection['complete']) or (value == 'used' and (projection['total'] or 0) > 0) or (value == 'unused' and projection['complete'] and projection['total'] == 0) for value in rules['usage']):
            return False
    return True


def members(review_set, rows, findings):
    if review_set['kind'] == 'fixed':
        return review_set['ids']
    return [item for item in dict.fromkeys([row['id'] for row in rows if not row.get('missing') and matches(row, review_set['rules'], findings)] + review_set['pinned']) if item not in review_set['excluded']]


class Workspace:
    def __init__(self, inventory_provider: Callable | None = None, findings_provider: Callable | None = None, directory: Path | None = None):
        self.directory = directory or library_dir()
        self.inventory_provider = inventory_provider or build_inventory
        self.findings_provider = findings_provider or (lambda: [])
        self._thread_lock = threading.RLock()
        self._jobs: dict[str, threading.Event] = {}

    def read(self):
        try:
            text = safefs.read_text(self.directory / 'workspace.json', encoding='utf-8')
        except FileNotFoundError:
            return _default()
        except safefs.SafeFSError as exc:
            if isinstance(exc.__cause__, FileNotFoundError):
                return _default()
            raise ValueError('Workspace store is not a regular file; it has not been overwritten') from exc
        record = json.loads(text)
        if not isinstance(record, dict) or record.get('schema') != 1 or any(key not in record for key in _default() if key not in ('projects', 'usage_refresh')):
            raise ValueError('Workspace store is invalid; it has not been overwritten')
        record.setdefault('projects', [])
        record.setdefault('usage_refresh', {'status': record['usage_status'], 'last_success': None, 'error': None, 'sources': {}})
        if any(not isinstance(record[key], list) for key in ('sets', 'sources', 'presentations', 'requests', 'projects', 'imported_pages')) or any(not isinstance(record[key], dict) for key in ('reviews', 'locations', 'coverage')) or type(record['revision']) is not int or type(record['usage_enabled']) is not bool:
            raise ValueError('Workspace store has invalid fields; it has not been overwritten')
        return record

    def register_project(self, project=None):
        path = str((project or Path.cwd()).resolve())
        if path not in self.read()['projects']:
            with self.transaction() as state:
                if path not in state['projects']:
                    state['projects'].append(path)
        for source in self.read()['sources']:
            self.start_scan(source['id'])

    @contextmanager
    def transaction(self):
        ensure_private_dir(self.directory)
        with self._thread_lock, (self.directory / 'workspace.lock').open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            try:
                state = self.read()
                yield state
                state['revision'] += 1
                handle, temp = tempfile.mkstemp(dir=self.directory, prefix='.workspace-')
                try:
                    with os.fdopen(handle, 'w', encoding='utf-8') as out:
                        json.dump(state, out); out.flush(); os.fsync(out.fileno())
                    os.replace(temp, self.directory / 'workspace.json')
                finally:
                    if os.path.exists(temp):
                        os.unlink(temp)
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)

    def _legacy(self, state):
        """Read existing pages without changing their original files or verdicts."""
        warnings = []
        try:
            pages = review_pages.get_pages()['pages']
            for index, page in enumerate(pages):
                page_id = 'legacy-' + page['id']
                if page_id in state['imported_pages']:
                    continue
                state['sets'].append({'id': page_id, 'name': f'Saved review {index + 1}', 'purpose': 'Imported saved review page', 'notes': '', 'kind': 'fixed', 'ids': page['ids'], 'rules': {}, 'pinned': [], 'excluded': [], 'revision': 1, 'created_at': page['created_at'], 'updated_at': page['updated_at'], 'author': 'Previous review'})
                state['imported_pages'].append(page_id)
        except (OSError, ValueError):
            warnings.append('Previous review pages could not be read. They have not been changed.')
        return warnings

    def _rows(self, state):
        rows = [copy.deepcopy(row) for row in self.inventory_provider() if row.get('kind') == 'skill']
        extra_roots = [root for project in state['projects'] for root in default_roots(Path(project)) if root.scope == 'project']
        if extra_roots:
            rows.extend(row for row in build_inventory(extra_roots, include_plugins=False, include_configs=False) if row['kind'] == 'skill')
        for row in rows:
            row.update(installed=True, discovery='Automatic source')
        unique = {}
        for row in rows:
            unique.setdefault(str(safefs.abspath(row['path'])), row)
        rows = list(unique.values())
        seen = set(unique)
        for source in state['sources']:
            for saved in source.get('rows', []):
                lexical = safefs.abspath(saved['path'])
                if safefs.is_symlink(lexical) or not safefs.is_dir(lexical):
                    continue
                path = str(lexical)
                if path in seen:
                    continue
                seen.add(path)
                rows.append(dict(saved, installed=False, discovery='Added folder'))
        for row in rows:
            row['legacy_id'] = row['id']
            row['path'] = str(safefs.abspath(row['path']))
            row['id'] = 'skill:' + hashlib.sha256(row['path'].encode()).hexdigest()[:24]
        return rows

    def snapshot(self, period='all'):
        state = self.read()
        warnings = self._legacy(state)
        if workspace_usage.unqualified_evidence(self.directory):
            warnings.append('Previous unqualified usage evidence is preserved separately and excluded from invocation counts after refresh.')
        rows = self._rows(state)
        aliases = aliases_for(rows)
        findings = self.findings_provider()
        findings = [copy.deepcopy(item) for item in findings if isinstance(item, dict)]
        legacy = {}
        try:
            legacy = verdicts.get_verdicts()['verdicts']
        except (OSError, ValueError):
            warnings.append('Previous verdicts could not be read.')
        for row in rows:
            directory = Path(row['path'])
            version, error, _ = fingerprint(directory)
            review = copy.deepcopy(state['reviews'].get(version, empty_review())) if version else empty_review()
            previous = state['locations'].get(row['path'], [])
            previous_review = any(item != version for item in previous) or row['id'] in legacy or row['legacy_id'] in legacy
            if version in state['reviews']:
                previous_review = False
            row.update(fingerprint=version, version_error=error, missing=not (directory / 'SKILL.md').is_file(), review=review, previous_review=previous_review)
            row['finding_count'] = sum(item['state'] == 'open' and (row['id'] in item['members'] or row['legacy_id'] in item['members']) for item in findings) + len(review['findings'])
        for finding in findings:
            finding['members'] = [aliases.get(value, value) for value in finding['members']]
        installed = [row for row in rows if row['installed'] and not row['missing']]
        for row in rows:
            same_name = [item for item in installed if item['name'] == row['name']]
            exact = row['fingerprint'] and any(item['fingerprint'] == row['fingerprint'] for item in installed)
            row['installation'] = 'exact' if exact else 'unknown' if not row['fingerprint'] or any(not item['fingerprint'] for item in same_name) else 'different' if same_name else 'none'
            row['copies'] = sum(item['fingerprint'] == row['fingerprint'] for item in rows) if row['fingerprint'] else 0
        # The index thread may have settled after the first read. Usage counts
        # and coverage must come from the same state as the refresh status,
        # and live-set membership reads those counts.
        refresh = self.usage_refresh(state)
        if refresh.get('status') != state['usage_refresh'].get('status') or refresh.get('job_id') != state['usage_refresh'].get('job_id'):
            state = self.read()
            refresh = self.usage_refresh(state)
        usage, coverage = workspace_usage.summary(self.directory, rows, state['usage_enabled'], period, state['coverage'])
        for row in rows:
            row['usage'] = usage[row['id']]
        sets = copy.deepcopy(state['sets'])
        for item in sets:
            for field in ('ids', 'pinned', 'excluded'):
                item[field] = [aliases.get(value, value) for value in item[field]]
            item['ids'] = members(item, rows, findings)
        sources = []
        plugin_roots = [Root(Path.home() / '.claude/plugins', 'plugin', 'global'),
                        Root(Path.home() / '.codex/plugins', 'codex', 'global'),
                        Root(Path.home() / '.grok/marketplace-cache', 'grok', 'global')]
        for root in default_roots() + plugin_roots:
            source_id = 'auto-' + hashlib.sha256(str(root.path).encode()).hexdigest()[:16]
            count = sum(row['source'] == root.source and (Path(row['path']) == root.path or root.path in Path(row['path']).parents) for row in installed)
            sources.append({'id': source_id, 'path': str(root.path), 'source': root.source, 'automatic': True, 'status': 'ready' if root.path.is_dir() else 'absent', 'count': count, 'scanned_at': None, 'errors': []})
        for source in state['sources']:
            sources.append({key: value for key, value in source.items() if key != 'rows'})
        presentations = copy.deepcopy(state['presentations'])
        requests = copy.deepcopy(state['requests'])
        by_id = {row['id']: row for row in rows}
        for request in requests:
            if any(target['id'] not in by_id or by_id[target['id']]['fingerprint'] != target['fingerprint'] for target in request['targets']):
                request['status'] = 'stale'
        from skylls import usage as legacy_usage
        if legacy_usage._db_path().exists():
            warnings.append('Legacy aggregate usage is preserved in its project cache and kept separate from native invocation counts. It is not added to imported history.')
        if not state['usage_enabled'] and legacy_usage._opt_in_marker().exists():
            warnings.append('A previous usage opt-in belongs to a project cache and cannot be associated with this shared library. Collection remains off; enable it explicitly here. Previous data has not been changed.')
        if refresh['status'] == 'scanning':
            warnings.append('Local usage history is being indexed. Existing counts remain visible.')
        return {'revision': state['revision'], 'rows': rows, 'sets': sets, 'sources': sources, 'presentations': presentations, 'requests': requests, 'findings': findings, 'usage_enabled': state['usage_enabled'], 'coverage': coverage, 'warnings': warnings, 'usage_refresh': refresh}

    def detail(self, row_id, period='all'):
        snapshot = self.snapshot(period)
        row = next((item for item in snapshot['rows'] if item['id'] == row_id), None)
        if row is None:
            raise KeyError('Unknown skill location')
        _, _, files = fingerprint(Path(row['path']))
        try:
            content, error = read_file(row, 'SKILL.md'), None
        except (ValueError, OSError):
            content, error = '', 'Skill content could not be read'
        state = self.read()
        previous = [{'fingerprint': value, 'review': state['reviews'][value], 'files': list(archived_files(self.directory, value))} for value in state['locations'].get(row['path'], []) if value != row['fingerprint'] and value in state['reviews']]
        return {'row': row, 'content': content, 'files': files, 'read_error': error, 'copies': [item for item in snapshot['rows'] if item['name'] == row['name']], 'previous': previous}

    def file(self, row_id, relative, version=None):
        row = next((item for item in self._rows(self.read()) if item['id'] == row_id), None)
        if row is None:
            raise KeyError('Unknown skill location')
        if version:
            if version not in self.read()['locations'].get(row['path'], []):
                raise ValueError('This reviewed version does not belong to the selected location')
            return {'content': read_archived(self.directory, version, relative)}
        return {'content': read_file(row, relative)}

    def command(self, command, period='all', author='You'):
        if not isinstance(command, dict):
            raise ValueError('A command object is required')
        action = command.get('action')
        if action == 'source.refresh':
            for source in self.read()['sources']:
                self.start_scan(source['id'])
            return self.snapshot(period)
        if action == 'usage.refresh':
            self.start_usage_refresh()
            return self.snapshot(period)
        if action == 'source.scan':
            source_id = command.get('id')
            if isinstance(source_id, str) and source_id.startswith('auto-'):
                return self.snapshot(period)
            self.start_scan(source_id)
            return self.snapshot(period)
        if action == 'source.stop':
            with self.transaction() as state:
                source = next((item for item in state['sources'] if item['id'] == command.get('id')), None)
                if source is None:
                    raise KeyError('Unknown scan source')
                source['status'] = 'stopped'
                if source['id'] in self._jobs:
                    self._jobs[source['id']].set()
            return self.snapshot(period)
        snapshot = self.snapshot(period)
        by_id = {row['id']: row for row in snapshot['rows']}
        new_source = None
        with self.transaction() as state:
            self._legacy(state)
            aliases = aliases_for(snapshot['rows'])
            for review_set in state['sets']:
                for field in ('ids', 'pinned', 'excluded'):
                    review_set[field] = [aliases.get(value, value) for value in review_set[field]]
            if action in ('source.add', 'source.update'):
                raw = _text(command.get('path'), 'path', 4096).strip()
                path = Path(raw).expanduser()
                if not path.is_absolute():
                    raise ValueError('Use an absolute folder or SKILL.md path')
                if path.name == 'SKILL.md' and path.is_file():
                    path = path.parent
                if not path.is_dir():
                    raise ValueError('The folder does not exist or is not readable')
                path = safefs.abspath(path)
                old = next((item for item in state['sources'] if item['id'] == command.get('id')), None) if action == 'source.update' else next((item for item in state['sources'] if item['path'] == str(path)), None)
                if action == 'source.update' and old is None:
                    raise KeyError('Unknown added scan source')
                new_source = old['id'] if old else uuid4().hex
                if old:
                    old.update(path=str(path), status='pending')
                if not old:
                    state['sources'].append({'id': new_source, 'path': str(path), 'source': 'local', 'automatic': False, 'status': 'pending', 'count': 0, 'scanned_at': None, 'errors': [], 'rows': []})
            elif action == 'set.save':
                existing = next((item for item in state['sets'] if item['id'] == command.get('id')), None)
                if command.get('id') and existing is None:
                    raise KeyError('Unknown review set')
                if existing and existing['revision'] != command.get('expected_revision'):
                    raise ConflictError('This set changed. Your draft is kept. Reload its latest revision before saving.')
                name = _text(command.get('name'), 'name', 120).strip()
                if not name:
                    raise ValueError('Set name is required')
                kind = command.get('kind', existing['kind'] if existing else 'fixed')
                if kind not in ('fixed', 'live') or existing and existing['kind'] != kind:
                    raise ValueError('Set type must be fixed or live and cannot change after creation')
                ids = _strings(command.get('ids', existing['ids'] if existing else []), 'ids')
                allowed = set(by_id) | set(existing['ids'] if existing else [])
                if set(ids) - allowed:
                    raise ValueError('Set contains unknown inventory locations')
                record = {'id': existing['id'] if existing else uuid4().hex, 'name': name, 'kind': kind, 'purpose': _text(command.get('purpose', existing['purpose'] if existing else ''), 'purpose'), 'notes': _text(command.get('notes', existing['notes'] if existing else ''), 'notes'), 'ids': ids, 'rules': validate_rules(command.get('rules', existing['rules'] if existing else {})), 'pinned': existing['pinned'] if existing else [], 'excluded': existing['excluded'] if existing else [], 'revision': existing['revision'] + 1 if existing else 1, 'updated_at': now(), 'author': author}
                if existing:
                    state['sets'][state['sets'].index(existing)] = record
                else:
                    state['sets'].append(record)
            elif action == 'set.members':
                review_set = next((item for item in state['sets'] if item['id'] == command.get('id')), None)
                if review_set is None:
                    raise KeyError('Unknown review set')
                if review_set['revision'] != command.get('expected_revision'):
                    raise ConflictError('This set changed. Reload its latest revision before changing membership.')
                ids = _strings(command.get('ids'), 'ids')
                adding = command.get('operation') == 'add'
                if command.get('operation') not in ('add', 'remove'):
                    raise ValueError('operation must be add or remove')
                if adding and set(ids) - set(by_id):
                    raise ValueError('Unknown inventory locations')
                key = 'ids' if review_set['kind'] == 'fixed' else 'pinned' if adding else 'excluded'
                if adding or key == 'excluded':
                    review_set[key] = list(dict.fromkeys(review_set[key] + ids))
                else:
                    review_set[key] = [item for item in review_set[key] if item not in ids]
                if review_set['kind'] == 'live':
                    opposite = 'excluded' if adding else 'pinned'
                    review_set[opposite] = [item for item in review_set[opposite] if item not in ids]
                review_set.update(revision=review_set['revision'] + 1, author=author, updated_at=now())
            elif action == 'review.save':
                row = by_id.get(command.get('id'))
                if row is None:
                    raise KeyError('Unknown skill location')
                version, _, _ = fingerprint(Path(row['path']))
                if not version or command.get('fingerprint') != version:
                    raise ConflictError('Skill changed. Your draft is kept. Review the current version first.')
                current = state['reviews'].get(version, empty_review())
                if current['revision'] != command.get('expected_revision'):
                    raise ConflictError('This review changed. Your draft is kept. Load the latest revision before saving.')
                save_version(Path(row['path']), version, self.directory)
                review = command.get('review')
                if not isinstance(review, dict) or review.get('mark') not in ('keep', 'delete', None):
                    raise ValueError('Review requires keep, delete, or null mark')
                # An agent can contribute findings/notes but cannot overwrite owner verdicts.
                if author != 'You' and review.get('mark', current['mark']) != current['mark']:
                    raise ValueError('Agent proposals cannot change the owner verdict')
                state['reviews'][version] = {**current, 'revision': current['revision'] + 1, 'mark': review.get('mark', current['mark']), 'notes': _text(review.get('notes', current['notes']), 'notes'), 'tags': _strings(review.get('tags', current['tags']), 'tags'), 'updated_at': now()}
                for location in snapshot['rows']:
                    if location['fingerprint'] == version:
                        state['locations'][location['path']] = list(dict.fromkeys(state['locations'].get(location['path'], []) + [version]))
            elif action == 'finding.add':
                row = by_id.get(command.get('id'))
                if row is None or not row['fingerprint']:
                    raise ValueError('A readable skill version is required')
                if command.get('fingerprint') != row['fingerprint']:
                    raise ConflictError('Skill version changed')
                current = state['reviews'].setdefault(row['fingerprint'], empty_review())
                current['findings'].append({'id': uuid4().hex, 'author': author, 'title': _text(command.get('title'), 'title', 300), 'detail': _text(command.get('detail'), 'detail'), 'proposal': _text(command.get('proposal', ''), 'proposal')})
                current['revision'] += 1
            elif action == 'request.create':
                review_set = next((item for item in state['sets'] if item['id'] == command.get('set_id')), None)
                if review_set is None:
                    raise KeyError('Unknown review set')
                if review_set['revision'] != command.get('expected_revision'):
                    raise ConflictError('Set changed; refresh the request summary before sending')
                ids = _strings(command.get('ids'), 'ids')
                allowed = members(review_set, snapshot['rows'], snapshot['findings'])
                if not ids or set(ids) - set(allowed):
                    raise ValueError('Select available locations from this set')
                instruction = _text(command.get('instruction'), 'instruction').strip()
                if not instruction:
                    raise ValueError('Instruction is required')
                versions = command.get('versions')
                if not isinstance(versions, dict):
                    raise ValueError('Reviewed versions are required')
                targets = []
                for row_id in ids:
                    row = by_id.get(row_id)
                    if not row:
                        raise ConflictError('A selected location is no longer available')
                    version, _, _ = fingerprint(Path(row['path']))
                    if not version or versions.get(row_id) != version:
                        raise ConflictError('Selected skill changed; review its current version before sending')
                    targets.append({key: row[key] for key in ('id', 'name', 'path')} | {'fingerprint': version, 'mark': state['reviews'].get(version, empty_review())['mark']})
                state['requests'].append({'id': uuid4().hex, 'set_id': review_set['id'], 'set_name': review_set['name'], 'set_snapshot': copy.deepcopy(review_set), 'instruction': instruction, 'targets': targets, 'status': 'waiting', 'created_at': now()})
            elif action == 'request.acknowledge':
                request = next((item for item in state['requests'] if item['id'] == command.get('id')), None)
                if request is None:
                    raise KeyError('Unknown action request')
                if any(target['id'] not in by_id or by_id[target['id']]['fingerprint'] != target['fingerprint'] for target in request['targets']):
                    raise ConflictError('Request is stale; target content changed')
                request.update(status='acknowledged', acknowledgement=_text(command.get('message', ''), 'message'), acknowledged_at=now(), acknowledged_by=author)
            elif action == 'usage.configure':
                if not isinstance(command.get('enabled'), bool):
                    raise ValueError('enabled must be a boolean')
                state['usage_enabled'] = command['enabled']
                if not command['enabled']:
                    state['usage_status'] = 'idle'
                    state['usage_refresh'].update(status='disabled', job_id=None, error=None)
            else:
                raise ValueError('Unknown workspace action')
        if new_source:
            self.start_scan(new_source)
        if action == 'usage.configure' and command['enabled']:
            self.start_usage_refresh()
        return self.snapshot(period)

    def usage_refresh(self, state=None):
        state = state or self.read()
        result = copy.deepcopy(state['usage_refresh'])
        if result['status'] != 'scanning':
            return result
        # A kernel-held lease is released on crash, unlike a stale PID marker.
        # The snapshot passed in here can be stale: the index thread may have
        # already settled and released the lease. Re-read before calling that
        # an interruption.
        lease = self.directory / 'usage.lock'
        held = False
        if lease.exists():
            with lease.open('r') as stream:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    held = True
                else:
                    fcntl.flock(stream, fcntl.LOCK_UN)
        if held:
            return result
        fresh = copy.deepcopy(self.read()['usage_refresh'])
        if fresh.get('status') != 'scanning':
            return fresh
        fresh.update(status='interrupted', error='Indexing was interrupted. Retry to continue.')
        return fresh

    def start_usage_refresh(self):
        if not self.read()['usage_enabled']:
            return
        ensure_private_dir(self.directory)
        stream = (self.directory / 'usage.lock').open('a')
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stream.close()
            return
        job = uuid4().hex
        with self.transaction() as state:
            if not state['usage_enabled']:
                stream.close()
                return
            state['usage_status'] = 'scanning'
            state['usage_refresh'].update(status='scanning', job_id=job, started_at=now(), error=None)
        threading.Thread(target=self._index_usage, args=(stream, job), daemon=True).start()

    def _index_usage(self, lease=None, job=None):
        if lease is None:
            self.start_usage_refresh()
            return
        def progress(source, coverage, failed):
            with self.transaction() as state:
                if not state['usage_enabled'] or state['usage_refresh'].get('job_id') != job:
                    return
                previous = state['usage_refresh']['sources'].get(source, {})
                state['usage_refresh']['sources'][source] = {
                    'status': 'failed' if failed else 'ready',
                    'last_success': previous.get('last_success') if failed else now(),
                    'error': 'Some local records could not be indexed. Retry after checking source access.' if failed else None}
                if not failed:
                    state['coverage'][source] = coverage
        try:
            coverage = workspace_usage.refresh(self.directory, progress=progress, job=job)
            with self.transaction() as state:
                if state['usage_enabled'] and state['usage_refresh'].get('job_id') == job:
                    failed = any(item['status'] == 'failed' for item in state['usage_refresh']['sources'].values())
                    state['usage_status'] = 'failed' if failed else 'ready'
                    state['usage_refresh'].update(status=state['usage_status'], error='Some sources failed. Previous valid evidence is preserved.' if failed else None)
                    if not failed:
                        state['coverage'] = coverage
                        state['usage_refresh']['last_success'] = now()
        except (OSError, ValueError, sqlite3.Error):
            with self.transaction() as state:
                if state['usage_enabled'] and state['usage_refresh'].get('job_id') == job:
                    state['usage_status'] = 'failed'
                    state['usage_refresh'].update(status='failed', error='Local usage indexing failed. Previous valid evidence is preserved; retry to continue.')
        finally:
            lease.close()
            # A disable/re-enable invalidates this job. Start the requested fresh
            # scan once its canceled predecessor has released the shared lease.
            state = self.read()
            if state['usage_enabled'] and state['usage_refresh'].get('job_id') != job:
                self.start_usage_refresh()

    def start_scan(self, source_id):
        with self.transaction() as state:
            source = next((item for item in state['sources'] if item['id'] == source_id), None)
            if source is None:
                raise KeyError('Unknown scan source')
            if source['status'] == 'scanning' and source.get('pid'):
                try:
                    os.kill(source['pid'], 0)
                    return
                except ProcessLookupError:
                    pass
            job_id = uuid4().hex
            source.update(status='scanning', job_id=job_id, pid=os.getpid(), errors=[])
            root = Path(source['path'])
        event = threading.Event()
        self._jobs[source_id] = event
        threading.Thread(target=self._scan, args=(source_id, job_id, root, event), daemon=True).start()

    def _scan(self, source_id, job_id, root, stop):
        rows, errors = [], []
        try:
            def on_error(error):
                errors.append(f'Could not read {error.filename}')
            for index, (base, dirs, files) in enumerate(safefs.walk(root)):
                if stop.is_set():
                    break
                if index % 100 == 0:
                    current = next(item for item in self.read()['sources'] if item['id'] == source_id)
                    if current.get('job_id') != job_id or current['status'] != 'scanning':
                        return
                dirs[:] = sorted((path for path in dirs if path.name not in SKIP_DIRS and not safefs.is_symlink(path)), key=lambda path: path.name)
                if not any(path.name == 'SKILL.md' for path in files):
                    continue
                directory = safefs.abspath(base)
                if safefs.is_symlink(directory) or safefs.is_symlink(directory / 'SKILL.md'):
                    errors.append(f'Skipped symbolic-link skill at {directory}')
                    continue
                local = hashlib.sha256(str(directory).encode()).hexdigest()[:24]
                row = _skill_row(FileDescriptor(directory, directory.name, FileType.SKILL), 'local', 'global', local)
                row['id'] = 'local:skill:' + local
                rows.append(row)
            with self.transaction() as state:
                source = next(item for item in state['sources'] if item['id'] == source_id)
                if source.get('job_id') != job_id or source['status'] == 'stopped':
                    return
                # A partial/stopped scan never silently drops previously found locations.
                if stop.is_set() or errors:
                    old = {row['id']: row for row in source['rows']}
                    old.update({row['id']: row for row in rows}); rows = list(old.values())
                source.update(rows=rows, count=len(rows), errors=errors, status='stopped' if stop.is_set() else 'partial' if errors else 'ready', scanned_at=now())
        except (OSError, ValueError):
            with self.transaction() as state:
                source = next(item for item in state['sources'] if item['id'] == source_id)
                if source.get('job_id') == job_id:
                    source.update(status='failed', errors=['Folder scan failed. Previous results are preserved.'])

    def present(self, view, title=None, set_id=None):
        """Persist agent presentation without changing browser selection."""
        with self.transaction() as state:
            page = {'id': uuid4().hex, 'title': title or view['kind'].replace('_', ' ').title(), 'view': view, 'created_at': now()}
            if set_id:
                page['set_id'] = set_id
            state['presentations'].append(page)
        return page['id']
