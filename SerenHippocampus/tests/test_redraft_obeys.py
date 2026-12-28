"""
A redraft does what the critique says, and is not thrown away for it.

2 Oct 2026, the first chain to run end to end: 30 operations were denied and
only 10 came back. Seven were withdrawn, as asked. The other thirteen had
OBEYED their critiques and were dropped by this service:

- six "named a core it was not shown": the critique said 'attach to core X' or
  'attach with target_op 7', the model answered X, "7", "12" - and X was not
  among the cores it had been shown, and "7" was not a core id at all
- seven had "no usable operation": the memory was written out in the
  rationale and "content" was left out

The same morning's ask: when a draft is denied, delve into the reason why;
the critique is weighted as true. Pinned here:

- the prompt says the critique is true and gives it first and last
- a core the critique names by its full id is shown, and is a valid target
- a core id may be given by its first 8+ characters
- an operation of the draft, by number: an approved one is its core; one being
  redrafted beside it becomes target_op in the new draft; if that one did not
  come back as a new core, the operation is kept as a new core of its own
- an answer with no content is asked for once more, and the second answer used
"""
from __future__ import annotations

import pytest

from conftest import as_json, review, short


def _core(memory, content: str) -> str:
    did = memory.post("/drafts", json={"operations": [{"kind": "new_core", "content": content, "topic": "t"}]}).json()["id"]
    return review(memory, did, [{"op": 0, "verdict": "approve"}])["results"][0]["long_term_id"]


def _draft(memory, h, ops: list[dict], decisions: list[dict]) -> str:
    full = [{**op, "topic": "t", "source_short_ids": [short(memory, f"fragment for op {i}", "t")]}
            for i, op in enumerate(ops)]
    did = memory.post("/drafts", json={"operations": full, "attempt": 1, "extra": h._stamp()}).json()["id"]
    review(memory, did, decisions)
    return did


def _redraft_ops(memory, t) -> list[dict]:
    return memory.get(f"/drafts/{t['resubmitted'][0]['draft_id']}").json()["operations"]


def _takes(memory, feature: str) -> bool:
    return feature in (memory.get("/health").json().get("features") or [])


def test_the_prompt_says_the_critique_is_true_and_gives_it_first_and_last(memory, make_hippo):
    prompts: list[str] = []

    def model(p):
        prompts.append(p)
        return as_json({"kind": "new_core", "content": "The model runs on port 7200.", "rationale": "as asked"})
    h = make_hippo(model=model)
    _draft(memory, h, [{"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": "SAY THE PORT: the model runs on port 7200"}])
    h.tend()
    p = prompts[-1]
    assert "THE CRITIQUE IS TRUE" in p and "do exactly what it says" in p
    assert p.count("SAY THE PORT: the model runs on port 7200") == 2
    assert p.index("THE CRITIQUE:") < p.index("What you proposed") < p.index("The critique, once more")
    assert 'MUST HAVE "content"' in p


def test_a_core_the_critique_names_is_shown_and_is_a_valid_target(memory, make_hippo):
    wrong = _core(memory, "The user's terms for the assistant.")
    right = _core(memory, "The user did 3D character rigging.")
    prompts: list[str] = []

    def model(p):
        prompts.append(p)
        return as_json({"kind": "attach", "target_core_id": right, "content": "Mostly self-taught 3D art.",
                        "rationale": "moved"})
    h = make_hippo(model=model)
    h._candidates = lambda entries: [{"id": wrong, "content": "The user's terms for the assistant.", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "attach", "content": "x", "target_core_id": wrong}],
           [{"op": 0, "verdict": "deny", "critique": f"Wrong target. Attach to core {right} (the rigging core)."}])
    t = h.tend()
    assert t["model_failures"] == [], "naming the core the reviewer named is not inventing one"
    assert f"({right})" in prompts[-1] and "The user did 3D character rigging." in prompts[-1]
    op = _redraft_ops(memory, t)[0]
    assert (op["kind"], op["target_core_id"], op["content"]) == ("attach", right, "Mostly self-taught 3D art.")


def _episode_under(memory, core: str, content: str) -> str:
    """An episode kept as a satellite of a core; its id."""
    did = memory.post("/drafts", json={"operations": [{"kind": "attach", "content": content, "topic": "t",
                                                       "target_core_id": core,
                                                       "source_short_ids": [short(memory, content, "t")]}]}).json()["id"]
    review(memory, did, [{"op": 0, "verdict": "approve"}])
    sats = memory.get(f"/long/{core}/satellites").json()["satellites"]
    return next(x["id"] for x in sats if x["content"] == content)


