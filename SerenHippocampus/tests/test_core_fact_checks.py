"""
The cores set against the facts (18 Dec 2026; seren_hippocampus.checks).

A core is not about to be let go, so nothing about it is urgent. But a core is
what a recall leads with, and one that disagrees with a fact is wrong in front
of everybody, whichever of the two is the newer. So every sleep sets the cores
against the store of facts as well. Run here against the real Memory app and
the stand-in fact store of test_fact_checks. Pinned:

- a sleep asks about a core's sentence that sits near a fact, and says which
  words it asked about
- a pair is asked once; a reworded core is asked about its new sentence, and
  a fact that changes is asked about again
- the cores have a tighter net than the short-terms, and a share of the
  night's questions of their own, nearest first
- the cores can be turned off, and a Memory from before the operation is not
  asked (the short-terms still are, and the report says why)
- "different": Memory marks the core and nothing is held. Where the core is
  the newer word the tend raises a recheck on the fact, once
- a fact said to still hold leaves the mark: the core is the one behind
- the mark is dropped when the fact has a new value, when the fact is gone,
  and when the core no longer says the sentence
- where the fact is the newer word nothing is raised, and the mark stays
- a fact store that is down loses nothing
- an answered check about a core is a lesson like any other
"""
from __future__ import annotations

import time

import httpx
import pytest

from seren_hippocampus import checks as cx
from seren_hippocampus.config import load_config, warn_unknown_settings
from seren_hippocampus.loci_client import LociClient
from seren_hippocampus.memory_client import MemoryClient
from seren_hippocampus.sleep import Hippocampus

from conftest import cores, noted, review, short

WHY = "red on Tuesday, where the fact says green"
from test_fact_checks import Facts

RED = "The front door was painted red in the spring."
ROOF = "The shed roof was patched with tar paper."
GATE = "The side gate squeaks whenever it rains hard."
ON_ANY_MEMORY = {"test_the_settings_load_and_are_known", "test_the_helpers"}


@pytest.fixture
def facts() -> Facts:
    f = Facts()
    f.set("door", "The door is green.")
    return f


@pytest.fixture
def hippo(bridge, hcfg, facts):
    built: list = []

    def _make(model=None, **check):
        cfg = hcfg.model_copy(deep=True)
        cfg.sleep.flow = "aging"
        for k, v in check.items():
            setattr(cfg.check, k, v)
        if model is not None:
            cfg.model.url = "http://fake-model"
        mem = MemoryClient("http://memory.test", transport=bridge)
        fact_store = LociClient("http://loci.test", transport=httpx.MockTransport(facts.handler))
        built.extend([mem, fact_store])
        h = Hippocampus(cfg, mem, log=lambda m: None, loci=fact_store)
        if model is not None:
            h._call_model = lambda prompt, max_tokens=None: model(prompt)     # type: ignore[method-assign]
        return h
    yield _make
    for c in built:
        c.close()


@pytest.fixture(autouse=True)
def a_memory_that_takes_a_check_about_a_core(request):
    if request.node.name.split("[")[0] in ON_ANY_MEMORY:
        return
    memory = request.getfixturevalue("memory")
    if "core_checks" not in (memory.get("/health").json().get("features") or []):
        pytest.skip("the installed seren-memory predates a check about a core")


def _core(memory, h, statement, episode="Spent the weekend on the house and wrote none of it down."):
    """A core, made the way cores are made: a draft, approved, its chain landed."""
    r = memory.post("/drafts", json={"summary": "a core", "operations": [
        {"kind": "new_core", "topic": "house", "content": statement,
         "source_short_ids": [short(memory, episode, topic="house")]}]})
    assert r.status_code == 200, r.text
    made = review(memory, r.json()["id"], [{"op": 0, "verdict": "approve"}])["results"][0]["long_term_id"]
    h.tend()
    return made


def _ops(memory, draft_id):
    return memory.get(f"/drafts/{draft_id}").json()["operations"]


def _answer(memory, h, draft_id, label):
    got = review(memory, draft_id, [{"op": op["index"], "label": label, "basis": WHY} for op in _ops(memory, draft_id)])
    return got, h.tend()


