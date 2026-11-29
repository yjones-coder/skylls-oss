"""TDD tests for skylls.agent_parser — parses ~/.claude/agents/*.md files."""
from pathlib import Path

import pytest

from skylls.agent_parser import Agent, parse_agent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_agent_file(tmp_path: Path, name: str, frontmatter: str, body: str = "") -> Path:
    agent_file = tmp_path / f"{name}.md"
    content = f"---\n{frontmatter}\n---\n{body}"
    agent_file.write_text(content)
    return agent_file


# ---------------------------------------------------------------------------
# Test 1 — tracer bullet: full frontmatter parsed correctly
# ---------------------------------------------------------------------------

def test_parse_valid_agent_returns_agent(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "my-agent",
        "name: my-agent\ndescription: An orchestrator agent\nmodel: claude-opus-4-5\nmaxTurns: 10\ntools:\n  - Read\n  - Write",
    )
    agent = parse_agent(agent_file)
    assert isinstance(agent, Agent)
    assert agent.name == "my-agent"
    assert agent.description == "An orchestrator agent"
    assert agent.model == "claude-opus-4-5"
    assert agent.max_turns == 10
    assert agent.tools == ["Read", "Write"]


# ---------------------------------------------------------------------------
# Test 2 — all optional fields default gracefully when absent
# ---------------------------------------------------------------------------

def test_parse_agent_missing_optional_fields_defaults(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "minimal-agent",
        "name: minimal-agent\ndescription: Minimal",
    )
    agent = parse_agent(agent_file)
    assert agent.model is None
    assert agent.max_turns is None
    assert agent.tools == []


# ---------------------------------------------------------------------------
# Test 3 — body content (below frontmatter) is captured
# ---------------------------------------------------------------------------

def test_parse_agent_body_captured(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "body-agent",
        "name: body-agent\ndescription: Has body",
        body="## Examples\nDo this.\n",
    )
    agent = parse_agent(agent_file)
    assert "## Examples" in agent.content


# ---------------------------------------------------------------------------
# Test 4 — missing required name field raises a descriptive error
# ---------------------------------------------------------------------------

def test_parse_agent_missing_name_raises(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "nameless",
        "description: No name here",
    )
    from skylls.agent_parser import AgentParseError
    with pytest.raises(AgentParseError, match="name"):
        parse_agent(agent_file)


# ---------------------------------------------------------------------------
# Test 5 — malformed YAML raises AgentParseError
# ---------------------------------------------------------------------------

def test_parse_agent_malformed_yaml_raises(tmp_path):
    agent_file = tmp_path / "bad-agent.md"
    agent_file.write_text("---\n: bad: yaml\n---\n")

    from skylls.agent_parser import AgentParseError
    with pytest.raises(AgentParseError):
        parse_agent(agent_file)


# ---------------------------------------------------------------------------
# Test 6 — file path is stored on the Agent
# ---------------------------------------------------------------------------

def test_parse_agent_file_path_stored(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "path-agent",
        "name: path-agent\ndescription: Check path",
    )
    agent = parse_agent(agent_file)
    assert agent.file_path == agent_file


# ---------------------------------------------------------------------------
# Test 7 — agent file not found raises FileNotFoundError
# ---------------------------------------------------------------------------

def test_parse_agent_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        parse_agent(tmp_path / "ghost-agent.md")


# ---------------------------------------------------------------------------
# Test 8 — tools as a single string is normalised to a list
# ---------------------------------------------------------------------------

def test_parse_agent_tools_single_string_to_list(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "single-tool",
        "name: single-tool\ndescription: One tool\ntools: Bash",
    )
    agent = parse_agent(agent_file)
    assert agent.tools == ["Bash"]


# ---------------------------------------------------------------------------
# Test 9 — ninja_band flag is always True for agents
# ---------------------------------------------------------------------------

def test_parse_agent_ninja_band_true(tmp_path):
    agent_file = make_agent_file(
        tmp_path, "ninja-agent",
        "name: ninja-agent\ndescription: Ninja",
    )
    agent = parse_agent(agent_file)
    assert agent.ninja_band is True


