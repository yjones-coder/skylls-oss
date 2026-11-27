"""Product modules must not open untrusted paths except through safefs."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skylls"

# These modules only touch skylls' own library dir, the user config, stdin, or
# the loopback launcher. Everything else must call safefs or statedir.
ALLOW_RAW_IO = {
    "safefs.py",
    "statedir.py",
    "logger.py",
    "settings.py",
    "hook.py",
    "cli.py",
}

PATH_IO_ATTRS = {
    "read_text", "write_text", "read_bytes", "write_bytes", "open",
    "rglob", "glob", "iterdir", "stat", "is_file", "is_dir", "resolve", "exists",
    "unlink", "rename", "replace", "readlink", "mkdir",
}
OS_IO = {"open", "stat", "listdir", "scandir", "walk", "mkdir", "unlink", "rename", "replace", "readlink", "remove"}
# lstat / fstat / unlink-with-dir_fd live in safefs; product modules should not call them.
RAW_IO_WAIVERS: dict[tuple[str, int, str], str] = {
    ('agent_parser.py', 45, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('app.py', 37, 'resolve'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 116, 'stat'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 164, 'resolve'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 168, 'is_file'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 171, 'is_file'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 176, 'read_bytes'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 180, 'replace'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 445, 'unlink'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 447, 'open'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 483, 'open'): 'The call is limited to bundled static files or the private companion launcher.',
    ('app.py', 491, 'unlink'): 'The call is limited to bundled static files or the private companion launcher.',
    ('budget.py', 39, 'mkdir'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('budget.py', 46, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('gitutil.py', 123, 'resolve'): 'The call validates or constructs library repository paths, never a work-tree .git.',
    ('gitutil.py', 124, 'resolve'): 'The call validates or constructs library repository paths, never a work-tree .git.',
    ('gitutil.py', 155, 'resolve'): 'The call validates or constructs library repository paths, never a work-tree .git.',
    ('gitutil.py', 158, 'resolve'): 'The call validates or constructs library repository paths, never a work-tree .git.',
    ('instruction_docs.py', 24, 'replace'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('instruction_docs.py', 102, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('instruction_docs.py', 103, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('inventory.py', 59, 'resolve'): 'The call handles configured discovery roots; skill content is read through safefs.',
    ('inventory.py', 97, 'resolve'): 'The call handles configured discovery roots; skill content is read through safefs.',
    ('inventory.py', 107, 'resolve'): 'The call handles configured discovery roots; skill content is read through safefs.',
    ('inventory.py', 203, 'resolve'): 'The call handles configured discovery roots; skill content is read through safefs.',
    ('inventory.py', 211, 'resolve'): 'The call handles configured discovery roots; skill content is read through safefs.',
    ('inventory.py', 234, 'exists'): 'The call handles configured discovery roots; skill content is read through safefs.',
    ('locations.py', 21, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('locations.py', 23, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('locations.py', 34, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('locations.py', 52, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('mcp_server.py', 581, 'unlink'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('origin.py', 91, 'which'): 'The call locates the local git executable and does not open a skill path.',
    ('path_guard.py', 38, 'resolve'): 'The call canonicalises protected paths for the path guard.',
    ('path_guard.py', 61, 'resolve'): 'The call canonicalises protected paths for the path guard.',
    ('path_guard.py', 75, 'resolve'): 'The call canonicalises protected paths for the path guard.',
    ('path_guard.py', 81, 'resolve'): 'The call canonicalises protected paths for the path guard.',
    ('path_guard.py', 148, 'resolve'): 'The call canonicalises protected paths for the path guard.',
    ('priming.py', 42, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('priming.py', 47, 'unlink'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('sanitisation.py', 49, 'readlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 65, 'mkdir'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 71, 'replace'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 73, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 74, 'unlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 154, 'which'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 158, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 200, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 244, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 320, 'resolve'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 331, 'readlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 469, 'resolve'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 488, 'resolve'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 489, 'resolve'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 526, 'mkdir'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 540, 'rename'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 545, 'mkdir'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 552, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 556, 'replace'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 558, 'unlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 560, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 564, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 568, 'mkdir'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 592, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 605, 'readlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 615, 'unlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 622, 'unlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 664, 'replace'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 666, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 666, 'unlink'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 667, 'exists'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('sanitisation.py', 668, 'rename'): 'The call acts on an explicit sanitisation preview or private quarantine path.',
    ('scanner.py', 54, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('scanner.py', 320, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('scanner.py', 492, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('scanner.py', 516, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('snapshot.py', 51, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('snapshot.py', 66, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('snapshot.py', 106, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('snapshot.py', 130, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('stage.py', 63, 'unlink'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('tags.py', 89, 'replace'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('tags.py', 91, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('tags.py', 92, 'unlink'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('track.py', 63, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('track.py', 103, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('track.py', 108, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('track.py', 336, 'replace'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('track.py', 390, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('usage.py', 60, 'unlink'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('usage.py', 144, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('usage.py', 166, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('usage.py', 170, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('usage.py', 187, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('usage.py', 192, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('workspace.py', 43, 'resolve'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 146, 'resolve'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 157, 'open'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 167, 'replace'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 169, 'exists'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 170, 'unlink'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 239, 'is_file'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 271, 'is_dir'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 281, 'exists'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 283, 'exists'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 353, 'is_file'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 355, 'is_dir'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 497, 'exists'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 498, 'open'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 517, 'open'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace.py', 629, 'replace'): 'The call handles workspace metadata or a configured source path; saved skill reads use safefs.',
    ('workspace_files.py', 125, 'mkdir'): 'The call writes only the private reviewed-version archive, never a source skill.',
    ('workspace_files.py', 127, 'exists'): 'The call writes only the private reviewed-version archive, never a source skill.',
    ('workspace_files.py', 143, 'replace'): 'The call writes only the private reviewed-version archive, never a source skill.',
    ('workspace_files.py', 145, 'exists'): 'The call writes only the private reviewed-version archive, never a source skill.',
    ('workspace_files.py', 146, 'unlink'): 'The call writes only the private reviewed-version archive, never a source skill.',
    ('workspace_usage.py', 17, 'mkdir'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('workspace_usage.py', 90, 'replace'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('workspace_usage.py', 301, 'resolve'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('workspace_usage.py', 317, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('workspace_usage.py', 331, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
    ('workspace_usage.py', 396, 'exists'): 'The call handles this module’s local state or configured path, not untrusted skill content.',
}


def _skip_main(tree: ast.AST) -> set[int]:
    """Line numbers inside ``if __name__ == '__main__'`` self-checks."""
    skip: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == "__name__"):
            continue
        end = getattr(node, "end_lineno", node.lineno) or node.lineno
        skip.update(range(node.lineno, end + 1))
    return skip


def _attr_chain(node: ast.AST) -> list[str]:
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        names.append(node.id)
    return list(reversed(names))


def _is_allowed_module_call(node: ast.Call) -> bool:
    names = _attr_chain(node.func)
    if names and names[0] in {"safefs", "statedir"}:
        return True
    # from skylls.safefs import read_text  /  from skylls.statedir import write_text
    if isinstance(node.func, ast.Name) and node.func.id in {
        "read_text", "write_text", "read_bytes", "write_bytes", "write_atomic",
        "append_text", "ensure_private_dir", "state_dir", "location", "lstat",
        "exists", "is_dir", "is_file", "is_symlink", "iterdir", "walk", "iter_files",
        "unlink", "abspath",
    }:
        return True
    return False


def _offences(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    skip = _skip_main(tree)
    os_names = {"os"}
    shutil_names = {"shutil"}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os":
                    os_names.add(alias.asname or "os")
                elif alias.name == "shutil":
                    shutil_names.add(alias.asname or "shutil")
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            os_names.update(alias.asname or alias.name for alias in node.names if alias.name in OS_IO)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or getattr(node, "lineno", 0) in skip:
            continue
        if _is_allowed_module_call(node):
            continue
        func = node.func
        method = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if (path.name, node.lineno, method) in RAW_IO_WAIVERS:
            continue
        if isinstance(func, ast.Name) and func.id == "open":
            found.append(f"{path.name}:{node.lineno}: open()")
        elif isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name) and func.value.id in os_names and func.attr in OS_IO:
                found.append(f"{path.name}:{node.lineno}: os.{func.attr}()")
            elif isinstance(func.value, ast.Name) and func.value.id in shutil_names:
                found.append(f"{path.name}:{node.lineno}: shutil.{func.attr}()")
            elif func.attr in PATH_IO_ATTRS:
                found.append(f"{path.name}:{node.lineno}: .{func.attr}()")
    return found


def test_product_modules_do_not_use_raw_io_outside_the_allowlist():
    offences: list[str] = []
    for path in sorted(ROOT.glob("*.py")):
        if path.name in ALLOW_RAW_IO:
            continue
        offences.extend(_offences(path))
    assert offences == [], "untrusted IO must go through skylls.safefs:\n" + "\n".join(offences)


def test_raw_io_guard_detects_new_path_methods_shutil_and_os_aliases(tmp_path):
    source = tmp_path / "probe.py"
    source.write_text(
        "from pathlib import Path\nimport os as operating_system\nimport shutil as files\n"
        "def read(path):\n"
        "    path.resolve(); path.exists(); path.unlink(); path.rename(path)\n"
        "    path.replace(path); path.readlink(); path.mkdir()\n"
        "    files.rmtree(path); operating_system.remove(path)\n"
    )
    offences = _offences(source)
    assert any("resolve" in item for item in offences)
    assert any("shutil.rmtree" in item for item in offences)
    assert any("os.remove" in item for item in offences)