@pytest.mark.parametrize("named_as", ["whole", "first characters"])
def test_an_episode_the_critique_names_means_the_core_it_hangs_under(memory, make_hippo, named_as):
    """Seen live 27 Dec 2026: a critique gave an episode's id where a core's
    was meant. The redraft obeyed, was refused for naming a core it had not
    been shown, and was asked again every ten minutes through the night."""
    wrong = _core(memory, "The user's terms for the assistant.")
    right = _core(memory, "The check of memories against the facts, as it was settled.")
    episode = _episode_under(memory, right, "The check went live: a dry preview took 24 seconds.")
    assert episode != right
    prompts: list[str] = []

    def model(p):
        prompts.append(p)
        return as_json({"kind": "attach", "content": "The first night asked five and marked nothing.", "rationale": "moved",
                        "target_core_id": episode if named_as == "whole" else episode[:8]})
    h = make_hippo(model=model)
    h._candidates = lambda entries: [{"id": wrong, "content": "The user's terms for the assistant.", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "attach", "content": "x", "target_core_id": wrong}],
           [{"op": 0, "verdict": "deny", "critique": f"Wrong core. Change only the target: target_core_id = {episode}."}])
    t = h.tend()
    assert t["model_failures"] == [], "the episode the reviewer named is not a core the worker made up"
    p = prompts[-1]
    assert f"({right})" in p and "The check of memories against the facts" in p, "its core is shown"
    assert f"The critique names ({episode}). That is an episode kept under core ({right})" in p
    op = _redraft_ops(memory, t)[0]
    assert (op["kind"], op["target_core_id"]) == ("attach", right), "and the operation lands on that core"


