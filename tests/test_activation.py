"""Tests for #05 — activation simulator + predicted/observed pairing."""
import pytest

from skylls import findings, usage
from skylls.simulator import simulate_activation


def _row(name, triggers, desc):
    return {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
            "source": "claude", "scope": "global", "path": "/x",
            "triggers": triggers, "description": desc, "user_invokable": True}


@pytest.fixture
def _hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(usage, "CACHE_DIR", tmp_path / ".skylls_cache")


def test_simulate_activation_returns_predicted_active_for_a_phrase():
    rows = [
        _row("crawler", ["crawl", "sitemap", "robots"], "crawl the sitemap and robots"),
        _row("tester", ["pytest", "assert"], "write tests with pytest and assertions"),
    ]
    result = simulate_activation("crawl the sitemap now", rows)
    names = [r["name"] for r in result]
    assert "crawler" in names            # predicted-active for this phrase
    assert result[0]["name"] == "crawler"  # the top prediction
    assert "tester" not in names          # unrelated skill not predicted


def test_gap_finding_when_a_rival_fires_for_the_same_phrase(_hermetic):
    # Two skills competing for the same vocabulary. One fires, the other never does
    # → the silent one is shadowed. That is the finding.
    rows = [
        _row("crawler", ["crawl", "sitemap"], "crawl the sitemap and robots"),
        _row("spider", ["crawl", "sitemap"], "crawl the sitemap and robots too"),
    ]
    usage.enable()
    usage.record_event("crawler", "s1", "demo")  # crawler fired; spider never did
    fs = findings.build_findings(rows)
    gaps = {f["members"][0]: f for f in fs if f["category"] == "gap"}
    assert "claude:global:skill:spider" in gaps      # predicted, 0 observed, rival fires
    assert "claude:global:skill:crawler" not in gaps  # it fired → no gap
    assert gaps["claude:global:skill:spider"]["data"]["shadowed_by"] == "crawler"


def test_no_gap_for_a_skill_that_simply_never_came_up(_hermetic):
    # The noise case: a skill nothing competes with, that the user just never had
    # occasion to invoke, is not a defect. Flagging it made 581 of 604 skills a
    # "finding" on the real pool.
    rows = [
        _row("crawler", ["crawl", "sitemap"], "crawl the sitemap and robots"),
        _row("tester", ["pytest", "assert"], "write tests with pytest assertions"),
    ]
    usage.enable()
    usage.record_event("crawler", "s1", "demo")  # tester never fired, but nothing rivals it
    fs = findings.build_findings(rows)
    assert not [f for f in fs if f["category"] == "gap"]


def test_no_gap_findings_when_usage_mining_off(_hermetic):
    rows = [_row("tester", ["pytest"], "write tests with pytest")]
    fs = findings.build_findings(rows)  # mining default-off
    assert not [f for f in fs if f["category"] == "gap"]


def test_skill_card_pairs_predicted_and_observed(_hermetic, tmp_path, monkeypatch):
    from skylls import stage
    from skylls.mcp_server import present
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")
    rows = [_row("crawler", ["crawl", "sitemap"], "crawl the sitemap")]
    monkeypatch.setattr("skylls.mcp_server.build_inventory", lambda: rows)
    usage.enable()
    usage.record_event("crawler", "s1", "demo")
    present("skill_card", target="claude:global:skill:crawler")
    payload = stage.get_view()["payload"]
    assert payload["observed"]["count"] == 1                       # observed, from usage
    assert any(p["name"] == "crawler" for p in payload["predicted"])  # predicted-active


def test_prepared_activation_matches_router_across_phrases_and_limits():
    import random
    from skylls.simulator import ActivationIndex
    randomizer = random.Random(41)
    vocabulary = ['crawl', 'sitemap', 'robots', 'pytest', 'assert', 'billing', 'invoice', 'payment', 'tax', 'docs', 'sql', 'query', 'table', 'index', 'cache', 'deploy', 'worker', 'frontend']
    rows = [
        dict(_row(f'copy-{index % 13}', randomizer.sample(vocabulary, 3), ' '.join(randomizer.sample(vocabulary, 5))),
             id=f'source:{index}', tags=['automatt' if index % 2 else 'mattpocock'])
        for index in range(75)
    ]
    rows.append(dict(_row('agent', [], 'crawl sitemap'), kind='agent'))
    activation = ActivationIndex(rows)
    phrases = ['', 'the and for', 'CRAWL sitemap', 'unmatched', *(' '.join(randomizer.sample(vocabulary, 4)) for _ in range(30))]
    for phrase in phrases:
        for limit in (0, 1, 5, 20, -1):
            for minimum in (0.0, 0.25, 0.9):
                assert activation.predict(phrase, top_k=limit, min_score=minimum) == simulate_activation(phrase, rows, top_k=limit, min_score=minimum)


def test_prepared_activation_preserves_rounded_ties_and_trigger_semantics():
    from skylls.simulator import ActivationIndex
    rows = [
        _row('first', ['needle', *[f'first-{i}' for i in range(10001)]], ''),
        _row('second', ['needle', *[f'second-{i}' for i in range(10000)]], ''),
        _row('multiword', ['two words', 'UPPER'], ''),
    ]
    activation = ActivationIndex(rows)
    assert activation.predict('needle') == simulate_activation('needle', rows)
    assert activation.predict('two words upper') == simulate_activation('two words upper', rows)
    assert activation.predict('needle', min_score=0.0001) == simulate_activation('needle', rows, min_score=0.0001)


def test_optimized_gap_results_match_original_router(_hermetic, monkeypatch):
    from skylls import simulator
    rows = [_row(f'crawler-{i}', ['crawl', 'sitemap'], 'crawl the sitemap and robots') for i in range(12)]
    usage.enable()
    usage.record_event('crawler-0', 's1', 'test')
    optimized = findings._gap_findings(rows)

    class OriginalRouter:
        def __init__(self, rows):
            self.rows = rows

        def predict(self, phrase):
            return simulate_activation(phrase, self.rows)

    monkeypatch.setattr(simulator, 'ActivationIndex', OriginalRouter)
    assert findings._gap_findings(rows) == optimized