def _marked(memory):
    return memory.get("/long/at-odds").json()


def _name(core, sentence, key="door"):
    return f"{core}|loci:house/{key}|{cx.part(sentence)}"


# ── the question ─────────────────────────────────────────────────────────────

def test_a_sleep_asks_about_a_core_sentence_that_sits_near_a_fact(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, f"{RED} {ROOF}")
    rep = h.sleep()
    assert rep["error"] is None and rep["operations"] == 1 and rep["quiet"] is False
    assert rep["checks"]["cores"] == {"cores": 1, "searches": 2, "near": 1, "asked": 1, "guessed": 0}
    assert rep["checks"]["asked"] == 0, "the short-terms' own count is theirs"
    (op,) = _ops(memory, rep["draft_id"])
    chk = op["check"]
    assert op["kind"] == "check" and op["content"] == RED, "the sentence that sits near, not the whole core"
    assert (chk["memory_id"], chk["tier"], chk["key"], chk["fact_id"], chk["value"]) == (core, "long", "door", "f-1", "The door is green.")
    assert chk["part"] == cx.part(RED) and chk["newer"] == "memory" and chk["distance"] <= 0.8
    assert chk["memory_at"] == pytest.approx(time.time(), abs=60), "when the core's words were written"
    assert cx.asked_already(cores(memory)[core]) == {f"loci:house/door#f-1~{cx.part(RED)}"}
    assert {RED, ROOF} <= set(facts.searched), "asked a sentence at a time"


def test_a_pair_is_asked_once_a_reworded_core_again_and_a_changed_fact_again(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, f"{RED} {ROOF}")
    first = h.sleep()
    _answer(memory, h, first["draft_id"], "neither")
    quiet = h.sleep()
    assert quiet["draft_id"] is None and quiet["checks"]["cores"] == {"cores": 1, "searches": 2, "near": 0, "asked": 0, "guessed": 0}

    blue = "The front door has been blue since the autumn."
    store = memory.app.state.store
    store._restate_long(core, f"{blue} {ROOF}", dict(store._long_row(core)["metadata"]))
    second = h.sleep()
    (op,) = _ops(memory, second["draft_id"])
    assert op["content"] == blue and op["check"]["part"] == cx.part(blue), "new words are a new question"
    _answer(memory, h, second["draft_id"], "neither")
    assert h.sleep()["draft_id"] is None

    facts.set("door", "The door is blue.", age_days=0.0)
    third = h.sleep()
    (op,) = _ops(memory, third["draft_id"])
    assert (op["check"]["fact_id"], op["check"]["value"], op["check"]["newer"]) == ("f-2", "The door is blue.", "fact")


def test_the_cores_have_a_tighter_net_than_the_short_terms(memory, hippo):
    h = hippo(core_max_distance=0.45)                      # one shared word sits at 0.5 in the stand-in
    _core(memory, h, RED)
    m = short(memory, "We painted the door red on Tuesday.", topic="house")
    rep = h.sleep()
    (op,) = _ops(memory, rep["draft_id"])
    assert op["check"]["memory_id"] == m and op["check"]["tier"] == "short", "near enough for a short-term"
    assert rep["checks"]["cores"]["near"] == 0 and rep["checks"]["cores"]["asked"] == 0, "and not for a core"


def test_the_cores_have_a_share_of_their_own_and_the_nearest_are_asked_first(memory, hippo, facts):
    facts.set("gate", "The gate squeaks when it rains.")
    h = hippo(max_pairs=1, max_core_pairs=1)
    door = _core(memory, h, RED)                           # one word shared with its fact
    gate = _core(memory, h, GATE, episode="Oiled nothing and listened to the garden all afternoon.")
    m = short(memory, "We painted the door red on Tuesday.", topic="house")
    first = h.sleep()
    assert first["checks"]["asked"] == 1 and first["checks"]["cores"]["near"] == 2 and first["checks"]["cores"]["asked"] == 1
    asked = [(op["check"]["tier"], op["check"]["memory_id"]) for op in _ops(memory, first["draft_id"])]
    assert asked == [("short", m), ("long", gate)], "the short-term's question, then the nearest core's, each from its own share"
    _answer(memory, h, first["draft_id"], "same")
    second = h.sleep()
    assert [(op["check"]["tier"], op["check"]["memory_id"]) for op in _ops(memory, second["draft_id"])] == [("long", door)], \
        "the core that waited"