def test_an_episode_named_under_a_core_already_shown_still_means_that_core(memory, make_hippo):
    right = _core(memory, "The check of memories against the facts, as it was settled.")
    episode = _episode_under(memory, right, "The check went live: a dry preview took 24 seconds.")
    h = make_hippo(model=lambda p: as_json({"kind": "attach", "target_core_id": episode, "content": "An episode."}))
    h._candidates = lambda entries: [{"id": right, "content": "The check of memories...", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": f"Not a core of its own: attach it where {episode} hangs."}])
    assert _redraft_ops(memory, h.tend())[0]["target_core_id"] == right


def test_an_answer_one_closing_brace_short_is_closed_and_used(memory, make_hippo):
    """Seen live 28 Dec 2026: the right kind, the right core, the memory in
    full, a rationale, and no final brace. Refused as not JSON, every time."""
    right = _core(memory, "The check of memories against the facts, as it was settled.")
    said: list[str] = []
    answer = ('{"kind": "attach", "target_core_id": "%s", "content": "Four were answered \'same\' and one '
              '\'neither\', and nothing was marked.", "rationale": "as the critique says."' % right)
    h = make_hippo(model=lambda p: answer)
    h._log = said.append
    h._candidates = lambda entries: [{"id": right, "content": "The check of memories...", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": "not its own core: an episode of the check going live"}])
    t = h.tend()
    assert t["model_failures"] == [] and any("stopped short of its closing brace" in m for m in said)
    op = _redraft_ops(memory, t)[0]
    assert (op["kind"], op["target_core_id"]) == ("attach", right)
    assert op["content"] == "Four were answered 'same' and one 'neither', and nothing was marked."


@pytest.mark.parametrize("answer", [
    '{"kind": "attach", "content": "Four were answered',                      # stopped inside a string: cut off
    '{"kind": "attach", "content": "all of it",',                             # stopped waiting for the next key
    'I would attach it to the other core.',                                   # no object at all
])
def test_an_answer_that_was_cut_off_is_not_closed(memory, make_hippo, answer):
    h = make_hippo(model=lambda p: answer)
    assert h._closed(answer) == answer
    _draft(memory, h, [{"kind": "new_core", "content": "x"}], [{"op": 0, "verdict": "deny", "critique": "say it whole"}])
    assert "not the JSON asked for" in h.tend()["model_failures"][0]["why"]


def test_a_redraft_that_names_no_place_goes_where_the_critique_says(memory, make_hippo):
    """Seen live 27 Dec 2026: 'make this an attach to the core op 1 created'
    came back as an attach to nothing and was dropped at every tend."""
    said: list[str] = []
    h = make_hippo(model=lambda p: as_json({"kind": "attach", "content": "", "rationale": "an attach to op 1, as asked"}),
                   flow="aging")
    h._log = said.append
    did = _draft(memory, h, [{"kind": "new_core", "content": "The guard stopped messages over the basis-line idea."},
                             {"kind": "new_core", "content": "The same evening, told again."}],
                 [{"op": 0, "verdict": "approve"},
                  {"op": 1, "verdict": "deny", "critique": "Don't make a second core: make this an attach to the core "
                                                           "op 0 created, with content empty."}])
    made = memory.get(f"/drafts/{did}").json()["operations"][0]["long_term_id"]
    t = h.tend()
    assert any("it goes where the critique says" in m for m in said)
    op = _redraft_ops(memory, t)[0]
    assert (op["kind"], op["target_core_id"]) == ("attach", made)


def test_a_redraft_aimed_at_the_denied_core_again_goes_where_the_critique_says(memory, make_hippo):
    """Ten of these in the week of 22 Dec 2026: 'still the wrong core, the
    redraft aimed at it again', with the right core's id in the critique."""
    wrong = _core(memory, "The retell operation.")
    right = _core(memory, "The verbatim loop, found and fixed.")
    second = _core(memory, "Chad's goodnights.")
    h = make_hippo(model=lambda p: as_json({"kind": "attach", "target_core_id": wrong, "content": "The first sleep on the fix.",
                                             "rationale": "Wrong core. Attach to the verbatim loop."}))
    h._candidates = lambda entries: [{"id": wrong, "content": "The retell operation.", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "attach", "content": "x", "target_core_id": wrong}],
           [{"op": 0, "verdict": "deny", "critique": f"Wrong core: {wrong[:8]} is the retell operation. Attach to {right} "
                                                     f"(the verbatim loop), also {second} (a goodnight)."}])
    op = _redraft_ops(memory, h.tend())[0]
    assert op["target_core_id"] == right, "the one place the critique names; the one after 'also' is a second home"


@pytest.mark.parametrize("critique", [
    "Right core, but say the port. Compare how {other} words it.",              # the target is not what is wrong
    "Wrong core. It belongs on {other} or on {third}.",                         # two places: nobody guesses
    "Wrong core. Find the one about the model.",                                # no place named
])
def test_a_redraft_stays_where_it_was_aimed_unless_the_critique_names_one_other_place(memory, make_hippo, critique):
    aimed = _core(memory, "The model core.")
    other = _core(memory, "Another core.")
    third = _core(memory, "A third core.")
    h = make_hippo(model=lambda p: as_json({"kind": "attach", "target_core_id": aimed, "content": "Reworded."}))
    h._candidates = lambda entries: [{"id": aimed, "content": "The model core.", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "attach", "content": "x", "target_core_id": aimed}],
           [{"op": 0, "verdict": "deny", "critique": critique.format(other=other, third=third)}])
    assert _redraft_ops(memory, h.tend())[0]["target_core_id"] == aimed


def test_a_core_id_may_be_given_by_its_first_characters(memory, make_hippo):
    right = _core(memory, "The model core.")
    h = make_hippo(model=lambda p: as_json({"kind": "attach", "target_core_id": right[:8], "content": "An episode."}))
    h._candidates = lambda entries: [{"id": right, "content": "The model core.", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": f"make it an attach to core {right[:8]}"}])
    assert _redraft_ops(memory, h.tend())[0]["target_core_id"] == right


def test_an_approved_operation_named_by_number_is_its_core(memory, make_hippo):
    """'Attach with target_op 0', and the model answers target_core_id "0"."""
    prompts: list[str] = []

    def model(p):
        prompts.append(p)
        return as_json({"kind": "attach", "target_core_id": "0", "content": "Playtested time and time again."})
    h = make_hippo(model=model)
    h._candidates = lambda entries: []                                           # type: ignore
    did = _draft(memory, h, [{"kind": "new_core", "content": "Tidewater is the user's board game."},
                             {"kind": "new_core", "content": "x"}],
                 [{"op": 0, "verdict": "approve"},
                  {"op": 1, "verdict": "deny", "critique": "Make this an attach with target_op 0 (the Tidewater core)."}])
    made = memory.get(f"/drafts/{did}").json()["operations"][0]["long_term_id"]
    t = h.tend()
    assert f"op 0: approved - it is core ({made}) now" in prompts[-1]
    op = _redraft_ops(memory, t)[0]
    assert (op["kind"], op["target_core_id"]) == ("attach", made)


def test_an_operation_being_redrafted_beside_it_becomes_target_op(memory, make_hippo):
    if not _takes(memory, "target_op"):
        pytest.skip("the installed seren-memory predates target_op")

    def model(p):
        if "What you proposed (operation 1)" in p:
            assert "op 0: denied too and being redrafted now" in p
            return as_json({"kind": "attach", "target_op": 0, "content": "The Boss expansion is half baked."})
        return as_json({"kind": "new_core", "content": "Tidewater is the user's tile-laying board game."})
    h = make_hippo(model=model)
    h._candidates = lambda entries: []                                           # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "a game"}, {"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": "say which game and what kind"},
            {"op": 1, "verdict": "deny", "critique": "Attach with target_op 0, the Tidewater core op 0 should become."}])
    ops = _redraft_ops(memory, h.tend())
    assert [o["kind"] for o in ops] == ["new_core", "attach"]
    assert ops[1]["target_op"] == 0 and ops[1]["target_core_id"] is None and "_wants_op" not in ops[1]
    assert ops[1]["content"] == "The Boss expansion is half baked."


def test_if_that_operation_did_not_come_back_as_a_new_core_this_one_is_kept_as_one(memory, make_hippo):
    said: list[str] = []

    def model(p):
        if "What you proposed (operation 1)" in p:
            return as_json({"kind": "attach", "target_core_id": "0", "content": "The Boss expansion is half baked."})
        return as_json({"withdraw": True, "rationale": "a duplicate"})
    h = make_hippo(model=model)
    h._log = said.append
    h._candidates = lambda entries: []                                           # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "a game"}, {"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": "withdraw, a duplicate"},
            {"op": 1, "verdict": "deny", "critique": "attach with target_op 0"}])
    ops = _redraft_ops(memory, h.tend())
    assert len(ops) == 1 and ops[0]["kind"] == "new_core" and ops[0]["target_core_id"] is None
    assert ops[0]["content"] == "The Boss expansion is half baked.", "kept, for the reviewer to place"
    assert any("did not come back as a new core" in m for m in said)


