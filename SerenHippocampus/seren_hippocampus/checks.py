"""
seren_hippocampus.checks
════════════════════════════════════════════════════════════════════════

A memory set against the facts (17 Dec 2026).

A memory and a fact can disagree. When the fact is the newer word the memory
is history, and nothing is wrong. When the MEMORY is the newer word, the fact
is behind and the memory may be the only place the newer word is - and a
memory at the end of its week is about to be let go. So every sleep, each
short-term memory is set against the store of facts (SerenLoci), sentence by
sentence, and wherever a sentence sits near a fact it has not been set against
before, the sleep ASKS: a `check` operation in the night's draft, answered by
the reviewer with a label - same, different, neither.

WHO DECIDES WHAT.
- nearness finds the pair: the fact store's own search, asked directly. It
  finds the neighbourhood and not the claim (measured, 15 Dec 2026: the one
  real conflict in a sample sat below two same-topic neighbours), so it only
  picks what to ask about
- the small model may GUESS the label, and the guess rides beside the question.
  Measured on 68 hand-labelled pairs (16 Dec 2026), a 1.7B drafting model with
  four worked examples got 47 right, found 2 of 6 real conflicts and raised 4
  false ones: a guess, and never a verdict. With no model there is no guess
- the reviewer answers. Where nobody can train a small model, that is the
  whole of it, and nothing here needs one
- which of the two is RIGHT is nobody's here. A "different" where the memory is
  the newer holds the memory in short-term and raises a recheck on the fact;
  whoever lives in the fact store settles it there

WHY EVERY SHORT-TERM, EVERY NIGHT. A pair is asked once: Memory marks a memory
with each fact it was set against, by the fact's own id. A fact that changes
has a new id, so the memories near it are asked again without anything having
to notice the change; a new memory has no marks at all. Nothing is kept here
to say what was looked at, and nearness is a few milliseconds a sentence.

AN AGING MEMORY IS ASKED ABOUT BEFORE IT IS DECIDED. One with a question in
tonight's draft gets no verdict tonight: letting it go while asking whether it
is the newer word would answer the question by losing it. It is decided at
the next sleep, with the answer in.

AND ASKED ABOUT IN TIME (22 Dec 2026). Waiting for an answer is only safe
when the answer comes. With one small budget for every question of the night,
nearest first, twenty memories at the end of their week each got their nearest
pair asked and none got all of them, so none could be decided: on one house 25
sat past their week behind 263 pairs. So a memory that ages by the sleep after
this one has every pair of its own asked tonight, on top of the night's
budget, a whole memory at a time and the oldest first. In an ordinary week the
answer is then in a sleep ahead and nothing waits at all; check.max_aging_pairs
is the ceiling for a night with a backlog.

THE CORES AS WELL (18 Dec 2026). A core is not about to be let go, so nothing
about it is urgent; but a core is what a recall leads with, and one that
disagrees with a fact is wrong in front of everybody, whichever of the two is
the newer. So the cores are set against the facts too, with a tighter net and
a small share of each night's questions. A core is reworded as it grows, so
its questions are marked by the words asked about (part): the same fact set
against a sentence the core did not have last month is a new question. A
"different" holds nothing. Memory marks the core as at odds with the fact; the
tend raises a recheck on the fact where the core is the newer, and drops the
mark once the fact has a new value or the core no longer says the sentence.
A mark that still stands is for whoever lives there to settle.

THE LESSONS. Every answered check is an example for the small model: the
prompt below with the fact and the sentence, and the label the reviewer gave.
They ride in the same training set as the drafting lessons.

AND THE WHY (20 Dec 2026). A label teaches what was answered and not why, and
the why is the hard part: nearness hands the model same-topic neighbours, and
telling one of those from a real disagreement is the whole job. So a reviewer
can say what the label rests on (Memory keeps it as check.basis), and an
answer with a basis is TWO lessons: the label, asked exactly as the sleep asks
it, and the basis, asked of the same fact and sentence as its own question
(why_prompt). Two rows and not one "basis, then label" answer, because the
sleep reads the label from the first word of an eight-token answer
(read_label), and a model taught to talk first would answer nothing in eight
tokens and could name a label in passing. Taught as its own task, the why
shapes what the model attends to and the label stays one word: the split
"distilling step by step" (Hsieh et al., 2023) found best for small models.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any, Optional

LABELS = ("same", "different", "neither")

RULES = """Compare one SENTENCE with one FACT and answer with a single word.

same: the sentence says what the fact says.
different: the sentence is about the same thing as the fact and says something the fact does not agree with, such as another value, a change or a correction.
neither: the sentence is about something else, or it is a question or a plan, or it neither agrees nor disagrees with the fact.
"""

# Four worked examples. Without them the same model called "neither" once in
# thirty-eight; with them, twenty-eight times (16 Dec 2026).
SHOTS = """
FACT: house/door: The door is green.
SENTENCE: We painted the door green last spring.
Answer: same

FACT: house/door: The door is green.
SENTENCE: The door has been red since Tuesday.
Answer: different

FACT: house/door: The door is green.
SENTENCE: Should we paint the door, or leave it until the fence is done?
Answer: neither

