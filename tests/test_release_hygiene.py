"""Public release files stay free of private paths and pin mcp below 2."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# SHA-256 of each forbidden literal and the literal's length in bytes.
# The strings themselves are not kept in the tree.
_FORBIDDEN = (
    ("bfce02c359dcb7e111235f876dc740c59d453d624f7e9aa47501db27317b012d", 11),
    ("34339c8678ce923876ec292c2ee98c5bf7df1096084402f5fc21ff1375267735", 10),
    ("ce27f9ae77a2bf9818ebac3d6a2371ef218c50ac4eb87ab08c4dc281b66f8c16", 22),
)

_SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".skylls_cache",
    ".venv",
    "venv",
}


def _text_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS or part.endswith(".egg-info") for part in path.parts):
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue


def _contains(text: str, digest: str, length: int) -> bool:
    data = text.encode("utf-8")
    if len(data) < length:
        return False
    target = digest.encode("ascii")
    for i in range(0, len(data) - length + 1):
        if hashlib.sha256(data[i:i + length]).hexdigest().encode("ascii") == target:
            return True
    return False


def test_public_tree_has_no_private_paths_or_work_email():
    for path, text in _text_files(ROOT):
        for digest, length in _FORBIDDEN:
            assert not _contains(text, digest, length), f"{path.relative_to(ROOT)} contains a forbidden literal"


def test_mcp_dependency_is_pinned_below_v2():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "mcp>=1.30,<2" in text


def test_licence_is_mit():
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert licence.startswith("MIT License")


def test_index_extra_is_cpu_fastembed():
    """The optional extra must install a CPU embedder, not the default CUDA PyTorch wheel."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    extras = text.split("[project.optional-dependencies]", 1)[1]
    assert "fastembed" in extras
    assert "sentence-transformers" not in extras
