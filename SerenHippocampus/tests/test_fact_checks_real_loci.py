"""
A memory set against the facts, with the REAL SerenLoci (17 Dec 2026).

test_fact_checks.py pins the hippocampus's side against a stand-in fact store.
This is the same road with the real Loci app and the real Memory app, both
in-process, so the two ends cannot drift apart unnoticed: what a search hit
carries (its straight-line distance, the dates a fact stands by), how a recheck
is raised from outside and listed, and how it clears. Loci's embedder is a
stand-in (a bag of words), so "near" here is wider than with a real one.

Skipped where seren-loci or its vector extension is not installed.
"""
from __future__ import annotations

import hashlib
import math
import time

import httpx
import pytest

pytest.importorskip("seren_loci")
pytest.importorskip("sqlite_vec")

from fastapi.testclient import TestClient  # noqa: E402
from seren_loci import store as loci_store  # noqa: E402
from seren_loci.app import create_app as create_loci_app  # noqa: E402
from seren_loci.config import LociConfig, StorageConfig  # noqa: E402

from seren_hippocampus.loci_client import LociClient  # noqa: E402
from seren_hippocampus.memory_client import MemoryClient  # noqa: E402
from seren_hippocampus.sleep import Hippocampus  # noqa: E402

from conftest import noted, review, short  # noqa: E402

WHY = "red on Tuesday, where the fact says green"

DAY = 86400.0
RED = "We painted the door red on Tuesday."


class Words:
    """A sentence-transformers-shaped embedder: a hashed bag of words, unit length."""
    _DIM = 64

    def __init__(self, name: str):
        self._name = name

    def get_sentence_embedding_dimension(self) -> int:
        return self._DIM

    def encode(self, texts, normalize_embeddings: bool = True):
        out = []
        for text in texts:
            vec = [0.0] * self._DIM
            for tok in str(text).lower().replace(".", " ").replace(":", " ").replace("/", " ").split():
                vec[int(hashlib.md5(tok.encode()).hexdigest(), 16) % self._DIM] += 1.0
            mag = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / mag for v in vec])
        return out


@pytest.fixture
def loci(tmp_path, monkeypatch):
    monkeypatch.setattr(loci_store, "_load_embedder", lambda name, device, cache_folder=None: Words(name))
    cfg = LociConfig(storage=StorageConfig(db_path=str(tmp_path / "loci.db"), embedding_model="words-64"))
    with TestClient(create_loci_app(cfg)) as tc:
        yield tc


def _bridge(client: TestClient) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url.path + (f"?{request.url.query.decode()}" if request.url.query else "")
        r = client.request(request.method, url, content=request.content, headers={"content-type": "application/json"})
        return httpx.Response(r.status_code, content=r.content, headers={"content-type": "application/json"})
    return httpx.MockTransport(handler)


