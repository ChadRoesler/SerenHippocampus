"""
The hippocampus's only view of the world: SerenMemory's HTTP API.

Synchronous on purpose (the sleep runs in a worker thread, like the
in-process consolidator did), with an injectable transport so the tests can
run the real SerenMemory app in-process behind it and exercise the contract
rather than a mock of it.
"""
from __future__ import annotations

from typing import Any, Optional

import httpx
from seren_sinew.request_log import request_id_hooks


class MemoryError(RuntimeError):
    """SerenMemory answered with an error, or did not answer."""


class MemoryClient:
    def __init__(self, base_url: str, bearer: str = "", timeout: float = 30.0,
                 transport: Optional[httpx.BaseTransport] = None):
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        self._c = httpx.Client(base_url=base_url.rstrip("/"), headers=headers,
                               timeout=timeout, transport=transport, event_hooks=request_id_hooks())
        self.base_url = base_url.rstrip("/")

    def close(self) -> None:
        self._c.close()

    # -- plumbing ----------------------------------------------------------------
    def _req(self, method: str, path: str, **kw) -> Any:
        try:
            r = self._c.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise MemoryError(f"{method} {path}: {e}") from e
        if r.status_code >= 400:
            raise MemoryError(f"{method} {path} -> {r.status_code}: {r.text[:200]}")
        try:
            return r.json()
        except ValueError:
            return r.text

    # -- reads ---------------------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return self._req("GET", "/health")

    def shorts(self, limit: int = 500) -> list[dict[str, Any]]:
        return list(self._req("GET", "/short", params={"limit": limit}).get("entries") or [])

    def aging(self, within_seconds: float) -> dict[str, Any]:
        """The short-terms that reach the end of their lifetime within
        within_seconds (already past it included), oldest first, and the
        lifetime Memory owns: {lifetime_seconds, entries}."""
        got = self._req("GET", "/short/aging", params={"within_seconds": float(within_seconds)})
        return got if isinstance(got, dict) else {"entries": []}

    def held(self) -> list[dict[str, Any]]:
        """The short-terms held back from aging out for a fact to be looked at
        (a reviewed check said: different, and the memory is the newer)."""
        return list(self._req("GET", "/short/held").get("entries") or [])

    def release_hold(self, entry_id: str) -> dict[str, Any]:
        return self._req("DELETE", f"/short/{entry_id}/hold")

    def at_odds(self) -> list[dict[str, Any]]:
        """The live cores a reviewed check found saying something different
        from a fact, each with its marks as `at_odds`."""
        return list(self._req("GET", "/long/at-odds").get("entries") or [])

    def settle_odds(self, core_id: str, fact: Optional[str] = None, part: Optional[str] = None) -> dict[str, Any]:
        """Drop a core's at-odds mark: the mark, never the memory."""
        return self._req("DELETE", f"/long/{core_id}/at-odds",
                         params={k: v for k, v in (("fact", fact), ("part", part)) if v})

    def draft(self, draft_id: str) -> dict[str, Any]:
        return self._req("GET", f"/drafts/{draft_id}")

    def open_briefs(self, limit: int = 50) -> list[dict[str, Any]]:
        got = self._req("GET", "/brief", params={"limit": limit})
        rows = got.get("entries") if isinstance(got, dict) else got
        return list(rows or [])

    def latest_brief(self) -> Optional[dict[str, Any]]:
        got = self._req("GET", "/brief", params={"limit": 1})
        rows = got.get("entries") if isinstance(got, dict) else got
        return rows[0] if rows else None

    def search_cores(self, query: str, n: int = 5) -> list[dict[str, Any]]:
        """Live cores near a query: long tier only, no satellites, no history."""
        got = self._req("POST", "/search", json={
            "query": query[:2000], "n_results": max(1, min(int(n), 50)),
            "include_short": False, "include_near": False, "include_long": True,
            # the hippocampus looking for the nearest cores is not the inhabitant
            # recalling anything: it stays out of the recall ledger (17 Dec 2026;
            # a Memory from before the field ignores it)
            "count": False,
        })
        return [h for h in (got.get("hits") or []) if h.get("tier") == "long"]

    def search_long(self, query: str, n: int = 5) -> list[dict[str, Any]]:
        """Long-term rows near a query, SATELLITES INCLUDED. A satellite is an
        episode, which is what a fragment looks like, so it is often the
        closest thing in the store - and it names its core (metadata.core_id)."""
        got = self._req("POST", "/search", json={
            "query": query[:2000], "n_results": max(1, min(int(n), 50)),
            "include_short": False, "include_near": False, "include_long": True,
            "include_satellites": True,
            "count": False,
        })
        return [h for h in (got.get("hits") or []) if h.get("tier") == "long"]

    def core(self, core_id: str) -> Optional[dict[str, Any]]:
        """One core with its satellite count, or None."""
        try:
            got = self._req("GET", f"/long/{core_id}/satellites")
        except MemoryError:
            return None
        core = got.get("core")
        if not isinstance(core, dict):
            return None
        return {**core, "satellites": int(got.get("count") or 0)}

    def hot_satellites(self, min_hits: int = 3, limit: int = 20) -> list[dict[str, Any]]:
        """Satellites recalled on their own at least min_hits times (Memory's recall
        ledger), most recalled first: {id, content, topic, cores, hits, last_hit}."""
        got = self._req("GET", "/long/hot-satellites", params={"min_hits": int(min_hits), "limit": int(limit)})
        return list((got or {}).get("entries") or []) if isinstance(got, dict) else []

    def entry(self, entry_id: str) -> Optional[dict[str, Any]]:
        """One memory of any tier by id, or None."""
        try:
            got = self._req("GET", f"/memory/{entry_id}")
        except MemoryError:
            return None
        return got if isinstance(got, dict) else None

    def long_entries(self, include_satellites: bool = True,
                     include_superseded: bool = False) -> list[dict[str, Any]]:
        """The whole shelf in one read: cores, and their satellites when asked
        (a retell pass needs to see which cores already carry their episode)."""
        got = self._req("GET", "/long", params={"include_satellites": str(bool(include_satellites)).lower(),
                                                "include_superseded": str(bool(include_superseded)).lower()})
        return list((got or {}).get("entries") or []) if isinstance(got, dict) else []

    def drafts(self, status: Optional[str] = None, limit: int = 200) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        return list(self._req("GET", "/drafts", params=params).get("entries") or [])

    def audit(self, limit: int = 20) -> dict[str, Any]:
        """Every chain end to end and the numbers per model (Memory's /audit)."""
        return dict(self._req("GET", "/audit", params={"limit": limit}) or {})

    def draft_chain(self, draft_id: str) -> list[dict[str, Any]]:
        return list(self._req("GET", f"/drafts/{draft_id}/chain").get("attempts") or [])

    # -- writes --------------------------------------------------------------------
    def submit_brief(self, summary: str, promote_hints: list[str], noise_hints: list[str],
                     completed_intents: list[str]) -> dict[str, Any]:
        return self._req("POST", "/brief", json={
            "summary": summary, "promote_hints": promote_hints,
            "noise_hints": noise_hints, "completed_intents": completed_intents,
        })

    def submit_draft(self, draft: dict[str, Any]) -> dict[str, Any]:
        return self._req("POST", "/drafts", json=draft)

    # ── near-term intents: how the hippocampus leaves the model a note ──
    def add_near(self, intent: str, topic: Optional[str] = None, trigger_type: str = "always",
                 trigger_value: Optional[str] = None, expires_at: Optional[float] = None) -> dict[str, Any]:
        body: dict[str, Any] = {"intent": intent, "topic": topic, "trigger_type": trigger_type,
                                "trigger_value": trigger_value}
        if expires_at is not None:
            body["expires_at"] = expires_at
        return self._req("POST", "/near", json=body)

    def list_near(self, include_completed: bool = False) -> list[dict[str, Any]]:
        got = self._req("GET", "/near", params={"include_completed": str(include_completed).lower()})
        return list(got.get("entries") or []) if isinstance(got, dict) else []

    def complete_near(self, entry_id: str) -> dict[str, Any]:
        return self._req("POST", f"/near/{entry_id}/complete")

    def delete_near(self, entry_id: str) -> dict[str, Any]:
        return self._req("DELETE", f"/near/{entry_id}")

    def consume_brief(self, brief_id: str, draft_id: Optional[str] = None) -> dict[str, Any]:
        return self._req("POST", f"/brief/{brief_id}/consume", json={"draft_id": draft_id})

    def close_draft(self, draft_id: str) -> dict[str, Any]:
        return self._req("POST", f"/drafts/{draft_id}/close")

    def tidy(self, *, age_out: bool, near: bool, sweep: bool, purge: bool) -> dict[str, Any]:
        return self._req("POST", "/tidy", json={"age_out": age_out, "near": near,
                                                "sweep": sweep, "purge": purge})
