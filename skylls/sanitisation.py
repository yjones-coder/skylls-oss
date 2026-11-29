"""Deterministic, local sanitisation. Inventory locations are never action authority.

Every write uses a stored preview, fresh preconditions and a recoverable journal.
Symlinks are objects to unlink, never recursive deletion targets.
"""
from __future__ import annotations

from skylls import safefs
from skylls.statedir import ensure_private_dir, lock_exclusive, read_text as read_state_text, write_text as write_state_text

import copy
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import yaml
try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib

from skylls.workspace import ConflictError, library_dir, now
from skylls.workspace_files import fingerprint, SKIP_DIRS
from skylls import verdicts

HARNESSES = ('codex', 'claude', 'grok', 'hermes')


def lexical(path):
    return Path(os.path.abspath(os.path.expanduser(str(path))))


def signature(path):
    """Hash an object's complete bytes and link text without following links."""
    path = Path(path)
    digest = hashlib.sha256()
    def visit(item, relative):
        info = item.lstat()
        digest.update(json.dumps([relative, stat.S_IMODE(info.st_mode), stat.S_IFMT(info.st_mode)]).encode())
        if item.is_symlink():
            digest.update(os.readlink(item).encode())
        elif safefs.is_dir(item):
            for child in sorted(safefs.iterdir(item)):
                visit(child, relative + '/' + child.name)
        elif safefs.is_file(item):
            digest.update(safefs.read_bytes(item, allow_hardlink=True))
        else:
            raise ValueError('Special files cannot be repaired')
    try:
        visit(path, '')
    except FileNotFoundError:
        return None
    return digest.hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(value, out)
            out.flush(); os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def disable_content(path, harness, items):
    """Generate native settings edits without changing caches or unrelated values."""
    content = safefs.read_text(path) if safefs.exists(path) else ''
    if harness == 'claude':
        cfg = json.loads(content or '{}')
        overrides = cfg.setdefault('skillOverrides', {})
        for item in items:
            name = (item['plugin'] + ':' if item['plugin'] else '') + item['name']
            overrides[name] = 'off'
        return json.dumps(cfg, indent=2) + '\n'
    if harness == 'codex':
        for item in items:
            content += '\n[[skills.config]]\npath = ' + json.dumps(str(Path(item['path']) / 'SKILL.md')) + '\nenabled = false\n'
        tomllib.loads(content)  # Inline skills tables cannot always be safely extended.
        return content
    if harness == 'grok':
        cfg = tomllib.loads(content)
        names = list(dict.fromkeys(cfg.get('skills', {}).get('disabled', []) + [item['name'] for item in items]))
        lines = content.splitlines(keepends=True)
        start = next((i for i, line in enumerate(lines) if re.fullmatch(r'\s*\[skills\]\s*(?:#.*)?', line.strip())), None)
        if start is None:
            content += '\n[skills]\ndisabled = ' + json.dumps(names) + '\n'
        else:
            end = next((i for i in range(start + 1, len(lines)) if re.match(r'\s*\[', lines[i])), len(lines))
            field = next((i for i in range(start + 1, end) if re.match(r'\s*disabled\s*=', lines[i])), None)
            replacement = 'disabled = ' + json.dumps(names) + '\n'
            if field is None:
                lines.insert(start + 1, replacement)
            else:
                finish = field + 1
                while finish <= end:
                    try:
                        value = tomllib.loads(''.join(lines[field:finish]))
                        if set(value) == {'disabled'}:
                            break
                    except ValueError:
                        pass
                    finish += 1
                if finish > end:
                    raise ValueError('Existing disabled setting needs manual review')
                lines[field:finish] = [replacement]
            content = ''.join(lines)
        changed = tomllib.loads(content)
        expected = copy.deepcopy(cfg)
        expected.setdefault('skills', {})['disabled'] = names
        if changed != expected:
            raise ValueError('Native setting edit would change unrelated configuration')
        return content
    raise ValueError('Native removal control is not supported for this harness')