def test_the_whole_road_with_the_real_fact_store(memory, bridge, hcfg, loci):
    if "check_ops" not in (memory.get("/health").json().get("features") or []):
        pytest.skip("the installed seren-memory predates check operations")
    made = loci.post("/fact", json={"project": "house", "key": "door", "value": "The door is green.",
                                    "why": "painted when we moved in"}).json()["fact"]
    assert loci.post("/fact/dates", json={"project": "house", "key": "door",
                                          "claimed_at": time.time() - 30 * DAY}).status_code == 200
    m = short(memory, RED, topic="house", ts=time.time() - 9 * DAY)

    cfg = hcfg.model_copy(deep=True)
    cfg.sleep.flow = "aging"
    cfg.check.max_distance = 1.3                 # a bag of words sits further off than a real embedder does
    mem = MemoryClient("http://memory.test", transport=bridge)
    facts = LociClient("http://loci.test", transport=_bridge(loci))
    try:
        h = Hippocampus(cfg, mem, log=lambda msg: None, loci=facts)
        rep = h.sleep()
        assert rep["error"] is None and rep["checks"]["asked"] == 1, rep.get("checks")
        (op,) = memory.get(f"/drafts/{rep['draft_id']}").json()["operations"]
        chk = op["check"]
        assert op["kind"] == "check" and op["content"] == RED
        assert (chk["project"], chk["key"], chk["fact_id"], chk["value"]) == ("house", "door", made["id"], "The door is green.")
        assert chk["newer"] == "memory", "nine days old against a claim made thirty days ago"
        assert 0.0 < chk["distance"] <= 1.3 and chk["stands_since"] == pytest.approx(time.time() - 30 * DAY, abs=120)

        assert review(memory, rep["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])["results"][0]["held"] is True
        assert h.tend()["holds"] == {"raised": [m], "released": []}
        (waiting,) = loci.get("/recheck").json()["facts"]
        assert (waiting["project"], waiting["key"]) == ("house", "door")
        (why,) = waiting["because"]
        assert (why["by"], why["ref"], why["what"], why["note"]) == ("memory", m, "newer", noted(memory, RED, WHY))
        assert loci.post("/search", json={"query": "door"}).json()["hits"][0]["recheck"] == [f"memory:{m} newer"]
        assert "holds" not in h.tend(), "said once; the hold stands while the recheck does"
        assert memory.get("/short/held").json()["count"] == 1

        assert loci.post("/fact/still-holds", params={"project": "house", "key": "door"}).json()["cleared"] == 1
        assert h.tend()["holds"] == {"raised": [], "released": [m]}
        assert memory.get("/short/held").json()["count"] == 0

        again = h.sleep()
        kinds = [o["kind"] for o in memory.get(f"/drafts/{again['draft_id']}").json()["operations"]]
        assert kinds == ["age_out"], "asked once about this value of the fact, so tonight it is simply decided"
    finally:
        mem.close()
        facts.close()


def test_a_core_at_odds_with_the_real_fact_store(memory, bridge, hcfg, loci):
    """The cores' road (18 Dec 2026): asked about, marked, the recheck raised
    on the real fact, the mark kept while the fact is only confirmed, and
    dropped once the fact has a new value."""
    if "core_checks" not in (memory.get("/health").json().get("features") or []):
        pytest.skip("the installed seren-memory predates a check about a core")
    made = loci.post("/fact", json={"project": "house", "key": "door", "value": "The door is green."}).json()["fact"]
    assert loci.post("/fact/dates", json={"project": "house", "key": "door",
                                          "claimed_at": time.time() - 30 * DAY}).status_code == 200
    said = "The door is red since the spring."
    draft = memory.post("/drafts", json={"summary": "a core", "operations": [
        {"kind": "new_core", "topic": "house", "content": said,
         "source_short_ids": [short(memory, "Spent the weekend on the house and wrote none of it down.", topic="house")]}]})
    core = review(memory, draft.json()["id"], [{"op": 0, "verdict": "approve"}])["results"][0]["long_term_id"]

    cfg = hcfg.model_copy(deep=True)
    cfg.sleep.flow = "aging"
    cfg.check.core_max_distance = 1.3            # a bag of words sits further off than a real embedder does
    mem = MemoryClient("http://memory.test", transport=bridge)
    facts = LociClient("http://loci.test", transport=_bridge(loci))
    try:
        h = Hippocampus(cfg, mem, log=lambda msg: None, loci=facts)
        h.tend()                                 # the chain that made the core lands
        assert facts.fact("house", "door")["id"] == made["id"] and facts.fact("house", "no-such-key") is None
        rep = h.sleep()
        assert rep["error"] is None and rep["checks"]["cores"]["asked"] == 1, rep.get("checks")
        (op,) = memory.get(f"/drafts/{rep['draft_id']}").json()["operations"]
        chk = op["check"]
        assert (op["content"], chk["tier"], chk["memory_id"], chk["fact_id"]) == (said, "long", core, made["id"])
        assert chk["newer"] == "memory", "worded today against a claim made thirty days ago"

        assert review(memory, rep["draft_id"], [{"op": 0, "label": "different", "basis": WHY}])["results"][0]["marked"] is True
        (name,) = h.tend()["odds"]["raised"]
        (waiting,) = loci.get("/recheck").json()["facts"]
        (why,) = waiting["because"]
        assert (why["by"], why["ref"], why["what"], why["note"]) == ("memory", core, "newer", noted(memory, said, WHY))

        assert loci.post("/fact/still-holds", params={"project": "house", "key": "door"}).json()["cleared"] == 1
        assert "odds" not in h.tend() and memory.get("/long/at-odds").json()["count"] == 1, \
            "the fact was looked at and holds: the core is the one behind, and stays marked"

        assert loci.post("/fact", json={"project": "house", "key": "door", "value": "The door is red."}).status_code == 200
        assert h.tend()["odds"] == {"raised": [], "dropped": [name]}
        assert memory.get("/long/at-odds").json()["count"] == 0
    finally:
        mem.close()
        facts.close()
