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


# ── not again tomorrow, and not its own core twice (28 Dec 2026) ─────────────

def _recall(memory, hot, q="the flooding harbour game with cheat codes"):
    hits = memory.post("/search", json={"query": q, "n_results": 5, "include_short": False, "include_near": False}).json()["hits"]
    assert hits[0]["matched_via"]["id"] == hot["sat"]


def test_a_promotion_denied_for_good_is_not_proposed_again_until_it_is_recalled_as_much_again(memory, make_hippo, hot):
    """Seen live 2 Dec 2026: the same promotion, word for word, three nights
    running. The recall count only grows, so nothing ever took it off the list."""
    h = make_hippo(max_attempts=1)                          # one attempt: a denial is for good
    h._cfg.sleep.promote_satellite_min_hits = 2
    first = h._sleep()
    (op,) = [o for o in memory.get(f"/drafts/{first['draft_id']}").json()["operations"] if o["kind"] == "promote"]
    review(memory, first["draft_id"], [{"op": op["index"], "verdict": "deny", "critique": "its core already tells this"}])
    h.tend()
    assert h.state["promotions_denied"] == {hot["sat"]: 2}, "remembered with the count it was proposed at"
    report: dict = {}
    assert h._propose_promotions(report) == [] and report["promotions"] == {"proposed": 0, "retold": 0, "denied_before": 1}
    _recall(memory, hot)                                    # three recalls: not yet as much again
    assert h._propose_promotions({}) == []
    _recall(memory, hot)                                    # four: it has earned a second look
    again = h._propose_promotions({})
    assert [o["target_satellite_id"] for o in again] == [hot["sat"]]


def test_an_approved_promotion_leaves_nothing_behind(memory, make_hippo, hot):
    h = make_hippo(max_attempts=1)
    h._cfg.sleep.promote_satellite_min_hits = 2
    first = h._sleep()
    (op,) = [o for o in memory.get(f"/drafts/{first['draft_id']}").json()["operations"] if o["kind"] == "promote"]
    review(memory, first["draft_id"], [{"op": op["index"], "verdict": "approve"}])
    h.tend()
    assert not h.state.get("promotions_denied") and hot["sat"] not in (h.state.get("promotions_asked") or {})


def test_a_satellite_its_core_already_says_is_not_proposed(memory, make_hippo):
    if "promote" not in memory.get("/health").json().get("features", []):
        pytest.skip("the installed seren-memory predates the promote operation")
    said: list[str] = []
    core = _core(memory, "Tidewater is a push-your-luck tile game set in a flooding harbour, and its cheat codes "
                         "flood a neighbour's dock. The user designed it over one winter.")
    sat = _attach(memory, core, EPISODE)
    for q in ("the flooding harbour game with cheat codes", "cheat codes flooding the neighbour's dock"):
        memory.post("/search", json={"query": q, "n_results": 5, "include_short": False, "include_near": False})
    h = make_hippo()
    h._log = said.append
    h._cfg.sleep.promote_satellite_min_hits = 1
    listed = [x["id"] for x in h._mem.hot_satellites(min_hits=1, limit=10)]
    if sat not in listed:
        pytest.skip("the searches found the core by its own words, so the episode was never counted")
    report: dict = {}
    assert h._propose_promotions(report) == []
    assert report["promotions"]["said_by_its_core"] == 1 and any("already says it" in m for m in said)


# ── no is an answer (29 Dec 2026) ───────────────────────────────────────────

REFUSALS = [
    "Do not promote. A deployment step from 17 Oct is not a story of its own, and two near-duplicates of it already sit there.",
    "Still do not promote. Trimming the date off does not answer the critique.",
    "Do not promote after all. One plain line about a backup run is evidence for its core, not a core of its own.",
    "Should not be a core: its two cores already carry it, and a third would only compete with them.",
    "This shouldn't be promoted; leave it a satellite.",
    "Don't promote it.",
]
RETELLS = [
    "retell it",
    "retell it. The content is the episode copied word for word. If it is promoted it should be told as a core.",
    "Retell it, do not promote it word for word.",
    "too long, and keep the dock",
    "its core already tells this",          # unclear is not a refusal: it is retold, and denied again if that was meant
    "",
]


@pytest.mark.parametrize("critique", REFUSALS)
def test_a_refused_promotion_is_not_drafted_again(memory, make_hippo, hot, critique):
    """Seen live 29 Dec 2026: three promotions I had refused came back on both
    redrafts, were refused three times, and made a chain that had landed
    everything else read 'ended denied'."""
    h = make_hippo()
    asked: list = []
    h._retell_one = lambda core, critique=None: (asked.append(core["id"]), (None, "A retelling."))[1]
    denied = {"index": 3, "kind": "promote", "target_satellite_id": hot["sat"], "content": EPISODE,
              "topic": "games", "status": "denied", "critique": critique}
    assert h._redraft_promote(denied) == []
    assert asked == [], "the model is not asked to reword what was refused"
    assert h._withdrawn == 1 and h._let_go == 1


@pytest.mark.parametrize("critique", RETELLS)
def test_a_critique_about_the_wording_is_still_retold(memory, make_hippo, hot, critique):
    h = make_hippo()
    h._retell_one = lambda core, critique=None: (None, "Tidewater: the harbour game where a cheat code drowns a dock.")
    denied = {"index": 3, "kind": "promote", "target_satellite_id": hot["sat"], "content": EPISODE,
              "topic": "games", "status": "denied", "critique": critique}
    out = h._redraft_promote(denied)
    assert len(out) == 1 and out[0]["kind"] == "promote" and h._let_go == 0


def test_a_chain_whose_only_denial_is_a_refused_promotion_closes_as_landed(memory, make_hippo, hot):
    h = make_hippo()                                        # three attempts allowed
    h._cfg.sleep.promote_satellite_min_hits = 2
    h._retell_one = lambda core, critique=None: (None, "A retelling nobody asked for.")
    first = h._sleep()
    (op,) = [o for o in memory.get(f"/drafts/{first['draft_id']}").json()["operations"] if o["kind"] == "promote"]
    review(memory, first["draft_id"], [{"op": op["index"], "verdict": "deny",
                                        "critique": "Do not promote. Its core already tells this."}])
    report = h.tend()
    assert report["resubmitted"] == [], "nothing comes back for a second no"
    assert first["draft_id"] in report["closed"] and report["ended"] == [], "it landed: nothing failed and nothing waits"
    assert report["promotions_refused"] == {first["draft_id"]: 1}
    assert first["draft_id"] not in (h.state.get("ended_chains") or [])
    assert memory.get(f"/drafts/{first['draft_id']}").json()["status"] == "closed"
    assert h.state["promotions_denied"] == {hot["sat"]: 2}, "and the next sleeps do not ask again either"
    assert h._propose_promotions({}) == []