def test_the_cores_can_be_turned_off(memory, hippo, facts):
    h = hippo(cores=False)
    _core(memory, h, RED)
    rep = h.sleep()
    assert rep["draft_id"] is None and "cores" not in rep["checks"] and RED not in facts.searched


def test_a_memory_from_before_is_asked_about_its_short_terms_only(memory, hippo, monkeypatch):
    h = hippo()
    _core(memory, h, RED)
    m = short(memory, "We painted the door red on Tuesday.", topic="house")
    monkeypatch.setattr(h._mem, "health", lambda: {"ok": True, "features": ["aging", "age_out", "check_ops", "holds"]})
    rep = h.sleep()
    assert "older build" in rep["checks"]["cores"]["why_none"] and rep["checks"]["asked"] == 1
    assert [op["check"]["memory_id"] for op in _ops(memory, rep["draft_id"])] == [m]


# ── different ────────────────────────────────────────────────────────────────

def test_a_core_that_differs_is_marked_and_the_fact_is_asked_to_be_looked_at_once(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, f"{RED} {ROOF}")
    rep = h.sleep()
    got, tend = _answer(memory, h, rep["draft_id"], "different")
    assert got["results"][0]["marked"] is True and got["results"][0]["held"] is False
    assert tend["odds"] == {"raised": [_name(core, RED)], "dropped": []}
    (flag,) = facts.flags[("house", "door")]
    assert (flag["by"], flag["ref"], flag["what"], flag["note"]) == ("memory", core, "newer", noted(memory, RED, WHY))
    assert flag["at"] == pytest.approx(time.time(), abs=60)
    assert h.state["odds_flags"] == {_name(core, RED): "raised"}
    assert memory.get("/short/held").json()["count"] == 0, "nothing is held: a core does not age out"

    assert "odds" not in h.tend() and len(facts.raises) == 1, "said to the fact store once"
    assert h.sleep()["draft_id"] is None, "and not asked about again"

    facts.confirm("door")                                  # looked at: the fact still holds
    assert "odds" not in h.tend() and len(facts.raises) == 1
    assert _marked(memory)["count"] == 1, "then the core is the one behind, and the mark stays for whoever lives here"


def test_a_fact_with_a_new_value_drops_the_mark_and_is_asked_about_again(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, RED)
    _answer(memory, h, h.sleep()["draft_id"], "different")
    assert _marked(memory)["count"] == 1
    facts.set("door", "The door is red.", age_days=0.0)
    assert h.tend()["odds"] == {"raised": [], "dropped": [_name(core, RED)]}
    assert _marked(memory)["count"] == 0 and h.state["odds_flags"] == {}
    (op,) = _ops(memory, h.sleep()["draft_id"])
    assert op["check"]["fact_id"] == "f-2" and op["check"]["memory_id"] == core, "the new value is its own question"


def test_a_fact_that_is_gone_drops_the_mark(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, RED)
    _answer(memory, h, h.sleep()["draft_id"], "different")
    facts.facts.clear()
    assert h.tend()["odds"] == {"raised": [], "dropped": [_name(core, RED)]}
    assert _marked(memory)["count"] == 0


def test_a_core_that_no_longer_says_it_drops_the_mark(memory, hippo):
    h = hippo()
    core = _core(memory, h, f"{RED} {ROOF}")
    _answer(memory, h, h.sleep()["draft_id"], "different")
    store = memory.app.state.store
    store._restate_long(core, f"The front door is green again. {ROOF}", dict(store._long_row(core)["metadata"]))
    assert h.tend()["odds"] == {"raised": [], "dropped": [_name(core, RED)]}
    assert _marked(memory)["count"] == 0
    assert cores(memory)[core]["content"].startswith("The front door is green again."), "only the mark went"