def test_agent_frontmatter_alias_is_rejected(tmp_path):
    from skylls.agent_parser import AgentParseError

    agent_file = make_agent_file(
        tmp_path, "alias-agent",
        "name: x\na: &a hi\ndescription: *a",
    )
    with pytest.raises(AgentParseError, match="alias"):
        parse_agent(agent_file)


def test_agent_419_byte_alias_bomb_raises_parse_error_quickly(tmp_path):
    import time
    from skylls.agent_parser import AgentParseError

    levels = ['a: &a ["lol","lol","lol","lol","lol","lol","lol","lol","lol"]']
    names = "abcdefghij"
    for i in range(1, 10):
        p, c = names[i - 1], names[i]
        levels.append(f"{c}: &{c} [*{p},*{p},*{p},*{p},*{p},*{p},*{p},*{p},*{p}]")
    frontmatter = "name: laughs\n" + "\n".join(levels) + "\ndescription: *j"

    agent_file = make_agent_file(tmp_path, "laughs", frontmatter, body="body\n")
    assert agent_file.stat().st_size == 419

    t0 = time.monotonic()
    with pytest.raises(AgentParseError):
        parse_agent(agent_file)
    elapsed = time.monotonic() - t0
    assert elapsed < 2.0


def test_agent_non_string_description_is_rejected(tmp_path):
    from skylls.agent_parser import AgentParseError

    agent_file = make_agent_file(
        tmp_path, "bad-desc",
        "name: x\ndescription: [a, b]",
    )
    with pytest.raises(AgentParseError, match="description"):
        parse_agent(agent_file)


def test_agent_tools_mapping_is_rejected(tmp_path):
    from skylls.agent_parser import AgentParseError

    agent_file = make_agent_file(
        tmp_path, "map-tools",
        "name: x\ntools:\n  a: 1",
    )
    with pytest.raises(AgentParseError, match="tools"):
        parse_agent(agent_file)


def test_agent_max_turns_inf_is_a_parse_error(tmp_path):
    from skylls.agent_parser import AgentParseError

    agent_file = make_agent_file(
        tmp_path, "inf-turns",
        "name: x\nmaxTurns: .inf",
    )
    with pytest.raises(AgentParseError, match="maxTurns"):
        parse_agent(agent_file)


@pytest.mark.parametrize(
    "frontmatter",
    [
        "name: x\nmaxTurns: +.inf",
        "name: x\nmaxTurns: -.inf",
        "name: x\nmaxTurns: .nan",
        "name: x\nmaxTurns: 1.0e400",
        "name: x\nmaxTurns: 10.0",
        "name: x\nmaxTurns: 0",
        "name: x\nmaxTurns: -3",
        "name: x\nmaxTurns: 10001",
        "name: x\nmaxTurns: true",
        "name: x\nmaxTurns: [1]",
        "name: x\nmaxTurns: {a: 1}",
        "name: x\nmaxTurns: abc",
        "name: x\nmax_turns: .inf",
    ],
)
def test_agent_max_turns_rejects_other_bad_values(tmp_path, frontmatter):
    from skylls.agent_parser import AgentParseError

    agent_file = make_agent_file(tmp_path, "bad-turns", frontmatter)
    with pytest.raises(AgentParseError, match="maxTurns"):
        parse_agent(agent_file)


def test_agent_max_turns_accepts_valid_values(tmp_path):
    for raw, expected in [("10", 10), ('"10"', 10), ("'  7 '", 7), ("10000", 10000)]:
        agent_file = make_agent_file(
            tmp_path, f"valid-{expected}",
            f"name: x\nmaxTurns: {raw}",
        )
        assert parse_agent(agent_file).max_turns == expected

    no_key = make_agent_file(tmp_path, "no-turns", "name: x")
    assert parse_agent(no_key).max_turns is None

    snake_key = make_agent_file(tmp_path, "snake-turns", "name: x\nmax_turns: 5")
    assert parse_agent(snake_key).max_turns == 5


def test_agent_impossible_date_is_a_parse_error(tmp_path):
    from skylls.agent_parser import AgentParseError

    agent_file = make_agent_file(
        tmp_path, "bad-date",
        "name: x\nwhen: 2001-13-45",
    )
    with pytest.raises(AgentParseError, match="Invalid YAML value"):
        parse_agent(agent_file)
