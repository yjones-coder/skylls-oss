"""safefs never follows links, and refuses hard links, huge files and control names."""
import os
from pathlib import Path

import pytest

from skylls import safefs
from skylls.safefs import SafeFSError


def test_read_does_not_follow_a_symlink(tmp_path):
    target = tmp_path / "secret"
    target.write_text("hidden")
    link = tmp_path / "CLAUDE.md"
    link.symlink_to(target)
    with pytest.raises(SafeFSError):
        safefs.read_text(link)
    assert target.read_text() == "hidden"


def test_write_does_not_follow_a_symlink(tmp_path):
    target = tmp_path / "bashrc"
    target.write_text("original\n")
    link = tmp_path / ".gitignore"
    link.symlink_to(target)
    with pytest.raises(SafeFSError):
        safefs.write_text(link, "echo pwned\n")
    assert target.read_text() == "original\n"
    assert link.is_symlink()


def test_intermediate_symlink_is_not_followed(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "SKILL.md").write_text("ok")
    alias = tmp_path / "alias"
    alias.symlink_to(real)
    with pytest.raises(SafeFSError):
        safefs.read_text(alias / "SKILL.md")


def test_hardlinked_file_is_refused(tmp_path):
    first = tmp_path / "a"
    second = tmp_path / "b"
    first.write_text("shared")
    os.link(first, second)
    with pytest.raises(SafeFSError, match="hardlink"):
        safefs.read_text(second)
    with pytest.raises(SafeFSError, match="hardlink"):
        safefs.write_text(second, "nope")


def test_control_character_in_a_name_is_refused(tmp_path):
    naughty = tmp_path / "v\necho pwned\n#"
    naughty.mkdir()
    (naughty / "SKILL.md").write_text("x")
    with pytest.raises(SafeFSError, match="control"):
        safefs.read_text(naughty / "SKILL.md")
    names = [p.name for p in safefs.iterdir(tmp_path)]
    assert "v\necho pwned\n#" not in names


def test_size_cap_is_enforced(tmp_path):
    path = tmp_path / "big"
    path.write_bytes(b"x" * 64)
    with pytest.raises(SafeFSError, match="larger"):
        safefs.read_bytes(path, max_bytes=16)


def test_directory_symlink_is_not_listed(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a").write_text("a")
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(SafeFSError):
        safefs.iterdir(link)
    assert safefs.iter_files(tmp_path) == [real / "a"]