def test_where_the_fact_is_the_newer_word_nothing_is_raised_and_the_mark_stays(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, RED)
    facts.set("door", "The door is green.", age_days=0.0)    # written after the core was
    rep = h.sleep()
    assert _ops(memory, rep["draft_id"])[0]["check"]["newer"] == "fact"
    got, tend = _answer(memory, h, rep["draft_id"], "different")
    assert got["results"][0]["marked"] is True and "odds" not in tend and facts.raises == []
    assert [e["id"] for e in _marked(memory)["entries"]] == [core], "the core is behind, and says so"
    assert "odds" not in h.tend() and facts.raises == []


def test_a_fact_store_that_is_down_loses_nothing(memory, hippo, facts):
    h = hippo()
    core = _core(memory, h, RED)
    rep = h.sleep()
    review(memory, rep["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])
    facts.down = True
    tend = h.tend()
    assert "odds" not in tend and tend["error"] is None and _marked(memory)["count"] == 1 and facts.raises == []
    facts.down = False
    assert h.tend()["odds"] == {"raised": [_name(core, RED)], "dropped": []}


def test_a_fact_store_that_stops_answering_costs_the_cores_their_questions_only(memory, hippo, facts, monkeypatch):
    h = hippo()
    _core(memory, h, RED)
    real = h._mem.long_entries

    def falls_over(**kw):
        facts.down = True                                  # the short-terms were asked; then the store went away
        return real(**kw)
    monkeypatch.setattr(h._mem, "long_entries", falls_over)
    m = short(memory, "We painted the door red on Tuesday.", topic="house")
    rep = h.sleep()
    assert rep["error"] is None and rep["checks"]["asked"] == 1 and "503" in rep["checks"]["cores"]["why_none"]
    assert [op["check"]["memory_id"] for op in _ops(memory, rep["draft_id"])] == [m]


# ── its lessons, its settings, its helpers ───────────────────────────────────

def test_an_answered_check_about_a_core_is_a_lesson(memory, hippo):
    h = hippo()
    _core(memory, h, RED)
    _answer(memory, h, h.sleep()["draft_id"], "different")
    rows, counts = cx.label_lessons(h._mem.drafts(limit=1000))
    assert {k: v for k, v in counts.items() if k != "basis"} == {"different": 1}
    assert rows[0]["messages"][0]["content"].endswith(f"FACT: house/door: The door is green.\nSENTENCE: {RED}\nAnswer:")
    assert rows[0]["messages"][1] == {"role": "assistant", "content": "different"}


def test_the_settings_load_and_are_known(tmp_path):
    path = tmp_path / "seren-hippocampus.yaml"
    path.write_text("loci:\n  url: http://127.0.0.1:7422\ncheck:\n  cores: false\n  core_max_distance: 0.7\n"
                    "  max_core_pairs: 2\n", encoding="utf-8")
    cfg = load_config(str(path))
    assert (cfg.check.cores, cfg.check.core_max_distance, cfg.check.max_core_pairs) == (False, 0.7, 2)
    assert (load_config(str(tmp_path / "none.yaml")).check.cores, cfg.check.max_pairs) == (True, 20)
    assert warn_unknown_settings({"check": {"cores": True, "core_max_distance": 0.8, "max_core_pairs": 5}}) == []


def test_the_helpers():
    assert cx.part("  The Door   is green. ") == cx.part("the door is green.") and len(cx.part(RED)) == 10
    assert cx.part(RED) != cx.part(ROOF)
    hit = {"project": "house", "key": "door", "id": "f-1"}
    assert cx.token(hit) == "loci:house/door#f-1" and cx.token(hit, "abc") == "loci:house/door#f-1~abc"
    assert cx.worded_at({"metadata": {"created_at": 5.0, "restated_at": 9.0, "last_confirmed": 99.0}}) == 9.0, \
        "when its words were written, not when it was last supported"
    assert cx.worded_at({"metadata": {"created_at": 5.0}}) == 5.0 and cx.worded_at({"metadata": {}}) is None