class Sanitisation:
    def __init__(self, directory=None, home=None, projects=(), installed=None):
        self.directory = Path(directory or library_dir())
        self.home = Path(home or Path.home())
        self.projects = [Path(p) for p in projects]
        self.installed = installed

    def read(self):
        try:
            state = json.loads(read_state_text(self.directory / 'sanitisation.json'))
        except FileNotFoundError:
            return {'schema': 1, 'revision': 0, 'expectations': [], 'targets': [], 'runs': [], 'plans': [], 'transactions': []}
        if not isinstance(state, dict) or state.get('schema') != 1 or any(key not in state for key in ('revision', 'expectations', 'targets', 'runs', 'plans', 'transactions')):
            raise ValueError('Unsupported sanitisation store; it has not been changed')
        return state

    @contextmanager
    def edit(self):
        ensure_private_dir(self.directory)
        with lock_exclusive(self.directory / 'sanitisation.lock'):
            state = self.read()
            yield state
            state['revision'] += 1
            atomic_json(self.directory / 'sanitisation.json', state)

    def harnesses(self):
        return list(self.installed) if self.installed is not None else [h for h in HARNESSES if shutil.which(h)]

    def config(self, base, harness):
        path = base / f'.{harness}' / ('config.yaml' if harness == 'hermes' else 'settings.json' if harness == 'claude' else 'config.toml')
        if not path.exists():
            return {}, path
        before = signature(path)
        content = safefs.read_text(path)
        if signature(path) != before:
            raise ConflictError('Configuration changed while reading')
        try:
            result = yaml.safe_load(content) if harness == 'hermes' else json.loads(content) if harness == 'claude' else tomllib.loads(content)
        except (RecursionError, MemoryError, OverflowError) as exc:
            raise ValueError(f'Invalid {harness} configuration') from exc
        if result is None:
            result = {}
        if not isinstance(result, dict):
            raise ValueError(f'Invalid {harness} configuration')
        for field in ('skills', 'compat', 'skillOverrides'):
            if field in result and not isinstance(result[field], dict):
                raise ValueError('Invalid skill configuration')
        skills = result.get('skills', {})
        for field in ('paths', 'ignore', 'disabled', 'external_dirs'):
            if field in skills and (not isinstance(skills[field], list) or not all(isinstance(value, str) for value in skills[field])):
                raise ValueError('Invalid skill path or disabled list')
        if 'config' in skills and (not isinstance(skills['config'], list) or not all(isinstance(value, dict) for value in skills['config'])):
            raise ValueError('Invalid skill configuration entries')
        if 'claude' in result.get('compat', {}) and not isinstance(result['compat']['claude'], dict):
            raise ValueError('Invalid compatibility configuration')
        return result, path

    def discover(self):
        exposures, errors, roots, configs = [], [], [], []
        installed = self.harnesses()
        if self.home == Path.home():
            for harness, variable in [('codex', 'CODEX_HOME'), ('grok', 'GROK_HOME'), ('hermes', 'HERMES_HOME'), ('claude', 'CLAUDE_CONFIG_DIR')]:
                if harness in installed and os.environ.get(variable) and lexical(os.environ[variable]) != self.home / ('.' + harness):
                    errors.append(harness + ': custom configuration home needs an explicit coverage adapter')
        settings = {}
        bases = [(self.home, 'global')] + [(p, 'project') for p in self.projects if p != self.home]
        for base, scope in bases:
            for harness in installed:
                try:
                    cfg, config_path = self.config(base, harness)
                    configs.append({'path': str(config_path), 'signature': signature(config_path)})
                    if harness == 'claude':
                        local_path = config_path.with_name('settings.local.json')
                        local_stamp = signature(local_path)
                        configs.append({'path': str(local_path), 'signature': local_stamp})
                        if local_path.exists():
                            local = json.loads(safefs.read_text(local_path))
                            if not isinstance(local, dict):
                                raise ValueError('Invalid local settings')
                            for key, value in local.items():
                                if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                                    cfg[key].update(value)
                                else:
                                    cfg[key] = value
                    settings[(str(base), harness)] = cfg
                except (OSError, ValueError, yaml.YAMLError, RecursionError, MemoryError, OverflowError) as exc:
                    errors.append(f'{harness} settings could not be checked at {base}: {type(exc).__name__}')
                    cfg = {}
                paths = [base / f'.{harness}' / 'skills']
                if harness == 'codex' or harness == 'grok' and scope == 'global':
                    paths.append(base / '.agents/skills')
                if harness == 'grok':
                    compat = cfg.get('compat', {}).get('claude', {}).get('skills', True)
                    if compat:
                        paths.append(base / '.claude/skills')
                    if scope == 'global':
                        paths.append(base / '.grok/bundled/skills')
                    paths.extend(lexical(p) for p in cfg.get('skills', {}).get('paths', []) if isinstance(p, str))
                    # Commands remain live discovery routes, including legacy markdown skills.
                    paths.extend([base / '.grok/commands', base / '.agents/commands'])
                if harness == 'claude':
                    paths.append(base / '.claude/commands')
                if harness == 'hermes':
                    if scope == 'global':
                        paths.extend(lexical(os.path.expandvars(p)) for p in cfg.get('skills', {}).get('external_dirs', []) if isinstance(p, str))
                    else:
                        paths.append(base / '.agents/skills')
                for path in paths:
                    roots.append({'path': str(lexical(path)), 'harness': harness, 'scope': scope, 'base': str(base), 'managed': False})
        # Only enabled installation records establish plugin membership. Cache presence does not.
        from skylls.scanner import scan_plugins, scan_codex_plugins, scan_grok_marketplace
        if self.home == Path.home():
            for harness, scanner in [('claude', scan_plugins), ('codex', scan_codex_plugins), ('grok', scan_grok_marketplace)]:
                if harness not in installed:
                    continue
                try:
                    for fd in scanner():
                        roots.append({'path': str(lexical(fd.path)), 'harness': harness, 'scope': 'global', 'managed': True, 'plugin': fd.plugin})
                    # Existing plugin scanners do not prove enablement/trust for all harness versions.
                    if (self.home / f'.{harness}/plugins').exists() or (self.home / f'.{harness}/marketplace-cache').exists():
                        errors.append(f'{harness}: plugin enablement/trust requires review; cached files alone are not availability evidence')
                except (OSError, ValueError):
                    errors.append(f'{harness}: plugin discovery could not be completed')
        seen = set()
        def walk(path, root, ancestors, depth=0):
            key = (str(path), root['harness'])
            if key in seen:
                return
            seen.add(key)
            try:
                # Follow only the final component of *path*. Children of a symlink
                # directory are walked on the dereferenced target so intermediate
                # components stay real.
                info = safefs.stat_path(path, follow=True)
                inode = (info.st_dev, info.st_ino)
                if inode in ancestors:
                    exposures.append(self.exposure(path, root, 'Cyclic link'))
                    return
                leaf = safefs.dereference_once(path) if safefs.is_symlink(path) else path
                if safefs.is_file(leaf):
                    if path.name == 'SKILL.md':
                        exposures.append(self.exposure(path.parent, root))
                    elif path.suffix == '.md' and 'commands' in path.parts:
                        exposures.append(self.exposure(path, root, 'Legacy command needs review'))
                    return
                if safefs.is_file(leaf / 'SKILL.md'):
                    exposures.append(self.exposure(path, root))
                    return
                if depth > 12:
                    errors.append(f'Discovery depth exceeded: {path}')
                    return
                for child in sorted(safefs.iterdir(leaf)):
                    if child.name in SKIP_DIRS or child.name.startswith('.') and child.name != '.system':
                        continue
                    next_path = (path / child.name) if leaf == path else child
                    walk(next_path, root, ancestors | {inode}, depth + 1)
            except (FileNotFoundError, RuntimeError, safefs.SafeFSError):
                if safefs.is_symlink(path):
                    exposures.append(self.exposure(path, root, 'Broken link'))
                elif depth == 0 and not safefs.exists(path):
                    return
                else:
                    errors.append(f'Location disappeared during scan: {path}')
            except OSError:
                errors.append(f'Cannot inspect location: {path}')
        for root in roots:
            walk(Path(root['path']), root, set())
        for item in exposures:
            effective_name = item.get('declared_name') or item['name']
            cfg = copy.deepcopy(settings.get((str(self.home), item['harness']), {}))
            if item['scope'] == 'project':
                project_cfg = settings.get((item['context'], item['harness']), {})
                for key, value in project_cfg.items():
                    if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                        cfg[key].update(value)
                    else:
                        cfg[key] = value
                if item['harness'] == 'hermes':
                    errors.append('Hermes project trust requires verification: ' + item['context'])
            if item['harness'] == 'codex':
                for rule in cfg.get('skills', {}).get('config', []):
                    if rule.get('name') == effective_name or rule.get('path') in (item['path'], str(Path(item['path']) / 'SKILL.md')):
                        item['disabled'] = rule.get('enabled') is False
            if item['harness'] == 'claude':
                item['disabled'] = cfg.get('skillOverrides', {}).get((item['plugin'] + ':' if item['plugin'] else '') + effective_name) == 'off'
            if item['harness'] == 'grok':
                skills = cfg.get('skills', {})
                item['disabled'] = effective_name in skills.get('disabled', []) or any(item['path'] == str(lexical(p)) or lexical(p) in Path(item['path']).parents for p in skills.get('ignore', []))
        if any(signature(Path(cfg['path'])) != cfg['signature'] for cfg in configs):
            errors.append('Harness configuration changed during discovery; run the check again')
        return exposures, errors, roots, configs

    def exposure(self, path, root, problem=None):
        version, error, _ = fingerprint(path)
        try:
            target = str(path.resolve(strict=True))
        except (OSError, RuntimeError):
            target = None
        declared_name = None
        if version and not problem:
            from skylls.skill_parser import parse_skill
            try:
                declared_name = parse_skill(path).name
            except (OSError, ValueError, TypeError):
                problem = 'Skill metadata could not be verified'
        return {'declared_name': declared_name, 'id': hashlib.sha256((root['harness'] + ':' + str(path)).encode()).hexdigest()[:24],
                'path': str(path), 'target': target, 'link': os.readlink(path) if path.is_symlink() else None,
                'name': path.stem if safefs.is_file(path) else path.name, 'harness': root['harness'],
                'scope': root['scope'], 'context': root.get('base', str(self.home)), 'managed': root['managed'] or '.system' in path.parts or 'bundled' in path.parts,
                'plugin': root.get('plugin'), 'fingerprint': version, 'problem': problem or error,
                'disabled': False}

    def import_records(self):
        records = verdicts.get_verdicts()['verdicts']
        groups = {}
        for record in records.values():
            if record.get('mark') not in ('keep', 'delete') or not record.get('path'):
                continue
            name = record.get('name') or Path(record['path']).name
            groups.setdefault(name, []).append(record)
        result = []
        for name, items in sorted(groups.items()):
            keeps = list(dict.fromkeys(str(lexical(r['path'])) for r in items if r['mark'] == 'keep'))
            result.append({'id': uuid4().hex, 'name': name, 'intent': 'keep' if keeps else 'retire',
                           'preferred': keeps[0] if len(keeps) == 1 else '', 'candidates': keeps,
                           'remove': list(dict.fromkeys(str(lexical(r['path'])) for r in items if r['mark'] == 'delete')),
                           'excluded': [], 'records': items})
        return result

    def view(self):
        state = self.read()
        return {**state, 'harnesses': self.harnesses(), 'import_preview': self.import_records()}

    def scan(self, state):
        exposures, errors, roots, configs = self.discover()
        rows = []
        for expected in state['expectations']:
            wanted = fingerprint(Path(expected['preferred']))[0] if expected['preferred'] else None
            related = [e for e in exposures if e['name'] == expected['name'] or e.get('declared_name') == expected['name'] or e['path'] in expected['remove'] or e['path'] == expected['preferred']]
            cells = {}
            for harness in state['targets']:
                evidence = [e for e in related if e['harness'] == harness]
                active = [e for e in evidence if not e['disabled']]
                if harness in expected['excluded']:
                    status = 'Excluded'
                elif harness not in self.harnesses():
                    status = 'Unverified'
                elif expected['intent'] == 'retire':
                    status = 'Unwanted copy' if active else 'Removed'
                elif not wanted:
                    status = 'Choose preferred version'
                elif any(e['problem'] for e in active):
                    status = 'Broken link' if any(e['link'] for e in active) else 'Unverified'
                elif any(e['path'] in expected['remove'] for e in active):
                    status = 'Unwanted copy'
                elif any(e['fingerprint'] != wanted for e in active):
                    status = 'Different version'
                elif any(e['fingerprint'] == wanted for e in active):
                    status = 'Available'
                else:
                    status = 'Missing'
                if errors and status in ('Available', 'Removed'):
                    status = 'Unverified'
                cells[harness] = {'status': status, 'evidence': evidence}
            rows.append({**expected, 'fingerprint': wanted, 'cells': cells})
        accounted = {e['path'] for row in rows for cell in row['cells'].values() for e in cell['evidence']}
        for item in exposures:
            if item['problem'] in ('Broken link', 'Cyclic link') and item['path'] not in accounted:
                errors.append(item['problem'] + ' without a checklist decision: ' + item['path'])
        return {'id': uuid4().hex, 'at': now(), 'rows': rows, 'errors': errors, 'roots': roots, 'configs': configs,
                'exposures': exposures, 'clean': bool(rows and state['targets']) and not errors and all(c['status'] in ('Available', 'Removed', 'Excluded') for r in rows for c in r['cells'].values())}

    def allowed(self, path, roots):
        path = lexical(path)
        for root in roots:
            base = Path(root['path'])
            if root['managed'] or not path.is_relative_to(base) or path == base:
                continue
            if any(part.startswith('.') for part in path.relative_to(base).parts):
                continue
            # Never mutate through a symlinked root or parent. Final links may be unlinked.
            if any(parent.is_symlink() for parent in [base, *path.parents] if parent == base or parent.is_relative_to(base)):
                continue
            return path
        raise ValueError(f'Location is not a writable skill location: {path}')

    def preview(self, state, ids):
        run = self.scan(state)
        operations, blocked = [], []
        native = {}
        chosen = set(ids)
        if chosen - {r['id'] for r in run['rows']}:
            raise ValueError('Unknown expectation')
        for row in run['rows']:
            if row['id'] not in chosen:
                continue
            for harness, cell in row['cells'].items():
                if cell['status'] in ('Excluded', 'Available', 'Removed'):
                    continue
                for item in cell['evidence']:
                    unwanted = row['intent'] == 'retire' or item['path'] in row['remove'] or bool(item['link'] and item['problem'])
                    if not unwanted or item['disabled']:
                        continue
                    if item['path'] == row['preferred'] and row['intent'] == 'keep':
                        blocked.append('A preferred copy is also marked for removal: ' + item['path']); continue
                    try:
                        if item['managed']:
                            if harness == 'hermes':
                                raise ValueError('Use Hermes native removal control for ' + item['path'])
                            if row['intent'] == 'keep':
                                raise ValueError('Managed duplicate needs a per-location decision: ' + item['path'])
                            native.setdefault(harness, []).append(item)
                            continue
                        path = self.allowed(item['path'], run['roots'])
                        operations.append({'kind': 'remove', 'path': str(path), 'before': signature(path), 'reason': row['name'] + ': remove unwanted location'})
                    except (ValueError, OSError) as exc:
                        blocked.append(str(exc))
                if row['intent'] != 'keep' or not row['fingerprint']:
                    if row['intent'] == 'keep':
                        blocked.append(row['name'] + ': choose a readable preferred version')
                    continue
                remaining = [e for e in cell['evidence'] if e['path'] not in row['remove'] and not e['problem'] and not e['disabled'] and e['fingerprint'] == row['fingerprint']]
                if remaining:
                    continue
                if cell['evidence'] and any(e['path'] not in row['remove'] and not (e['link'] and e['problem']) for e in cell['evidence']):
                    blocked.append(row['name'] + ': review existing locations before replacing them'); continue
                if harness == 'hermes':
                    blocked.append(row['name'] + ': Hermes link support needs verification'); continue
                # Use the normal user root, never a source-managed plugin cache.
                destination = self.home / ('.agents' if harness == 'codex' else '.' + harness) / 'skills' / row['name']
                try:
                    destination = self.allowed(destination, run['roots'])
                    before = signature(destination)
                    if before is not None and not any(op['path'] == str(destination) and op['kind'] == 'remove' for op in operations):
                        raise ValueError('Destination exists: ' + str(destination))
                    operations.append({'kind': 'link', 'path': str(destination), 'target': row['preferred'], 'source_before': signature(Path(row['preferred'])), 'source_version': row['fingerprint'], 'before': before, 'reason': row['name'] + ': make preferred version discoverable'})
                except (ValueError, OSError) as exc:
                    blocked.append(str(exc))
        for harness, items in native.items():
            try:
                _, path = self.config(self.home, harness)
                content = disable_content(path, harness, [{**item, 'name': item.get('declared_name') or item['name']} for item in items])
                for item in items:
                    for expected in state['expectations']:
                        if expected['intent'] == 'keep' and expected['preferred'] and Path(expected['preferred']).resolve() == Path(item['path']).resolve():
                            raise ValueError('Native disable would hide a kept source: ' + item['path'])
                cfg, _ = self.config(self.home, harness)
                previous = cfg.get('skillOverrides') if harness == 'claude' else cfg.get('skills', {}).get('disabled') if harness == 'grok' else None
                if harness == 'claude' and previous is not None and (not isinstance(previous, dict) or any(v not in ('on', 'off', 'name-only', 'user-invocable-only') for v in previous.values())):
                    raise ValueError('Skill override values need manual review')
                if harness == 'grok' and previous is not None and (not isinstance(previous, list) or not all(isinstance(v, str) for v in previous)):
                    raise ValueError('Disabled skill list needs manual review')
                operations.append({'kind': 'settings', 'path': str(path), 'harness': harness,
                                   'items': [{**{k: item[k] for k in ('path', 'plugin')}, 'name': item.get('declared_name') or item['name']} for item in items],
                                   'previous': previous, 'skills_table': 'skills' in cfg,
                                   'original_size': safefs.lstat(path).st_size if safefs.exists(path) else 0,
                                   'before': signature(path), 'reason': 'Disable managed skills through native harness settings'})
            except (OSError, ValueError) as exc:
                blocked.append(str(exc))
        for op in operations:
            if op['kind'] == 'remove' and not Path(op['path']).is_symlink():
                for expected in state['expectations']:
                    if expected['intent'] == 'keep' and expected['preferred']:
                        preferred = Path(expected['preferred']).resolve()
                        if preferred == Path(op['path']).resolve() or preferred.is_relative_to(Path(op['path']).resolve()):
                            blocked.append('Removal would destroy a kept source: ' + op['path'])
        unique = {(op['kind'], op['path']): op for op in operations}
        operations = list(unique.values())
        for op in operations:
            if op['kind'] == 'remove' and any(other['kind'] == 'link' and (lexical(other['target']) == lexical(op['path']) or lexical(other['target']).is_relative_to(lexical(op['path']))) for other in operations):
                blocked.append('Repair would remove a preferred source: ' + op['path'])
            op['parent'] = str(Path(op['path']).parent)
        return {'id': uuid4().hex, 'revision': state['revision'] + 1, 'created_at': now(), 'operations': operations,
                'blocked': sorted(set(blocked)), 'roots': run['roots'], 'configs': run['configs'], 'status': 'preview'}

    def operation_path(self, op, roots):
        if op['kind'] != 'settings':
            return self.allowed(op['path'], roots)
        _, path = self.config(self.home, op['harness'])
        if str(path) != op['path'] or path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            raise ValueError('Native settings path is not writable safely')
        return path

    def apply(self, state, plan_id):
        plan = next((p for p in state['plans'] if p['id'] == plan_id), None)
        if not plan or plan['status'] != 'preview' or plan['revision'] != state['revision']:
            raise ConflictError('Preview is stale. Build and approve a new preview.')
        if plan['blocked'] or not plan['operations']:
            raise ValueError('Resolve blocked repairs before applying this preview')
        for cfg in plan['configs']:
            if signature(Path(cfg['path'])) != cfg['signature']:
                raise ConflictError('Harness configuration changed; preview again')
        for op in plan['operations']:
            self.operation_path(op, plan['roots'])
            if signature(Path(op['path'])) != op['before']:
                raise ConflictError('A location changed; preview again')
            if op['kind'] == 'link' and (signature(Path(op['target'])) != op['source_before'] or fingerprint(Path(op['target']))[0] != op['source_version']):
                raise ConflictError('Preferred content changed; preview again')
        txn = {'id': uuid4().hex, 'at': now(), 'status': 'applying', 'operations': copy.deepcopy(plan['operations']), 'roots': plan['roots']}
        state['transactions'].append(txn)
        quarantine = self.directory / 'quarantine' / txn['id']
        quarantine.mkdir(parents=True)
        # Persist intent before any filesystem write, enabling restart recovery.
        atomic_json(self.directory / 'sanitisation.json', state)
        try:
            for index, op in enumerate(txn['operations']):
                path = Path(op['path'])
                op['backup'] = str(quarantine / str(index))
                op['started'] = True
                atomic_json(self.directory / 'sanitisation.json', state)
                self.operation_path(op, txn['roots'])
                if op['kind'] == 'remove':
                    if signature(path) != op['before']:
                        raise ConflictError('Location changed during repair')
                    # Rename is atomic; cross-device quarantine is refused without modifying source.
                    os.rename(path, op['backup'])
                    op['after'] = None
                elif op['kind'] == 'settings':
                    if signature(path) != op['before']:
                        raise ConflictError('Settings changed during repair')
                    path.parent.mkdir(parents=True, exist_ok=True)
                    content = disable_content(path, op['harness'], op['items'])
                    fd, name = tempfile.mkstemp(dir=path.parent)
                    temporary = Path(name)
                    try:
                        with os.fdopen(fd, 'w') as stream:
                            stream.write(content); stream.flush(); os.fsync(stream.fileno())
                        if path.exists():
                            os.chmod(temporary, stat.S_IMODE(safefs.lstat(path).st_mode))
                        op['after'] = signature(temporary)
                        atomic_json(self.directory / 'sanitisation.json', state)
                        os.replace(temporary, path)
                    finally:
                        temporary.unlink(missing_ok=True)
                else:
                    if path.exists() or path.is_symlink():
                        raise ConflictError('Destination changed during repair')
                    missing = []
                    parent = path.parent
                    while not parent.exists():
                        missing.append(str(parent)); parent = parent.parent
                    op['created_parents'] = missing
                    atomic_json(self.directory / 'sanitisation.json', state)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.symlink_to(op['target'], target_is_directory=True)
                    op['after'] = signature(path)
                op['done'] = True
                atomic_json(self.directory / 'sanitisation.json', state)
            txn['status'] = 'applied'
            plan['status'] = 'applied'
        except (OSError, ValueError) as exc:
            txn['status'] = 'interrupted'
            txn['error'] = str(exc)
            plan['status'] = 'interrupted'
        state['runs'].append(self.scan(state))
        return txn

    def undo(self, state, transaction_id):
        txn = next((t for t in state['transactions'] if t['id'] == transaction_id), None)
        if not txn or txn['status'] == 'undone':
            raise ValueError('No recoverable transaction')
        for op in reversed(txn['operations']):
            if not op.get('started') or op.get('undone'):
                continue
            path = self.operation_path(op, txn['roots'])
            backup = Path(op['backup'])
            if op['kind'] == 'remove':
                if not backup.exists() and not backup.is_symlink():
                    if signature(path) == op['before']:
                        continue
                    raise ConflictError('Backup missing; inspect transaction before recovery')
                if signature(path) is not None:
                    # A later link in this transaction may occupy this path until undone below.
                    link = next((x for x in txn['operations'] if x['kind'] == 'link' and x['path'] == str(path) and not x.get('undone')), None)
                    if not link or signature(path) != link.get('after'):
                        raise ConflictError('Undo would overwrite a changed location')
            elif op['kind'] == 'settings':
                if signature(path) not in (op.get('after'), op['before'], op.get('undo_after')):
                    raise ConflictError('Undo would overwrite changed settings')
            elif signature(path) is not None:
                if not path.is_symlink() or os.readlink(path) != op['target']:
                    raise ConflictError('Undo would overwrite a changed location')
        txn['status'] = 'undoing'
        atomic_json(self.directory / 'sanitisation.json', state)
        for op in reversed(txn['operations']):
            if not op.get('started') or op.get('undone'):
                continue
            path, backup = Path(op['path']), Path(op['backup'])
            if op['kind'] == 'link':
                if path.is_symlink():
                    path.unlink()
                for parent in op.get('created_parents', []):
                    try: Path(parent).rmdir()
                    except OSError: pass
            elif op['kind'] == 'settings':
                if signature(path) not in (op['before'], op.get('undo_after')):
                    if op['before'] is None:
                        path.unlink(missing_ok=True)
                    else:
                        content = safefs.read_text(path)
                        if op['harness'] == 'codex':
                            content = safefs.read_bytes(path, allow_hardlink=True)[:op['original_size']].decode()
                        elif op['harness'] == 'claude':
                            cfg = json.loads(content)
                            if op['previous'] is None:
                                cfg.pop('skillOverrides', None)
                            else:
                                cfg['skillOverrides'] = op['previous']
                            content = json.dumps(cfg, indent=2) + '\n'
                        else:
                            # Replace only the disabled list. All other TOML remains intact.
                            start = next(re.finditer(r'(?m)^\s*\[skills\]\s*(?:#.*)?$', content)).end()
                            field = re.search(r'(?m)^\s*disabled\s*=', content[start:])
                            if field is None:
                                raise ConflictError('Disabled setting disappeared during undo')
                            begin = start + field.start()
                            end = start + field.end()
                            while end <= len(content):
                                if end == len(content) or content[end - 1:end] == '\n':
                                    try:
                                        if set(tomllib.loads(content[begin:end])) == {'disabled'}:
                                            break
                                    except ValueError:
                                        pass
                                end += 1
                            if end > len(content):
                                raise ConflictError('Cannot safely restore disabled setting')
                            replacement = '' if op['previous'] is None else '\ndisabled = ' + json.dumps(op['previous']) + '\n'
                            content = content[:begin] + replacement + content[end:]
                            if not op['skills_table']:
                                content = re.sub(r'(?m)^\s*\[skills\]\s*$', '', content)
                            tomllib.loads(content)
                        fd, temporary = tempfile.mkstemp(dir=path.parent)
                        try:
                            with os.fdopen(fd, 'w') as stream:
                                stream.write(content); stream.flush(); os.fsync(stream.fileno())
                            os.chmod(temporary, stat.S_IMODE(safefs.lstat(path).st_mode))
                            op['undo_after'] = signature(Path(temporary))
                            atomic_json(self.directory / 'sanitisation.json', state)
                            os.replace(temporary, path)
                        finally:
                            if os.path.exists(temporary): os.unlink(temporary)
            elif backup.exists() or backup.is_symlink():
                os.rename(backup, path)
            op['undone'] = True
            atomic_json(self.directory / 'sanitisation.json', state)
        txn['status'] = 'undone'
        state['runs'].append(self.scan(state))

    def command(self, command):
        if not isinstance(command, dict):
            raise ValueError('Command object required')
        action = command.get('action')
        with self.edit() as state:
            if action == 'save':
                if command.get('revision') != state['revision']:
                    raise ConflictError('Checklist changed. Reload before saving.')
                targets = command.get('targets')
                rows = command.get('expectations')
                if not isinstance(targets, list) or not targets or not all(isinstance(h, str) for h in targets) or set(targets) - set(HARNESSES) or not isinstance(rows, list):
                    raise ValueError('Choose target harnesses and a checklist')
                approved = []
                for row in rows:
                    if not isinstance(row, dict) or not isinstance(row.get('id'), str) or row.get('intent') not in ('keep', 'retire') or not isinstance(row.get('name'), str) or '/' in row['name'] or row['name'] in ('', '.', '..'):
                        raise ValueError('Invalid skill expectation')
                    for field in ('remove', 'excluded', 'candidates'):
                        if not isinstance(row.get(field, []), list) or not all(isinstance(v, str) for v in row.get(field, [])):
                            raise ValueError('Invalid expectation list')
                    if set(row.get('excluded', [])) - set(HARNESSES):
                        raise ValueError('Unknown harness exception')
                    preferred = row.get('preferred', '')
                    if not isinstance(preferred, str) or preferred and not Path(preferred).is_absolute():
                        raise ValueError('Preferred location must be an absolute path')
                    approved.append({k: copy.deepcopy(row.get(k, [] if k in ('remove','excluded','candidates','records') else '')) for k in ('id','name','intent','preferred','remove','excluded','candidates','records')})
                if len({r['id'] for r in approved}) != len(approved) or any(not r['id'] for r in approved):
                    raise ValueError('Expectations need unique identifiers')
                state.update(expectations=approved, targets=list(dict.fromkeys(targets)))
            elif action == 'scan':
                state['runs'].append(self.scan(state))
            elif action == 'preview':
                ids = command.get('ids')
                if not isinstance(ids, list) or not all(isinstance(v, str) for v in ids):
                    raise ValueError('Select checklist rows')
                state['plans'].append(self.preview(state, ids))
            elif action == 'apply':
                self.apply(state, command.get('id'))
            elif action == 'undo':
                self.undo(state, command.get('id'))
            else:
                raise ValueError('Unknown sanitisation command')
        return self.view()