def test_an_answer_with_no_content_is_asked_for_once_more(memory, make_hippo):
    """The memory written into the rationale, and "content" left out."""
    core = _core(memory, "The model core.")
    prompts: list[str] = []

    def model(p):
        prompts.append(p)
        if len(prompts) == 1:
            return as_json({"kind": "attach", "target_core_id": core,
                            "rationale": "26 Sept 2026: the first chain finished on the new model."})
        return as_json({"kind": "attach", "target_core_id": core,
                        "content": "26 Sept 2026: the first chain finished on the new model.", "rationale": "dated"})
    h = make_hippo(model=model)
    h._candidates = lambda entries: [{"id": core, "content": "The model core.", "topic": "t"}]   # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "x"}],
           [{"op": 0, "verdict": "deny", "critique": "make it a dated satellite"}])
    t = h.tend()
    assert len(prompts) == 2 and 'has no "content"' in prompts[1] and prompts[1].startswith(prompts[0])
    assert _redraft_ops(memory, t)[0]["content"] == "26 Sept 2026: the first chain finished on the new model."


def test_asked_twice_and_still_nothing_it_is_dropped_and_said(memory, make_hippo):
    said: list[str] = []
    calls: list[str] = []

    def model(p):
        calls.append(p)
        return as_json({"kind": "new_core", "rationale": "the memory, in the wrong place"})
    h = make_hippo(model=model)
    h._log = said.append
    _draft(memory, h, [{"kind": "new_core", "content": "x"}], [{"op": 0, "verdict": "deny", "critique": "say more"}])
    t = h.tend()
    assert len(calls) == 2 and t["resubmitted"] == []
    assert any("no usable operation" in m for m in said)


def test_a_made_up_core_is_still_refused(memory, make_hippo):
    h = make_hippo(model=lambda p: as_json({"kind": "attach", "target_core_id": "f" * 32, "content": "x"}))
    h._candidates = lambda entries: []                                           # type: ignore
    _draft(memory, h, [{"kind": "new_core", "content": "x"}], [{"op": 0, "verdict": "deny", "critique": "attach it somewhere"}])
    t = h.tend()
    assert t["resubmitted"] == [] and "not shown" in t["model_failures"][0]["why"]
