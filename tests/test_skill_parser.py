"""TDD tests for skylls.skill_parser — parses a single skill directory."""
from pathlib import Path

import pytest

from skylls.skill_parser import Skill, parse_skill


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_skill_dir(tmp_path: Path, name: str, frontmatter: str, body: str = "") -> Path:
    skill_dir = tmp_path / name
    skill_dir.mkdir()
    content = f"---\n{frontmatter}\n---\n{body}"
    (skill_dir / "SKILL.md").write_text(content)
    return skill_dir


# ---------------------------------------------------------------------------
# Test 1 — tracer bullet: valid frontmatter returns a Skill dataclass
# ---------------------------------------------------------------------------

def test_parse_valid_skill_returns_skill(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "my-skill",
        "name: my-skill\ndescription: A test skill",
    )
    skill = parse_skill(skill_dir)
    assert isinstance(skill, Skill)
    assert skill.name == "my-skill"
    assert skill.description == "A test skill"


# ---------------------------------------------------------------------------
# Test 2 — triggers field is parsed as a list when present
# ---------------------------------------------------------------------------

def test_parse_skill_with_triggers(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "skill-with-triggers",
        "name: skill-with-triggers\ndescription: Has triggers\ntriggers:\n  - keyword one\n  - keyword two",
    )
    skill = parse_skill(skill_dir)
    assert skill.triggers == ["keyword one", "keyword two"]


# ---------------------------------------------------------------------------
# Test 3 — triggers defaults to empty list when absent
# ---------------------------------------------------------------------------

def test_parse_skill_missing_triggers_defaults_to_empty(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "no-triggers",
        "name: no-triggers\ndescription: No triggers field",
    )
    skill = parse_skill(skill_dir)
    assert skill.triggers == []


# ---------------------------------------------------------------------------
# Test 4 — user_invokable defaults to True when absent
# ---------------------------------------------------------------------------

def test_parse_skill_user_invokable_defaults_true(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "invokable-skill",
        "name: invokable-skill\ndescription: Default invokable",
    )
    skill = parse_skill(skill_dir)
    assert skill.user_invokable is True


# ---------------------------------------------------------------------------
# Test 5 — user-invokable: false is parsed correctly
# ---------------------------------------------------------------------------

def test_parse_skill_user_invokable_false(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "dispatch-only",
        "name: dispatch-only\ndescription: Agent-like\nuser-invokable: false",
    )
    skill = parse_skill(skill_dir)
    assert skill.user_invokable is False


# ---------------------------------------------------------------------------
# Test 6 — body content (below frontmatter) is captured
# ---------------------------------------------------------------------------

def test_parse_skill_body_content_captured(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "skill-with-body",
        "name: skill-with-body\ndescription: Has body",
        body="## Usage\nDo stuff here.\n",
    )
    skill = parse_skill(skill_dir)
    assert "## Usage" in skill.content


# ---------------------------------------------------------------------------
# Test 7 — malformed YAML frontmatter raises a descriptive error
# ---------------------------------------------------------------------------

def test_parse_skill_malformed_frontmatter_raises(tmp_path):
    skill_dir = tmp_path / "bad-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\n: bad: yaml: here\n---\n")

    from skylls.skill_parser import SkillParseError
    with pytest.raises(SkillParseError):
        parse_skill(skill_dir)


# ---------------------------------------------------------------------------
# Test 8 — missing name field raises a descriptive error
# ---------------------------------------------------------------------------

def test_parse_skill_missing_name_raises(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "nameless",
        "description: No name field here",
    )
    from skylls.skill_parser import SkillParseError
    with pytest.raises(SkillParseError, match="name"):
        parse_skill(skill_dir)


# ---------------------------------------------------------------------------
# Test 9 — skill directory name is used as fallback identity
# ---------------------------------------------------------------------------

def test_parse_skill_directory_path_stored(tmp_path):
    skill_dir = make_skill_dir(
        tmp_path, "path-skill",
        "name: path-skill\ndescription: Check path",
    )
    skill = parse_skill(skill_dir)
    assert skill.directory == skill_dir


# ---------------------------------------------------------------------------
# Test 10 — SKILL.md not present raises FileNotFoundError
# ---------------------------------------------------------------------------

def test_parse_skill_no_skill_md_raises(tmp_path):
    skill_dir = tmp_path / "empty-skill"
    skill_dir.mkdir()
    with pytest.raises(FileNotFoundError):
        parse_skill(skill_dir)


def test_frontmatter_alias_is_rejected(tmp_path):
    from skylls.skill_parser import SkillParseError

    skill_dir = make_skill_dir(
        tmp_path, "alias-skill",
        "name: x\na: &a hi\ndescription: *a",
    )
    with pytest.raises(SkillParseError, match="alias"):
        parse_skill(skill_dir)


def test_419_byte_alias_bomb_raises_parse_error_quickly(tmp_path):
    import time
    from skylls.skill_parser import SkillParseError

    levels = ['a: &a ["lol","lol","lol","lol","lol","lol","lol","lol","lol"]']
    names = "abcdefghij"
    for i in range(1, 10):
        p, c = names[i - 1], names[i]
        levels.append(f"{c}: &{c} [*{p},*{p},*{p},*{p},*{p},*{p},*{p},*{p},*{p}]")
    frontmatter = "name: laughs\n" + "\n".join(levels) + "\ndescription: *j"

    skill_dir = make_skill_dir(tmp_path, "laughs", frontmatter, body="body\n")
    assert (skill_dir / "SKILL.md").stat().st_size == 419

    t0 = time.monotonic()
    with pytest.raises(SkillParseError):
        parse_skill(skill_dir)
    elapsed = time.monotonic() - t0
    assert elapsed < 2.0


def test_non_string_description_is_rejected(tmp_path):
    from skylls.skill_parser import SkillParseError

    skill_dir = make_skill_dir(
        tmp_path, "bad-desc",
        "name: x\ndescription: [a, b]",
    )
    with pytest.raises(SkillParseError, match="description"):
        parse_skill(skill_dir)


def test_overlong_description_is_rejected(tmp_path):
    from skylls.skill_parser import SkillParseError

    ok_dir = make_skill_dir(
        tmp_path, "ok-desc",
        f"name: ok\ndescription: {'a' * 4096}",
    )
    skill = parse_skill(ok_dir)
    assert len(skill.description) == 4096

    bad_dir = make_skill_dir(
        tmp_path, "long-desc",
        f"name: bad\ndescription: {'a' * 4097}",
    )
    with pytest.raises(SkillParseError, match="description"):
        parse_skill(bad_dir)


def test_triggers_must_be_a_list_of_strings(tmp_path):
    from skylls.skill_parser import SkillParseError

    map_dir = make_skill_dir(
        tmp_path, "map-triggers",
        "name: x\ntriggers:\n  a: 1",
    )
    with pytest.raises(SkillParseError, match="triggers"):
        parse_skill(map_dir)

    nested_dir = make_skill_dir(
        tmp_path, "nested-triggers",
        "name: x\ntriggers:\n  - [nested]",
    )
    with pytest.raises(SkillParseError, match="triggers"):
        parse_skill(nested_dir)


def test_skill_impossible_date_is_a_parse_error(tmp_path):
    from skylls.skill_parser import SkillParseError

    bad_dir = make_skill_dir(
        tmp_path, "bad-date",
        "name: x\nwhen: 2001-13-45",
    )
    with pytest.raises(SkillParseError, match="Invalid YAML value"):
        parse_skill(bad_dir)
