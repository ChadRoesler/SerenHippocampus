"""
A memory set against the facts (17 Dec 2026; seren_hippocampus.checks).

A memory and a fact can disagree, and when the memory is the newer word it may
be the only place that word is, a week from being let go. So every sleep sets
the short-term memories against the store of facts, sentence by sentence, and
ASKS about what sits close: a check operation in the night's draft, answered by
the reviewer. Run here against the real Memory app and a stand-in fact store
that answers the three routes the hippocampus uses. Pinned:

- a sleep asks about a sentence that sits near a fact: the sentence, the fact
  as it reads, and which of the two is the newer word
- the small model's guess rides beside the question where there is a model,
  and a failed guess costs the question nothing
- a pair is asked once; a fact that changes is asked about again
- the nearest are asked first and the rest wait for a later sleep
- an aging memory that is asked about is decided after the answer, not with it
- "different", and the memory is newer: Memory holds the memory, the tend
  raises a recheck on the fact, once, and when the fact has been looked at
  the memory is let go to age like any other
- a fact confirmed since, or gone, has nothing waiting on it: the memory is
  let go at once
- no fact store, one that does not answer, or a Memory that does not take the
  operation: no questions, the sleep goes on, and the report says why
- the hippocampus's own searches do not count in the recall ledger
- an answered check is a lesson: the question and the label given
"""
from __future__ import annotations

import json
import time

import httpx
import pytest

from seren_hippocampus import checks as cx
from seren_hippocampus.config import load_config, warn_unknown_settings
from seren_hippocampus.lessons import consolidator_set
from seren_hippocampus.loci_client import LociClient
from seren_hippocampus.memory_client import MemoryClient
from seren_hippocampus.sleep import Hippocampus

from conftest import noted, review, short

WHY = "red on Tuesday, where the fact says green"

DAY = 86400.0
RED = "We painted the door red on Tuesday."
GATE = "The gate still squeaks when it rains."


