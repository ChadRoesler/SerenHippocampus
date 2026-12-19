"""
seren_hippocampus.loci_client
════════════════════════════════════════════════════════════════════════

The little the hippocampus asks of SerenLoci, the store of facts
(seren_hippocampus.checks): which facts sit near a sentence, a recheck raised
on a fact a newer memory disagrees with, and whether that recheck still
stands. It never writes a fact and never says which of two words is right.

Asked directly, never through the Corpus Callosum: a sleep's lookups are a
machine doing its work, and the Callosum learns its habit from the questions
it is asked.
"""
from __future__ import annotations

from typing import Any, Optional

import httpx


class LociError(RuntimeError):
    """SerenLoci answered with an error, or did not answer."""


class LociClient:
    def __init__(self, base_url: str, bearer: str = "", timeout: float = 30.0,
                 transport: Optional[httpx.BaseTransport] = None):
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        self._c = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout, transport=transport)
        self.base_url = base_url.rstrip("/")

    def close(self) -> None:
        self._c.close()

    def _req(self, method: str, path: str, ok: tuple[int, ...] = (), **kw) -> tuple[int, Any]:
        try:
            r = self._c.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise LociError(f"{method} {path}: {e}") from e
        if r.status_code >= 400 and r.status_code not in ok:
            raise LociError(f"{method} {path} -> {r.status_code}: {r.text[:200]}")
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, r.text

    def search(self, query: str, n: int = 3) -> list[dict[str, Any]]:
        """The live facts nearest a sentence, each with its raw_distance (when
        the store has a vector finder) and the dates it stands by."""
        _, got = self._req("POST", "/search", json={"query": query[:2000], "n_results": max(1, min(int(n), 20))})
        return list((got.get("hits") or []) if isinstance(got, dict) else [])

    def fact(self, project: str, key: str) -> Optional[dict[str, Any]]:
        """The live fact at an address, or None when there is none."""
        status, got = self._req("GET", "/fact", ok=(404,), params={"project": project, "key": key})
        return None if status == 404 or not isinstance(got, dict) else got

    def raise_recheck(self, project: str, key: str, ref: str, note: Optional[str] = None,
                      at: Optional[float] = None, by: str = "memory", what: str = "newer") -> Optional[dict[str, Any]]:
        """Say a memory newer than the fact disagrees with it. {raised,
        stands_since, why}; None when there is no live fact at that address."""
        status, got = self._req("POST", "/fact/recheck", ok=(404,), json={
            "project": project, "key": key, "by": by, "ref": ref, "what": what, "note": note, "at": at})
        return None if status == 404 else (got if isinstance(got, dict) else {})

    def flag_stands(self, project: str, key: str, ref: str, by: str = "memory") -> Optional[bool]:
        """Whether the recheck this memory raised is still waiting on the fact.
        False once the fact was written again or said to still hold; None when
        there is no live fact at that address any more."""
        status, got = self._req("GET", "/fact/citations", ok=(404,), params={"project": project, "key": key})
        if status == 404:
            return None
        waiting = (got.get("recheck") or []) if isinstance(got, dict) else []
        return any(r.get("by") == by and str(r.get("ref")) == str(ref) for r in waiting)