FACT: house/door: The door is green.
SENTENCE: The gate squeaks when it rains.
Answer: neither
"""


def sentences(text: Any, min_chars: int = 25, cap: int = 12) -> list[str]:
    """A memory as the sentences worth asking about: a long memory smears
    across everything it mentions, and a sentence does not. A memory with no
    sentence long enough is asked about whole."""
    whole = " ".join(str(text or "").split())
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", whole) if len(p.strip()) >= min_chars]
    return (parts or ([whole] if whole else []))[: max(1, int(cap))]


def fact_line(project: Any, key: Any, value: Any) -> str:
    return f"{project or '*'}/{key}: {' '.join(str(value or '').split())}"


def label_prompt(fact: str, sentence: str) -> str:
    return f"{RULES}{SHOTS}\nFACT: {fact}\nSENTENCE: {' '.join(str(sentence or '').split())}\nAnswer:"


WHY_RULES = """Compare one SENTENCE with one FACT. In a line, say what decides whether the sentence says the same as the fact, something different, or neither: the words that agree, the value that differs, or why the two are not about the same claim.
"""


def why_prompt(fact: str, sentence: str) -> str:
    """The question a basis answers: the same fact and sentence as the
    label's, asked for the why and not the word."""
    return f"{WHY_RULES}\nFACT: {fact}\nSENTENCE: {' '.join(str(sentence or '').split())}\nWhy:"


def read_label(answer: Any) -> Optional[str]:
    """The first of the three words in an answer, or None."""
    low = str(answer or "").strip().lower()
    found = [(low.find(w), w) for w in LABELS if w in low]
    return min(found)[1] if found else None


def token(hit: dict[str, Any], part: Optional[str] = None) -> str:
    """How Memory marks a memory as set against this value of this fact; with
    `part`, against these words of the memory and no others."""
    at = f"loci:{hit.get('project') or '*'}/{hit.get('key')}"
    return (f"{at}#{hit['id']}" if hit.get("id") else at) + (f"~{part}" if part else "")


def part(sentence: Any) -> str:
    """A short mark for the words a core was asked about. The same sentence
    gives the same mark however it is spaced or cased; any other sentence is
    another question."""
    return hashlib.sha1(" ".join(str(sentence or "").split()).lower().encode("utf-8")).hexdigest()[:10]


def worded_at(core: dict[str, Any]) -> Optional[float]:
    """When a core's words were written: its last rewording, else its making.
    Not when it was last supported: an episode hung under a core says the core
    still has company, and not that anybody read its sentences again."""
    meta = core.get("metadata") or {}
    for key in ("restated_at", "created_at", "ts"):
        try:
            at = float(meta.get(key) or 0)
        except (TypeError, ValueError):
            at = 0.0
        if at:
            return at
    return None


def recheck_note(said: Any, basis: Any = None) -> str:
    """What a recheck on a fact says to whoever settles it: the sentence that
    differed, and what the answer rested on, when the reviewer said."""
    said = " ".join(str(said or "").split())
    basis = " ".join(str(basis or "").split())
    return f"{said} [answered different because: {basis}]" if basis else said


def asked_already(short: dict[str, Any]) -> set[str]:
    """The facts a memory has been set against (metadata.checked)."""
    got = (short.get("metadata") or {}).get("checked")
    if isinstance(got, str):
        try:
            got = json.loads(got)
        except ValueError:
            got = [got]
    return {str(x) for x in (got if isinstance(got, list) else [])}


def stands_since(hit: dict[str, Any]) -> Optional[float]:
    """When a fact last became the word on its subject: the later of when its
    claim was made and when it was last confirmed. None from a fact store that
    does not say (one from before the dates), and then nobody is called newer."""
    dates = [float(x) for x in (hit.get("claimed_at"), hit.get("confirmed_at")) if x]
    return max(dates) if dates else None


def label_lessons(drafts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Every answered check as an example: the prompt the small model is given,
    and the label the reviewer gave; and where the reviewer said what the label
    rests on, that as a second example (why_prompt). (rows, how many of each
    label, and under "basis" how many came with a why.)"""
    rows: list[dict[str, Any]] = []
    counts: Counter = Counter()
    seen: set[tuple[str, str, str]] = set()
    for d in drafts or []:
        for op in d.get("operations") or []:
            chk = op.get("check") or {}
            label = chk.get("label")
            if op.get("kind") != "check" or op.get("status") != "approved" or label not in LABELS:
                continue
            once = (str(chk.get("memory_id")), token({"project": chk.get("project"), "key": chk.get("key"),
                                                      "id": chk.get("fact_id")}), str(op.get("content")))
            if once in seen:
                continue
            seen.add(once)
            fact = fact_line(chk.get("project"), chk.get("key"), chk.get("value"))
            prompt = label_prompt(fact, op.get("content") or "")
            rows.append({"messages": [{"role": "user", "content": prompt}, {"role": "assistant", "content": label}]})
            counts[label] += 1
            basis = " ".join(str(chk.get("basis") or "").split())
            if basis:
                rows.append({"messages": [{"role": "user", "content": why_prompt(fact, op.get("content") or "")},
                                          {"role": "assistant", "content": basis}]})
                counts["basis"] += 1
    return rows, dict(counts)