class Facts:
    """A stand-in fact store: /search by shared words, /fact/recheck with the
    real store's rules (once for each raiser, never for something older than
    the fact stands), /fact/citations."""

    def __init__(self) -> None:
        self.facts: dict[tuple[str, str], dict] = {}
        self.flags: dict[tuple[str, str], list[dict]] = {}
        self.raises: list[dict] = []
        self.searched: list[str] = []
        self.down = False
        self._n = 0

    def set(self, key: str, value: str, age_days: float = 30.0, project: str = "house") -> dict:
        self._n += 1
        f = {"id": f"f-{self._n}", "project": project, "key": key, "value": value, "why": None,
             "claimed_at": time.time() - age_days * DAY, "confirmed_at": None}
        self.facts[(project, key)] = f
        self.flags.pop((project, key), None)            # written again: what waited is answered
        return f

    def confirm(self, key: str, project: str = "house") -> None:
        self.facts[(project, key)]["confirmed_at"] = time.time() + 1
        self.flags.pop((project, key), None)

    @staticmethod
    def _words(text: str) -> set[str]:
        return {w.strip(".,").lower() for w in text.split() if len(w.strip(".,")) >= 4} - {"that", "when", "still", "with"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            return httpx.Response(503, text="down for the night")
        body = json.loads(request.content) if request.content else {}
        path = request.url.path
        if path == "/search":
            self.searched.append(body["query"])
            hits = []
            for f in self.facts.values():
                near = len(self._words(body["query"]) & self._words(f["value"]))
                hits.append({**f, "score": 0.5, "match_kind": "hybrid", "live": True,
                             "raw_distance": 0.6 - 0.1 * min(near, 3) if near else 1.4})
            return httpx.Response(200, json={"hits": sorted(hits, key=lambda h: h["raw_distance"])[: body.get("n_results", 3)]})
        if path == "/fact/recheck":
            at = (body.get("project"), body.get("key"))
            f = self.facts.get(at)
            if f is None:
                return httpx.Response(404, json={"detail": "no live fact"})
            self.raises.append(body)
            stands = max(f["claimed_at"], f["confirmed_at"] or 0)
            if body.get("at") is not None and body["at"] <= stands:
                return httpx.Response(200, json={"ok": True, "raised": False, "stands_since": stands,
                                                 "why": "the fact was written or confirmed after that"})
            mine = self.flags.setdefault(at, [])
            if any(x["by"] == body["by"] and x["ref"] == body["ref"] for x in mine):
                return httpx.Response(200, json={"ok": True, "raised": False, "stands_since": stands, "why": "already raised"})
            mine.append({"by": body["by"], "ref": body["ref"], "what": body.get("what"), "note": body.get("note"), "at": body.get("at")})
            return httpx.Response(200, json={"ok": True, "raised": True, "stands_since": stands, "why": None})
        if path == "/fact":
            f = self.facts.get((request.url.params.get("project"), request.url.params.get("key")))
            return httpx.Response(200, json=f) if f else httpx.Response(404, json={"detail": "no live fact"})
        if path == "/fact/citations":
            at = (request.url.params.get("project"), request.url.params.get("key"))
            if at not in self.facts:
                return httpx.Response(404, json={"detail": "no live fact"})
            return httpx.Response(200, json={"rests_on": [], "rested_on_by": [], "recheck": list(self.flags.get(at, []))})
        return httpx.Response(404, json={"detail": "Not Found"})


@pytest.fixture
def facts() -> Facts:
    f = Facts()
    f.set("door", "The door is green.")
    return f


@pytest.fixture
def hippo(bridge, hcfg, facts):
    built: list = []

    def _make(model=None, loci=True, **check):
        cfg = hcfg.model_copy(deep=True)
        cfg.sleep.flow = "aging"
        for k, v in check.items():
            setattr(cfg.check, k, v)
        if model is not None:
            cfg.model.url = "http://fake-model"
        mem = MemoryClient("http://memory.test", transport=bridge)
        fact_store = LociClient("http://loci.test", transport=httpx.MockTransport(facts.handler)) if loci else None
        built.extend([mem] + ([fact_store] if fact_store else []))
        h = Hippocampus(cfg, mem, log=lambda m: None, loci=fact_store)
        if model is not None:
            h._call_model = lambda prompt, max_tokens=None: model(prompt)     # type: ignore[method-assign]
        return h
    yield _make
    for c in built:
        c.close()


# Asking a question needs a Memory that takes the check operation. The tests
# install whatever seren-memory is released, which may predate it: there the
# tests that ask are skipped, the way every test in this suite that leans on a
# newer Memory is, and the ones named here, which hold on any Memory, still run.
ON_ANY_MEMORY = {"test_no_fact_store_no_questions", "test_a_memory_from_before_the_operation_is_not_asked",
                 "test_the_checks_can_be_turned_off", "test_the_hippocampus_own_searches_do_not_count_as_recalls",
                 "test_the_settings_load_and_are_known", "test_the_helpers"}


@pytest.fixture(autouse=True)
def a_memory_that_takes_checks(request):
    if request.node.name.split("[")[0] in ON_ANY_MEMORY:
        return
    memory = request.getfixturevalue("memory")
    if "check_ops" not in (memory.get("/health").json().get("features") or []):
        pytest.skip("the installed seren-memory predates check operations")


def _old(memory, content, days=9.0, topic="house"):
    return short(memory, content, topic=topic, ts=time.time() - days * DAY)


def _ops(memory, draft_id):
    return memory.get(f"/drafts/{draft_id}").json()["operations"]


def _answer(memory, h, draft_id, label):
    """Label every check in a draft, approve the rest, and let the chain land."""
    decisions = [({"op": op["index"], "label": label, "basis": WHY} if op["kind"] == "check" else {"op": op["index"], "verdict": "approve"})
                 for op in _ops(memory, draft_id)]
    got = review(memory, draft_id, decisions)
    h.tend()
    return got


def _shorts(memory):
    return {r["id"]: r for r in memory.get("/short", params={"limit": 1000}).json()["entries"]}


# ── the question ─────────────────────────────────────────────────────────────

def test_a_sleep_asks_about_a_sentence_that_sits_near_a_fact(memory, hippo, facts):
    m = short(memory, f"{RED} {GATE}", topic="house")
    rep = hippo().sleep()
    assert rep["error"] is None and rep["operations"] == 1 and rep["quiet"] is False
    # the cores' own line is theirs (test_core_fact_checks), and on a Memory from before it says why there is none
    assert {k: v for k, v in rep["checks"].items() if k != "cores"} == {
        "memories": 1, "searches": 2, "near": 1, "asked": 1, "guessed": 0, "aging_near": 0, "aging_asked": 0, "left": 0}
    (op,) = _ops(memory, rep["draft_id"])
    assert op["kind"] == "check" and op["content"] == RED, "the sentence that sits near, not the whole memory"
    chk = op["check"]
    assert (chk["memory_id"], chk["project"], chk["key"], chk["fact_id"], chk["value"]) == (m, "house", "door", "f-1", "The door is green.")
    assert chk["newer"] == "memory" and chk["guess"] is None and chk["distance"] <= 1.0
    assert cx.asked_already(_shorts(memory)[m]) == {"loci:house/door#f-1"}
    assert set(facts.searched) == {RED, GATE}, "asked a sentence at a time"


def test_the_small_models_guess_rides_beside_the_question_and_a_failed_one_costs_nothing(memory, hippo):
    short(memory, RED)
    asked: list[str] = []

    def guesses(prompt):
        asked.append(prompt)
        return " Different."
    rep = hippo(model=guesses).sleep()
    (op,) = _ops(memory, rep["draft_id"])
    assert op["check"]["guess"] == "different" and rep["checks"]["guessed"] == 1
    assert "FACT: house/door: The door is green." in asked[0] and f"SENTENCE: {RED}" in asked[0]
    _answer(memory, hippo(), rep["draft_id"], "neither")

    short(memory, "The door was red before we sanded it.")

    def falls_over(prompt):
        raise RuntimeError("the model went away")
    again = hippo(model=falls_over).sleep()
    assert again["error"] is None and _ops(memory, again["draft_id"])[0]["check"]["guess"] is None, "asked all the same"
    assert hippo(guess=False, model=guesses).sleep().get("refused"), "one cycle at a time, as ever"


def test_a_pair_is_asked_once_and_again_when_the_fact_changes(memory, hippo, facts):
    short(memory, RED)
    h = hippo()
    first = h.sleep()
    _answer(memory, h, first["draft_id"], "neither")
    quiet = h.sleep()
    assert quiet["draft_id"] is None and quiet["checks"]["asked"] == 0 and quiet["checks"]["near"] == 0
    facts.set("door", "The door is blue.", age_days=0.0)
    third = h.sleep()
    (op,) = _ops(memory, third["draft_id"])
    assert op["check"]["fact_id"] == "f-2" and op["check"]["value"] == "The door is blue."
    assert op["check"]["newer"] == "fact", "the fact is the later word now"


def test_the_nearest_are_asked_first_and_the_rest_wait(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    short(memory, RED)                                     # one word shared with its fact
    short(memory, "The gate squeaks, and it rains a lot.")   # three shared: nearer
    h = hippo(max_pairs=1)
    first = h.sleep()
    assert first["checks"]["near"] == 2 and first["checks"]["asked"] == 1
    assert _ops(memory, first["draft_id"])[0]["check"]["key"] == "gate"
    _answer(memory, h, first["draft_id"], "same")
    assert _ops(memory, h.sleep()["draft_id"])[0]["check"]["key"] == "door", "the one that waited"


def test_an_aging_memory_that_is_asked_about_is_decided_after_the_answer(memory, hippo):
    m = _old(memory, RED)
    h = hippo()
    first = h.sleep()
    assert first["aging_deferred"] == 1 and first["aging"] == 0
    assert [op["kind"] for op in _ops(memory, first["draft_id"])] == ["check"], "asked about, and not let go the same night"
    _answer(memory, h, first["draft_id"], "neither")
    assert m in _shorts(memory)
    second = h.sleep()
    ops = _ops(memory, second["draft_id"])
    assert [op["kind"] for op in ops] == ["age_out"] and ops[0]["source_short_ids"] == [m], "decided, with the answer in"


def test_the_aging_are_asked_about_in_full_on_top_of_the_nights_budget(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    fresh = short(memory, "The gate squeaks, and it rains a lot.")     # nearer its fact, and a day old
    old_red = _old(memory, RED)
    old_blue = _old(memory, "The door looked almost blue in the evening light.")
    h = hippo(max_pairs=1)
    first = h.sleep()
    ops = _ops(memory, first["draft_id"])
    assert [op["kind"] for op in ops] == ["check"] * 3
    assert {op["check"]["memory_id"] for op in ops[:2]} == {old_red, old_blue}, "both aging ones, before the budget is touched"
    assert ops[2]["check"]["memory_id"] == fresh, "and the night's one question still goes to the rest"
    assert (first["checks"]["near"], first["checks"]["asked"], first["checks"]["left"]) == (3, 3, 0)
    assert (first["checks"]["aging_near"], first["checks"]["aging_asked"]) == (2, 2)
    assert first["aging_deferred"] == 2 and first["aging"] == 0, "asked tonight, decided with the answers in"
    _answer(memory, h, first["draft_id"], "neither")
    second = h.sleep()
    assert "aging_deferred" not in second and second["aging"] == 2, "one night, and both are decided"
    assert sorted(i for op in _ops(memory, second["draft_id"]) for i in op["source_short_ids"]) == sorted([old_red, old_blue])


def test_a_memory_that_ages_by_the_sleep_after_this_one_is_asked_about_a_sleep_ahead(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    soon = _old(memory, RED, days=7.0)                     # a day from the end of its week: not tonight's to decide
    short(memory, "The gate squeaks, and it rains a lot.")
    h = hippo(max_pairs=0)
    first = h.sleep()
    (op,) = _ops(memory, first["draft_id"])
    assert op["check"]["memory_id"] == soon, "asked now, outside a budget of none"
    assert (first["checks"]["aging_near"], first["checks"]["aging_asked"], first["checks"]["left"]) == (1, 1, 1)
    assert first["aging"] == 0 and "aging_deferred" not in first, "nothing was up for a verdict tonight"
    _answer(memory, h, first["draft_id"], "neither")
    h._cfg.sleep.interval_seconds = int(2 * DAY)           # the sleep after: now it is at the end of its week
    second = h.sleep()
    assert second["aging"] == 1 and "aging_deferred" not in second, "its answer was in: decided on time"
    assert [(op["kind"], op["source_short_ids"]) for op in _ops(memory, second["draft_id"])] == [("age_out", [soon])]


def test_a_night_with_a_backlog_asks_whole_memories_oldest_first_up_to_the_ceiling(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    old = _old(memory, "The door looked almost blue in the evening light. The gate squeaks, and it rains a lot.", days=9)
    older = _old(memory, f"{RED} {GATE}", days=11)
    h = hippo(max_pairs=5, max_aging_pairs=3)
    first = h.sleep()
    asked = [op["check"]["memory_id"] for op in _ops(memory, first["draft_id"])]
    assert asked == [older, older, old], "the older one whole, then as far into the next as the ceiling reaches"
    assert (first["checks"]["near"], first["checks"]["asked"], first["checks"]["left"]) == (4, 3, 1)
    assert (first["checks"]["aging_near"], first["checks"]["aging_asked"]) == (4, 3)
    assert first["aging_deferred"] == 2, "the one a pair short waits too: nothing is let go with a question unasked"
    _answer(memory, h, first["draft_id"], "neither")
    second = h.sleep()
    assert second["checks"]["asked"] == 1 and second["aging_deferred"] == 1 and second["aging"] == 1
    kinds = {tuple(op["source_short_ids"]) or op["check"]["memory_id"]: op["kind"] for op in _ops(memory, second["draft_id"])}
    assert set(kinds) == {(older,), old} and kinds[old] == "check" and kinds[(older,)] != "check", \
        "the one answered whole gets its verdict (kept or let go); the other gets its last question"


def test_no_ceiling_puts_the_aging_back_inside_the_budget_first_in_line(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    fresh = short(memory, "The gate squeaks, and it rains a lot.")     # nearer its fact, and a day old
    old_red = _old(memory, RED)
    old_blue = _old(memory, "The door looked almost blue in the evening light.")
    h = hippo(max_pairs=1, max_aging_pairs=0)
    first = h.sleep()
    assert first["checks"]["near"] == 3 and first["checks"]["asked"] == 1
    (op,) = _ops(memory, first["draft_id"])
    assert op["kind"] == "check" and op["check"]["memory_id"] in (old_red, old_blue), "an aging one, before the nearer fresh one"
    assert first["aging_deferred"] == 2 and first["aging"] == 0, "the aging one the questions did not reach waits too"
    assert {old_red, old_blue, fresh} <= set(_shorts(memory))


# ── different, and the memory is the newer word ─────────────────────────────

def test_a_newer_memory_that_differs_is_held_flagged_once_and_let_go_when_the_fact_is_looked_at(memory, hippo, facts):
    m = _old(memory, RED)
    h = hippo()
    first = h.sleep()
    got = review(memory, first["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])
    assert got["results"][0]["held"] is True
    tend = h.tend()
    assert tend["holds"] == {"raised": [m], "released": []}
    (flag,) = facts.flags[("house", "door")]
    assert (flag["by"], flag["ref"], flag["what"], flag["note"]) == ("memory", m, "newer", noted(memory, RED, WHY))
    assert flag["at"] == pytest.approx(time.time() - 9 * DAY, abs=60)
    assert h.state["check_flags"] == {m: "loci:house/door"}

    assert "holds" not in h.tend() and len(facts.raises) == 1, "said to the fact store once"
    held = h.sleep()
    assert held["draft_id"] is None and held.get("aging") == 0, "held: not aging, and not asked about again"
    assert m in _shorts(memory)

    facts.confirm("door")                                  # looked at: the fact still holds
    assert h.tend()["holds"] == {"raised": [], "released": [m]}
    assert memory.get("/short/held").json()["count"] == 0 and h.state["check_flags"] == {}
    after = h.sleep()
    assert [op["kind"] for op in _ops(memory, after["draft_id"])] == ["age_out"], "it ages like any other again"


def test_a_fact_confirmed_since_has_nothing_waiting_on_it(memory, hippo, facts):
    m = _old(memory, RED)
    h = hippo()
    first = h.sleep()
    review(memory, first["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])
    facts.confirm("door")                                  # before the hippocampus got there
    assert h.tend()["holds"] == {"raised": [], "released": [m]}
    assert facts.flags.get(("house", "door"), []) == [] and memory.get("/short/held").json()["count"] == 0


def test_a_fact_that_is_gone_has_nothing_waiting_on_it(memory, hippo, facts):
    m = _old(memory, RED)
    h = hippo()
    first = h.sleep()
    review(memory, first["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])
    facts.facts.clear()
    assert h.tend()["holds"] == {"raised": [], "released": [m]}


def test_a_fact_store_that_is_down_loses_nothing(memory, hippo, facts):
    m = _old(memory, RED)
    h = hippo()
    first = h.sleep()
    review(memory, first["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])
    facts.down = True
    assert "holds" not in h.tend() and h.tend()["error"] is None
    assert memory.get("/short/held").json()["count"] == 1 and facts.raises == [], "still held, to be said later"
    facts.down = False
    assert h.tend()["holds"] == {"raised": [m], "released": []}


# ── when there is nobody to ask, or nothing to ask with ─────────────────────

def test_no_fact_store_no_questions(memory, hippo):
    m = _old(memory, RED)
    rep = hippo(loci=False).sleep()
    assert "checks" not in rep and [op["kind"] for op in _ops(memory, rep["draft_id"])] == ["age_out"]
    assert "checked" not in _shorts(memory)[m]["metadata"]


def test_a_fact_store_that_does_not_answer_is_said_and_the_sleep_goes_on(memory, hippo, facts):
    _old(memory, RED)
    facts.down = True
    rep = hippo().sleep()
    assert rep["error"] is None and "did not answer" in rep["checks"]["why_none"]
    assert [op["kind"] for op in _ops(memory, rep["draft_id"])] == ["age_out"], "the night's own work is done"


def test_a_memory_from_before_the_operation_is_not_asked(memory, hippo, monkeypatch):
    short(memory, RED)
    h = hippo()
    monkeypatch.setattr(h._mem, "health", lambda: {"ok": True, "features": ["aging", "age_out"]})
    rep = h.sleep()
    assert rep["draft_id"] is None and "older build" in rep["checks"]["why_none"]


def test_the_checks_can_be_turned_off(memory, hippo, facts):
    short(memory, RED)
    rep = hippo(enabled=False).sleep()
    assert "checks" not in rep and rep["draft_id"] is None and facts.searched == []


# ── its own searches, its lessons, its settings ─────────────────────────────

def test_the_hippocampus_own_searches_do_not_count_as_recalls(memory):
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search":
            sent.append(json.loads(request.content))
        r = memory.request(request.method, request.url.path, content=request.content,
                           headers={"content-type": "application/json"})
        return httpx.Response(r.status_code, content=r.content, headers={"content-type": "application/json"})

    mem = MemoryClient("http://memory.test", transport=httpx.MockTransport(handler))
    try:
        mem.search_cores("the door")
        mem.search_long("the door")
    finally:
        mem.close()
    assert [b["count"] for b in sent] == [False, False]


def test_an_answered_check_is_a_lesson(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    short(memory, RED)
    short(memory, "The gate squeaks, and it rains a lot.")
    h = hippo()
    first = h.sleep()
    ops = _ops(memory, first["draft_id"])
    review(memory, first["draft_id"], [{"op": op["index"], "label": "different" if op["check"]["key"] == "door" else "same", "basis": WHY}
                                       for op in ops])
    rows, counts = cx.label_lessons(h._mem.drafts(limit=1000))
    rows = [r for r in rows if r["messages"][0]["content"].endswith("\nAnswer:")]      # the why of each is its own lesson
    assert {k: v for k, v in counts.items() if k != "basis"} == {"different": 1, "same": 1} and len(rows) == 2
    # every prompt carries the worked examples, which are about a door too: go by the question asked last
    door = next(r for r in rows if r["messages"][0]["content"].rsplit("FACT: ", 1)[1].startswith("house/door"))
    assert door["messages"][1] == {"role": "assistant", "content": "different"}
    assert door["messages"][0]["content"].endswith(f"FACT: house/door: The door is green.\nSENTENCE: {RED}\nAnswer:")
    assert door["messages"][0]["content"].startswith(cx.RULES), "the prompt the small model is given, word for word"
    _, report = consolidator_set(h, h._mem)
    assert report["operations_by_kind"]["label different"] == 1 and report["operations_by_kind"]["label same"] == 1
    assert report["examples"] >= 2


def test_an_answer_with_a_basis_is_two_lessons_and_the_label_stays_one_word(memory, hippo):
    if "check_basis" not in (memory.get("/health").json().get("features") or []):
        pytest.skip("this Memory keeps no basis on an answer (Memory with check_basis, 20 Dec 2026)")
    short(memory, RED)
    h = hippo()
    first = h.sleep()
    (op,) = _ops(memory, first["draft_id"])
    why = "red since Tuesday, where the fact says green"
    review(memory, first["draft_id"], [{"op": op["index"], "label": "different", "basis": why}])
    rows, counts = cx.label_lessons(h._mem.drafts(limit=1000))
    assert counts == {"different": 1, "basis": 1} and len(rows) == 2
    label, because = rows
    assert label["messages"][1] == {"role": "assistant", "content": "different"}, "the answer the sleep reads, as it was"
    assert label["messages"][0]["content"].endswith("\nAnswer:")
    assert because["messages"][1] == {"role": "assistant", "content": why}
    asked = because["messages"][0]["content"]
    assert asked.startswith(cx.WHY_RULES) and asked.endswith(f"FACT: house/door: The door is green.\nSENTENCE: {RED}\nWhy:")
    assert cx.SHOTS not in asked, "the worked examples answer with a word, not a why"
    _, report = consolidator_set(h, h._mem)
    assert report["operations_by_kind"]["why behind a label"] == 1 and "1 why behind a label" in report["say"]


def test_a_question_still_waiting_is_not_a_lesson(memory, hippo):
    short(memory, RED)
    h = hippo()
    h.sleep()
    assert cx.label_lessons(h._mem.drafts(limit=1000)) == ([], {})


def test_the_settings_load_and_are_known(tmp_path):
    path = tmp_path / "seren-hippocampus.yaml"
    path.write_text("loci:\n  url: http://127.0.0.1:7422\n  bearer_token: t0ken\n  timeout_seconds: 5\n"
                    "check:\n  max_pairs: 5\n  max_distance: 0.8\n  guess: false\n", encoding="utf-8")
    cfg = load_config(str(path))
    assert cfg.loci.url == "http://127.0.0.1:7422" and cfg.loci.resolve_bearer() == "t0ken" and cfg.loci.timeout_seconds == 5
    assert (cfg.check.max_pairs, cfg.check.max_distance, cfg.check.guess, cfg.check.enabled) == (5, 0.8, False, True)
    assert cfg.check.max_aging_pairs == 40 and warn_unknown_settings({"check": {"max_aging_pairs": 10}}) == []
    assert warn_unknown_settings({"loci": {"url": "x"}, "check": {"max_pairs": 5}}) == []
    assert "t0ken" not in repr(cfg.loci)


def test_the_helpers():
    assert cx.sentences(f"{RED} Ok. {GATE}") == [RED, GATE], "a sentence too short to ask about is passed over"
    assert cx.sentences("Short.") == ["Short."], "a memory with no long sentence is asked about whole"
    assert cx.sentences("") == [] and len(cx.sentences(" ".join([RED] * 30), cap=4)) == 4
    assert [cx.read_label(a) for a in ("same", " Different.", "I think neither", "sane", "")] == ["same", "different", "neither", None, None]
    assert cx.stands_since({"claimed_at": 5.0, "confirmed_at": 9.0}) == 9.0 and cx.stands_since({"claimed_at": 5.0}) == 5.0
    assert cx.stands_since({}) is None
    assert cx.asked_already({"metadata": {"checked": '["a", "b"]'}}) == {"a", "b"} and cx.asked_already({"metadata": {}}) == set()
