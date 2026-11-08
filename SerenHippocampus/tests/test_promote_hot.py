"""
Glitter that gets strong enough becomes a core (the lifecycle design, 21 Oct
2026; built 8 Nov 2026).

- a satellite recalled on its own past the bar is proposed as a promote at
  sleep, in its own words when no model is configured, with the count in
  its rationale; the sleep submits it and Memory shows it in the review view
- under the bar, nothing is proposed; on a Memory without the operation,
  nothing is proposed and the report says why
- a denied promote is redrafted by retelling with the critique; when the
  model cannot, the same words come back with the reason, never withdrawn
  while the satellite exists; a promoted-already or gone satellite withdraws
"""
from __future__ import annotations

import pytest
from conftest import review


def _core(memory, content: str, topic: str = "games") -> str:
    did = memory.post("/drafts", json={"operations": [{"kind": "new_core", "content": content, "topic": topic}]}).json()["id"]
    return review(memory, did, [{"op": 0, "verdict": "approve"}])["results"][0]["long_term_id"]


def _attach(memory, core: str, text: str, topic: str = "games") -> str:
    did = memory.post("/drafts", json={"operations": [{"kind": "attach", "content": text, "topic": topic, "target_core_id": core}]}).json()["id"]
    return review(memory, did, [{"op": 0, "verdict": "approve", "restate": False}])["results"][0]["satellite_id"]


EPISODE = "Tidewater is a push-your-luck tile game set in a flooding harbour, with cheat codes that flood a neighbour's dock."


@pytest.fixture
def hot(memory):
    """A core with one satellite that has lifted it twice."""
    if "promote" not in memory.get("/health").json().get("features", []):
        pytest.skip("the installed seren-memory predates the promote operation")
    core = _core(memory, "The user designs push-your-luck tile board games.")
    sat = _attach(memory, core, EPISODE)
    for q in ("the flooding harbour game with cheat codes", "cheat codes flooding the neighbour's dock"):
        hits = memory.post("/search", json={"query": q, "n_results": 5, "include_short": False, "include_near": False}).json()["hits"]
        assert hits[0]["id"] == core and hits[0]["matched_via"]["id"] == sat
    return {"core": core, "sat": sat}


def test_a_hot_satellite_is_proposed_as_a_promote_in_its_own_words_without_a_model(memory, make_hippo, hot):
    h = make_hippo()
    h._cfg.sleep.promote_satellite_min_hits = 2
    report: dict = {}
    ops = h._propose_promotions(report)
    assert len(ops) == 1
    op = ops[0]
    assert op["kind"] == "promote" and op["target_satellite_id"] == hot["sat"]
    assert op["content"] == EPISODE                                  # no model: the episode's own words
    assert "recalled on its own 2 times" in op["rationale"] and "own words" in op["rationale"]
    assert report["promotions"] == {"proposed": 1, "retold": 0}


def test_under_the_bar_nothing_is_proposed(memory, make_hippo, hot):
    h = make_hippo()
    h._cfg.sleep.promote_satellite_min_hits = 3
    assert h._propose_promotions({}) == []


def test_a_memory_without_the_operation_is_skipped_and_said(memory, make_hippo, hot):
    h = make_hippo()
    h._cfg.sleep.promote_satellite_min_hits = 1
    h._mem.health = lambda: {"ok": True, "features": ["orbit"]}
    report: dict = {}
    assert h._propose_promotions(report) == []
    assert "no promote operation" in report["promotions"]["skipped"]


def test_the_sleep_submits_it_and_memory_shows_the_review(memory, make_hippo, hot):
    h = make_hippo()
    h._cfg.sleep.promote_satellite_min_hits = 2
    report = h._sleep()
    assert report["draft_id"], report
    view = memory.get(f"/drafts/{report['draft_id']}", params={"review": True}).json()
    ops = [o for o in view["operations"] if o["kind"] == "promote"]
    assert len(ops) == 1 and ops[0]["target_satellite"]["id"] == hot["sat"]
    assert ops[0]["target_satellite"]["recall_hits"] == 2
    assert "own words" in ops[0]["promote_check"]
    assert report["promotions"]["proposed"] == 1


def test_a_denied_promote_is_retold_with_the_critique(memory, make_hippo, hot):
    h = make_hippo()
    asked: list = []

    def fake_retell(core, critique=None):
        asked.append((core["id"], critique))
        return None, "Tidewater: the flooding-harbour game where a cheat code drowns a dock."
    h._retell_one = fake_retell
    denied = {"index": 4, "kind": "promote", "target_satellite_id": hot["sat"], "content": EPISODE,
              "topic": "games", "status": "denied", "critique": "retell it: too long, and keep the dock"}
    out = h._redraft_promote(denied)
    assert asked == [(hot["sat"], "retell it: too long, and keep the dock")]
    assert len(out) == 1 and out[0]["kind"] == "promote" and out[0]["target_satellite_id"] == hot["sat"]
    assert out[0]["content"].startswith("Tidewater: the flooding-harbour game") and out[0]["redraft_of"] == 4
    assert "retold after the critique" in out[0]["rationale"]


def test_when_the_model_cannot_retell_the_same_words_come_back_with_the_reason(memory, make_hippo, hot):
    h = make_hippo()
    h._retell_one = lambda core, critique=None: ("not_shorter", None)
    denied = {"index": 1, "kind": "promote", "target_satellite_id": hot["sat"], "content": EPISODE,
              "topic": "games", "status": "denied", "critique": "retell it"}
    out = h._redraft_promote(denied)
    assert len(out) == 1 and out[0]["content"] == EPISODE
    assert "not_shorter" in out[0]["rationale"] and "last attempt" in out[0]["rationale"]
    assert h._withdrawn == 0


def test_a_gone_or_promoted_satellite_withdraws(memory, make_hippo, hot):
    h = make_hippo()
    h._retell_one = lambda core, critique=None: (None, "A retelling.")
    gone = {"index": 0, "kind": "promote", "target_satellite_id": "00000000000000000000000000000000", "content": "x",
            "status": "denied", "critique": "retell it"}
    assert h._redraft_promote(gone) == [] and h._withdrawn == 1
    # promote it for real, then a stale denied op for it withdraws too
    did = memory.post("/drafts", json={"operations": [{"kind": "promote", "target_satellite_id": hot["sat"], "content": "Tidewater, the harbour game."}]}).json()["id"]
    review(memory, did, [{"op": 0, "verdict": "approve"}])
    stale = {"index": 2, "kind": "promote", "target_satellite_id": hot["sat"], "content": EPISODE, "status": "denied", "critique": "retell it"}
    assert h._redraft_promote(stale) == [] and h._withdrawn == 2
