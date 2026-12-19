"""
A verbatim the reviewer marked, denied, and sent somewhere (18 Dec 2026).

A mark says "word for word" (preserve_memory_verbatim), and the hippocampus
reads it as "a core of its own". A part of a story that already has a core is
word for word AND belongs under that core. The reviewer said so in the
critique, the hippocampus does not redraft a marked verbatim, and so seven
marked memories on one house were proposed as cores and denied every night.
Pinned here:

- denied with "attach it to <core>", it comes back as an attach to that core
  with no text of its own, so Memory keeps the memory itself there, word for
  word; the model is never asked, and none is needed
- the core named after "attach" is the home; with "also", the other live
  cores named are homes too
- with nowhere to go it leaves the chain as it always did, still marked: no
  core named, an id that is not a live core, or a critique that does not ask
  for an attach
"""
from __future__ import annotations

import pytest

from conftest import as_json, review, short

WORDS = "never piss on a electric fence"


def _core(memory, content: str, topic: str = "t") -> str:
    did = memory.post("/drafts", json={"operations": [
        {"kind": "new_core", "content": content, "topic": topic}]}).json()["id"]
    return review(memory, did, [{"op": 0, "verdict": "approve"}])["results"][0]["long_term_id"]


def _marked_and_denied(memory, h, critique: str) -> tuple[str, str]:
    """A marked memory proposed as a verbatim core, and denied with `critique`."""
    a = short(memory, WORDS, "t")
    memory.post(f"/short/{a}/preserve")
    did = memory.post("/drafts", json={"operations": [
        {"kind": "verbatim", "content": WORDS, "topic": "t", "source_short_ids": [a]}],
        "attempt": 1, "extra": h._stamp()}).json()["id"]
    review(memory, did, [{"op": 0, "verdict": "deny", "critique": critique}])
    return a, did


def _under(memory, core_id: str) -> list[str]:
    return [s["content"] for s in memory.get("/long", params={"include_satellites": True}).json()["entries"]
            if (s.get("metadata") or {}).get("kind") == "satellite"
            and core_id in ([(s.get("metadata") or {}).get("core_id")] + list((s.get("metadata") or {}).get("also_core_ids") or []))]


def _in_short(memory, short_id: str) -> list[dict]:
    return [e for e in memory.get("/short", params={"limit": 50}).json()["entries"] if e["id"] == short_id]


@pytest.mark.parametrize("with_model", [True, False])
def test_denied_and_sent_to_a_core_it_goes_there_word_for_word(memory, make_hippo, with_model):
    asked: list[str] = []
    h = make_hippo(model=(lambda p: asked.append(p) or as_json({"kind": "new_core", "content": "reworded"}))) \
        if with_model else make_hippo()
    fence = _core(memory, "Lessons about electric fences, learned the hard way.")
    a, did = _marked_and_denied(memory, h, f"Not a core of its own: redraft as an attach to core {fence}, "
                                           "keeping the words exactly.")
    t = h.tend()
    assert asked == [], "nobody writes anything, so the model is never asked"
    assert len(t["resubmitted"]) == 1 and "withdrawn" not in t and t["ended"] == []
    again = memory.get(f"/drafts/{t['resubmitted'][0]['draft_id']}").json()
    (op,) = again["operations"]
    assert (op["kind"], op["target_core_id"], op["content"], op["source_short_ids"]) == ("attach", fence, "", [a])
    assert op["redraft_of"] == 0 and op["restated_content"] is None and op["also_target_core_ids"] == []

    review(memory, again["id"], [{"op": 0, "verdict": "approve"}])
    assert _under(memory, fence) == [WORDS], "the memory itself, its words as they were"
    assert _in_short(memory, a) == [], "and it has left short-term by a verdict"
    core = next(e for e in memory.get("/long").json()["entries"] if e["id"] == fence)
    assert core["content"] == "Lessons about electric fences, learned the hard way.", "the core's own wording is untouched"


def test_the_core_after_attach_is_the_home_and_also_names_the_others(memory, make_hippo):
    h = make_hippo()
    farm = _core(memory, "Things that happened on the farm.")
    fence = _core(memory, "Lessons about electric fences, learned the hard way.")
    a, did = _marked_and_denied(
        memory, h, f"The same afternoon as the one on {farm}. Redraft as an attach to core {fence}, also under {farm}.")
    (op,) = memory.get(f"/drafts/{h.tend()['resubmitted'][0]['draft_id']}").json()["operations"]
    assert op["target_core_id"] == fence, "the one named after 'attach', not the first one mentioned"
    assert op["also_target_core_ids"] == [farm]


def test_another_core_only_mentioned_is_not_a_home(memory, make_hippo):
    h = make_hippo()
    farm = _core(memory, "Things that happened on the farm.")
    fence = _core(memory, "Lessons about electric fences, learned the hard way.")
    _marked_and_denied(memory, h, f"This is not about {farm}. Redraft as an attach to core {fence}.")
    (op,) = memory.get(f"/drafts/{h.tend()['resubmitted'][0]['draft_id']}").json()["operations"]
    assert op["target_core_id"] == fence and op["also_target_core_ids"] == []


def test_with_nowhere_to_go_it_leaves_the_chain_still_marked(memory, make_hippo):
    fence = _core(memory, "Lessons about electric fences, learned the hard way.")
    episode = short(memory, "the fence bit back", "t")
    did = memory.post("/drafts", json={"operations": [
        {"kind": "attach", "target_core_id": fence, "topic": "t", "source_short_ids": [episode]}]}).json()["id"]
    review(memory, did, [{"op": 0, "verdict": "approve"}])
    (satellite,) = [s["id"] for s in memory.get("/long", params={"include_satellites": True}).json()["entries"]
                    if (s.get("metadata") or {}).get("kind") == "satellite"]
    for critique in ("not now",
                     f"this is already told on core {fence}; let it be",              # names a core, asks for no attach
                     f"redraft as an attach to {satellite}",                          # an episode, not a core
                     "redraft as an attach to core 0123456789abcdef0123456789abcdef",  # no such core
                     f"redraft as an attach to core {fence[:8]}"):                    # not the whole id
        h = make_hippo(model=lambda p: pytest.fail("a marked verbatim is never the worker's to reword"))
        a, chain = _marked_and_denied(memory, h, critique)
        t = h.tend()
        assert t["resubmitted"] == [] and t["withdrawn"] == {chain: 1} and chain in t["ended"], critique
        kept = _in_short(memory, a)
        assert kept and kept[0]["metadata"].get("verbatim"), critique
        memory.delete(f"/short/{a}/preserve")
        memory.delete(f"/short/{a}")
