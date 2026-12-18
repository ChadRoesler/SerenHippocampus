"""
The service: a small FastAPI around the sleep.

    GET  /            service info
    GET  /health      liveness (+ whether Memory answers)
    GET  /status      last sleep, last tend, mode, intervals
    POST /sleep       run a sleep now (409 if one is running)
    POST /tend        pick up denied operations now
    /mcp              MCP server, ONLY when the [mcp] extra is installed

Bearer + request logging come from the family (Meninges, Sinew). In
sleep.mode=thread the two loops run here; in external, something else
POSTs on a schedule.

The /mcp tools are the main model's view of the sleep from a session (see
seren_hippocampus.mcp.tools). They call the same Hippocampus these routes do,
and sit behind the same bearer: the middleware wraps the mount.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Optional

from fastapi import Body, FastAPI, HTTPException, Request
from seren_meninges.auth import bearer_auth_middleware
from seren_meninges.updates import updates_payload
from seren_sinew.request_log import RequestLoggingMiddleware

from . import __version__
from .config import HippocampusConfig, load_config
from .memory_client import MemoryClient, MemoryError
from .sleep import Busy, Hippocampus
from .voice import VoiceError


def create_app(config: Optional[HippocampusConfig] = None,
               memory_client: Optional[MemoryClient] = None) -> FastAPI:
    cfg = config or load_config()
    bearer = cfg.server.resolve_bearer()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.config = cfg
        mem = memory_client or MemoryClient(cfg.memory.url, bearer=cfg.memory.resolve_bearer(),
                                            timeout=cfg.memory.timeout_seconds)
        app.state.memory = mem
        # A restore, when the config asks for one (backup.restore_from +
        # restore_reason): into an empty state folder only (logs do not
        # count), before the state is read. Refused = the service does not
        # start. No route does this.
        if (cfg.backup.restore_from or "").strip():
            from seren_sinew.stores import Store as _Store, restore_at_startup
            restore_at_startup(
                "seren-hippocampus",
                [_Store("state", "dir", str(cfg.resolved_state_path().resolve().parent),
                        exclude=("*.log", "*.partial", "*.tmp"))],
                cfg.backup.restore_from, cfg.backup.restore_reason,
                cfg.resolved_backup_dir() / "seren-hippocampus",
                log=lambda m: print(f"[seren-hippocampus] {m}"))
        loci = None
        if (cfg.loci.url or "").strip():
            # the store of facts, asked directly: every sleep sets the short-term
            # memories against it (seren_hippocampus.checks)
            from .loci_client import LociClient
            loci = LociClient(cfg.loci.url, bearer=cfg.loci.resolve_bearer(), timeout=cfg.loci.timeout_seconds)
        app.state.loci = loci
        app.state.hippocampus = Hippocampus(cfg, mem, loci=loci)
        # "is there a newer seren-hippocampus" - core in Meninges, always built.
        from seren_meninges.updates import UpdateChecker
        app.state.updates = UpdateChecker(
            "seren-hippocampus",
            enabled=cfg.updates.enabled,
            index_url=cfg.updates.index_url,
            ttl_seconds=cfg.updates.check_interval_hours * 3600,
            allow_prerelease=cfg.updates.allow_prerelease,
        )
        tasks: list[asyncio.Task] = []
        app.state.next_at: dict[str, Optional[float]] = {"sleep": None, "tend": None}

        # What this service keeps, and snapshots of it on its own schedule
        # (seren_sinew.stores): the state file, the voice card and its
        # history, the replay packets. Not the logs, and not the snapshots.
        from seren_sinew.stores import Store, StoreKeeper, snapshot_loop
        state_dir = cfg.resolved_state_path().resolve().parent
        def _state_check(restored, manifest, snapshot_dir) -> dict:
            """A rehearsal's look at a restored COPY of the state folder:
            the state file and every replay packet parse, and the voice card
            is at the version the manifest recorded."""
            import json
            d = restored["state"]
            problems: list[str] = []

            def read(p):
                try:
                    return json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError) as e:
                    problems.append(f"{p.relative_to(d).as_posix()}: {type(e).__name__}: {e}")
                    return None

            sf = d / cfg.resolved_state_path().name
            state = read(sf) if sf.is_file() else None
            vf = d / "voice.json"
            voice = read(vf) if vf.is_file() else None
            versions = [v for v in ((voice or {}).get("versions") or []) if isinstance(v, dict) and v.get("text")] \
                if isinstance(voice, dict) else []
            card = int(versions[-1].get("version") or 0) if versions else 0
            want = manifest.get("voice_card_version")
            if want is not None and int(want) != card:
                problems.append(f"voice card: the manifest says version {want}, the restored copy is at {card}")
            replays = sorted((d / "replays").glob("*.json")) if (d / "replays").is_dir() else []
            parsed = sum(1 for p in replays if read(p) is not None)
            return {"state_file": sf.is_file() and state is not None,
                    "history": len((state or {}).get("history") or []) if isinstance(state, dict) else 0,
                    "events": len((state or {}).get("events") or []) if isinstance(state, dict) else 0,
                    "voice_card_version": card, "voice_card_versions": len(versions),
                    "replays": parsed, "problems": problems}

        app.state.stores = StoreKeeper(
            "seren-hippocampus",
            lambda: [Store("state", "dir", str(state_dir),
                           "sleep state and history, the voice card with every version, replay packets",
                           exclude=("*.log", "*.partial", "*.tmp"))],
            cfg.resolved_backup_dir(),
            extra=lambda: {"version": __version__, "voice_card_version": app.state.hippocampus.voice.version()},
            check=_state_check,
            keep_daily=cfg.backup.keep_daily, keep_weekly=cfg.backup.keep_weekly,
            log=lambda m: print(f"[seren-hippocampus] {m}")) if cfg.backup.enabled else None
        if app.state.stores is not None and cfg.backup.every_hours > 0:
            tasks.append(asyncio.create_task(snapshot_loop(lambda: app.state.stores, cfg.backup.every_hours)))
        # The nudge: 'your turn' from the main model (or, on a cluster, from the
        # Observatory). It ends the wait for the next tick.
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()
        h0: Hippocampus = app.state.hippocampus

        async def nudged_tick():
            # The session that nudged is usually still alive, finishing its
            # answer. Wait for it to leave first: a ripple for the same event
            # is one at a time, so the next wake-up would be skipped while it
            # runs - and on a small box the main model must be out of memory
            # before the small one starts.
            await asyncio.to_thread(h0.ripple.settle, float(cfg.sleep.nudge_wait_seconds))
            try:
                await asyncio.to_thread(h0.tick)
            except Busy:
                pass
            except Exception as e:  # noqa: BLE001
                print(f"[seren-hippocampus] tick error: {e}")

        if cfg.sleep.mode == "thread":
            h0._wake = lambda: loop.call_soon_threadsafe(wake.set)
        else:
            # external mode: nothing ticks, so a nudge runs one turn itself
            h0._wake = lambda: loop.call_soon_threadsafe(lambda: tasks.append(asyncio.create_task(nudged_tick())))
        if cfg.sleep.mode == "thread":
            h: Hippocampus = app.state.hippocampus

            async def tick_loop():
                interval = cfg.sleep.heartbeat_seconds()
                print(f"[seren-hippocampus] loop active: every {interval}s close what landed and check for a "
                      "brief; redrafts " + (f"every {cfg.sleep.tend_interval_seconds}s" if cfg.sleep.tend_cycle
                                            else "only at sleep time (tend cycle off)")
                      + "; bedtime " + (f"daily at {cfg.sleep.at}" if cfg.sleep.at.strip()
                                        else f"every {cfg.sleep.interval_seconds}s"))
                while True:
                    app.state.next_at["tick"] = time.time() + interval
                    try:
                        await asyncio.wait_for(wake.wait(), timeout=interval)
                    except asyncio.TimeoutError:
                        pass
                    if wake.is_set():
                        wake.clear()
                        await nudged_tick()
                        continue
                    try:
                        await asyncio.to_thread(h.tick)
                    except Busy:
                        pass
                    except Exception as e:  # noqa: BLE001
                        print(f"[seren-hippocampus] tick error: {e}")

            tasks.append(asyncio.create_task(tick_loop()))

        # -- Optional MCP server --
        # Mounted ONLY if the [mcp] extra is installed; a missing package falls
        # back to pure-HTTP mode without crashing. Mounted after the Hippocampus
        # and next_at exist: the tools hold references to both.
        try:
            from .mcp.server import mount_mcp_routes
            mcp_server = mount_mcp_routes(app)
        except ImportError as exc:
            mcp_server = None
            print(f"[seren-hippocampus] MCP extras not installed; HTTP-only mode ({exc})")
        except Exception as exc:  # noqa: BLE001
            mcp_server = None
            print(f"[seren-hippocampus] MCP mount failed: {exc!r} - continuing without MCP")

        # -- Run the MCP session manager's task group (Bug 2 fix) --
        # The streamable-HTTP transport keeps its anyio task group alive in
        # session_manager.run(); a mounted sub-app's own lifespan does NOT fire
        # under Starlette, so it has to be entered here or every MCP request
        # 500s with "Task group is not initialized". AsyncExitStack makes
        # HTTP-only mode a clean no-op.
        async with AsyncExitStack() as _mcp_stack:
            session_manager = getattr(mcp_server, "session_manager", None)
            if session_manager is not None:
                await _mcp_stack.enter_async_context(session_manager.run())
                print("[seren-hippocampus] MCP session manager running")
            try:
                yield
            finally:
                for t in tasks:
                    t.cancel()
                try:
                    app.state.hippocampus.model.shutdown()
                except Exception as e:  # noqa: BLE001
                    print(f"[seren-hippocampus] model shutdown: {e}")
                if memory_client is None:
                    mem.close()

    app = FastAPI(title="SerenHippocampus", version=__version__, lifespan=lifespan,
                  description="The sleep cycle for SerenMemory: drafts what should be kept, resubmits on critique, purges what was flagged.")

    @app.get("/")
    async def root(request: Request):
        return {"service": "seren-hippocampus", "version": __version__,
                "memory": cfg.memory.url, "mode": cfg.sleep.mode,
                "model": "configured" if cfg.model.url.strip() else "mechanical",
                "updates": await updates_payload(
                    getattr(request.app.state, "updates", None),
                    distribution="seren-hippocampus",
                    installed=__version__)}

    @app.get("/health")
    async def health(request: Request):
        mem_ok = True
        try:
            await asyncio.to_thread(request.app.state.memory.health)
        except MemoryError:
            mem_ok = False
        return {"ok": True, "memory_reachable": mem_ok}

    @app.get("/status")
    async def status(request: Request):
        h: Hippocampus = request.app.state.hippocampus
        nxt = getattr(request.app.state, "next_at", {}) or {}
        return {"mode": cfg.sleep.mode, "interval_seconds": cfg.sleep.interval_seconds,
                "tend_interval_seconds": cfg.sleep.tend_interval_seconds,
                "tend_cycle": cfg.sleep.tend_cycle, "tick_seconds": cfg.sleep.heartbeat_seconds(),
                "model_configured": h.model_configured,
                "model_lifecycle": h.model.snapshot(),
                "next_sleep_at": None,                       # no timer: the brief is the gate
                "next_tick_at": nxt.get("tick") if cfg.sleep.mode == "thread" else None,
                "next_tend_at": nxt.get("tick") if cfg.sleep.mode == "thread" else None,
                "bedtime_at": h.next_sleep_due(),
                "brief_misses": int(h.state.get("brief_misses") or 0),
                "last_check": h.state.get("last_check"),
                "sleep_at": cfg.sleep.at or None,
                "catch_up_next": h.is_catch_up(),
                "sleep_due_at": h.next_sleep_due(),
                "brief_wanted": h.brief_wanted() is not None,
                "brief_requested_at": (h.brief_wanted() or {}).get("asked_at"),
                "webhook": bool(cfg.notify.webhook_url),
                "last_sleep": h.state.get("last_sleep"), "last_tend": h.state.get("last_tend")}

    @app.post("/check")
    async def check(request: Request):
        """One check by hand: is there a brief? Sleeps on it if so."""
        h: Hippocampus = request.app.state.hippocampus
        try:
            return await asyncio.to_thread(h.check)
        except Busy as e:
            raise HTTPException(409, str(e))

    # GET /stores, POST /stores/snapshot, GET /stores/snapshots[/{id}/archive]
    from seren_sinew.stores import add_store_routes
    add_store_routes(app, lambda: getattr(app.state, "stores", None))

    @app.post("/nudge")
    async def nudge(request: Request):
        """'Your turn.' Returns at once; the hippocampus runs a turn of its
        loop now - sleeps on a waiting brief, redrafts what was denied,
        closes what landed - instead of at the next tick. Sent by the main
        model after a brief or a review, or by an Observatory once the main
        model's server is out of the way."""
        h: Hippocampus = request.app.state.hippocampus
        return h.nudge()

    @app.get("/events")
    async def events(request: Request):
        """What happened, newest first: drafts submitted, sleeps failed,
        chains ended, purges. The same events go to notify.webhook_url when
        one is configured; each says whether that delivery worked."""
        h: Hippocampus = request.app.state.hippocampus
        rows = list(h.state.get("events") or [])
        return {"count": len(rows), "webhook": bool(cfg.notify.webhook_url),
                "entries": list(reversed(rows))}

    @app.get("/history")
    async def history(request: Request):
        """The last sleeps and tends this service ran, newest first. A tend
        that found nothing to do is not listed; quiet_tends counts them."""
        h: Hippocampus = request.app.state.hippocampus
        rows = list(h.state.get("history") or [])
        return {"count": len(rows), "entries": list(reversed(rows)),
                "quiet_tends": h.state.get("quiet_tends") or {"count": 0}}

    @app.get("/queue")
    async def queue(request: Request):
        """What is waiting for review, read from SerenMemory. The queue lives
        there; this is a window onto it so the viewer can show it without a
        second token. A Memory that does not answer is reported, not raised."""
        mem: MemoryClient = request.app.state.memory
        try:
            rows = await asyncio.to_thread(mem.drafts, "pending", 50)
        except MemoryError as e:
            return {"count": 0, "drafts": [], "error": str(e)}
        return {"count": len(rows), "drafts": rows}

    @app.get("/audit")
    async def audit(request: Request, limit: int = 20):
        """Every sleep's chain end to end - brief, attempts, verdicts,
        critiques, edits, what landed - and how each model did, read from
        SerenMemory (the record lives there). For catching drift and for
        judging a model swap on numbers. Reported, not raised, when Memory
        does not answer."""
        mem: MemoryClient = request.app.state.memory
        try:
            return await asyncio.to_thread(mem.audit, limit)
        except MemoryError as e:
            return {"chains": [], "models": [], "error": str(e)}

    @app.get("/replays")
    async def replays(request: Request, limit: int = 50):
        """The drafts that can be replayed: each one's saved model calls."""
        h: Hippocampus = request.app.state.hippocampus
        from .replay import list_packets
        rows = list_packets(h._state_path(), limit)
        return {"count": len(rows), "entries": rows}

    @app.post("/replay")
    async def replay(request: Request, body: dict = Body(...)):
        """Send a draft's saved prompts to a candidate model and put the two
        side by side: {"draft_id": ..., "url": "http://host:port/v1", "name":
        optional, "extra_body": optional, "timeout_seconds": optional}. An
        empty url replays on the configured model. Nothing reaches Memory."""
        h: Hippocampus = request.app.state.hippocampus
        draft_id = str((body or {}).get("draft_id") or "")
        if not draft_id:
            raise HTTPException(400, "'draft_id' is required")
        try:
            return await asyncio.to_thread(
                h.replay, draft_id, str(body.get("url") or ""), str(body.get("name") or ""),
                body.get("extra_body"), body.get("timeout_seconds"))
        except KeyError as e:
            raise HTTPException(404, str(e).strip("'\""))

    # -- the voice card (seren_hippocampus.voice): the MCP tools' HTTP twins,
    # for a harness that is not MCP. 404 while it is off - opt in.
    def _voice(request: Request):
        v = request.app.state.hippocampus.voice
        if not v.enabled:
            raise HTTPException(404, "the voice card is off (opt in: voice.enabled: true)")
        return v

    @app.get("/voice")
    async def voice_get(request: Request):
        cur = await asyncio.to_thread(_voice(request).current)
        return {"version": 0, "text": None} if not cur else cur

    @app.put("/voice")
    async def voice_put(request: Request, body: dict = Body(...)):
        """{"text": the whole card, "why": what changed}. A new version; the
        old ones are kept. The same text is not a new version."""
        v = _voice(request)
        try:
            return await asyncio.to_thread(v.set, str((body or {}).get("text") or ""), str(body.get("why") or ""))
        except VoiceError as e:
            raise HTTPException(400, str(e))

    @app.get("/voice/history")
    async def voice_history(request: Request, limit: int = 10):
        rows = await asyncio.to_thread(_voice(request).history, max(1, min(int(limit), 200)))
        return {"count": len(rows), "versions": rows}

    # -- lessons: the consolidator's training set, from the reviews
    # (seren_hippocampus.lessons). The Lyceum imports the .jsonl as a dataset.
    def _lessons(request: Request):
        from .lessons import consolidator_set
        # ?recover=1&redrafts=1&keys=1 (1 Nov 2026); none of them by default,
        # so the Lyceum's plain "From the hippocampus" pull is unchanged
        q = request.query_params
        on = lambda k: (q.get(k) or "").lower() in ("1", "true", "yes", "on")
        return consolidator_set(request.app.state.hippocampus, request.app.state.memory,
                                recover=on("recover"), redrafts=on("redrafts"), keys=on("keys"))

    @app.get("/training-set")
    async def training_set(request: Request):
        """What a training set made now would hold: counts, no rows."""
        try:
            _, report = await asyncio.to_thread(_lessons, request)
        except MemoryError as e:
            raise HTTPException(502, f"Memory did not answer: {e}")
        return report

    @app.get("/training-set.jsonl")
    async def training_set_jsonl(request: Request):
        """The lessons, one example per line ({"messages": [...]}); the
        report rides in the X-Seren-Report header."""
        import json as _json
        from fastapi.responses import Response
        from .lessons import to_jsonl
        try:
            rows, report = await asyncio.to_thread(_lessons, request)
        except MemoryError as e:
            raise HTTPException(502, f"Memory did not answer: {e}")
        return Response(to_jsonl(rows), media_type="application/x-ndjson",
                        headers={"X-Seren-Report": _json.dumps({k: v for k, v in report.items() if k != "say"}),
                                 "Content-Disposition": 'attachment; filename="consolidator-lessons.jsonl"'})

    # -- the model shelf: a model the Lyceum trained, brought over
    # (seren_hippocampus.shelf). Refusals carry the reason and its status.
    def _shelf(request: Request):
        from .shelf import Shelf
        return Shelf(cfg, request.app.state.hippocampus)

    async def _shelf_call(fn, *a):
        from .shelf import ShelfError
        try:
            return await asyncio.to_thread(fn, *a)
        except ShelfError as e:
            raise HTTPException(e.status, str(e))
        except Busy as e:
            raise HTTPException(409, str(e))

    @app.get("/models")
    async def models(request: Request):
        """The model box (what it has, what it serves) and the Lyceum's
        finished trainings. Each half says why it is missing, if it is."""
        from .shelf import ShelfError
        sh = _shelf(request)
        out: dict[str, Any] = {"lyceum": {"configured": sh.lyceum_configured, "url": cfg.lyceum.url or None},
                               "lodestar": {"configured": sh.lodestar_configured}}
        try:
            out["box"] = await asyncio.to_thread(sh.serving)
        except ShelfError as e:
            out["box"] = {"error": str(e)}
        try:
            out["fetch"] = await asyncio.to_thread(sh.fetch_status)
        except ShelfError:
            out["fetch"] = None
        try:
            out["trained"] = await asyncio.to_thread(sh.lyceum_models) if sh.lyceum_configured else []
        except ShelfError as e:
            out["trained"], out["lyceum"]["error"] = [], str(e)
        return out

    @app.post("/models/fetch")
    async def models_fetch(request: Request, body: dict = Body(...)):
        """{job_id, path?}: the model box fetches that Lyceum training's GGUF."""
        job_id = str((body or {}).get("job_id") or "")
        if not job_id:
            raise HTTPException(400, "'job_id' is required")
        return await _shelf_call(_shelf(request).fetch, job_id, str(body.get("path") or ""))

    @app.get("/models/fetch")
    async def models_fetch_status(request: Request):
        return await _shelf_call(_shelf(request).fetch_status)

    @app.post("/models/use")
    async def models_use(request: Request, body: dict = Body(...)):
        """{name}: a .gguf on the model box; the small model from now on."""
        name = str((body or {}).get("name") or "")
        if not name:
            raise HTTPException(400, "'name' is required")
        return await _shelf_call(_shelf(request).use, name)

    @app.delete("/models/{name}")
    async def models_forget(request: Request, name: str):
        return await _shelf_call(_shelf(request).forget, name)

    @app.get("/viewer")
    async def viewer():
        """The window for whoever runs this and did not build it: did the sleep
        run, what is waiting for review, and when it broke, what broke. Public
        route; its API calls carry the token via the shell's 🔑 modal."""
        from pathlib import Path
        from fastapi.responses import HTMLResponse
        from seren_meninges.viewer import render_from_dir
        html = render_from_dir(
            Path(__file__).resolve().parent / "viewer" / "ui",
            title="SerenHippocampus",
            brand="Seren<b>Hippocampus</b> · the sleep",
            subtitle=f"v{__version__} · drafts what should be kept, resubmits on critique, purges what was flagged",
            accent="#c9a0dc",
        )
        return HTMLResponse(html)

    @app.post("/sleep")
    async def sleep_now(request: Request, without_brief: bool = False):
        """Start a sleep by hand. With no brief waiting it asks for one
        (asked_for_brief: true) and the check sleeps on it when it arrives;
        ?without_brief=true drafts unsteered, now."""
        h: Hippocampus = request.app.state.hippocampus
        try:
            return await asyncio.to_thread(h.sleep, not without_brief)
        except Busy as e:
            raise HTTPException(409, str(e))

    @app.post("/tend")
    async def tend_now(request: Request):
        h: Hippocampus = request.app.state.hippocampus
        try:
            return await asyncio.to_thread(h.tend)
        except Busy as e:
            raise HTTPException(409, str(e))

    @app.post("/retell")
    async def retell_now(request: Request, limit: int = 12, min_tokens: int = 80,
                         body: Optional[dict] = Body(default=None)):
        """A retell pass by hand: the fattest cores that still are their
        episode get a retelling proposed, as one terminal draft for review.
        A body {"core_ids": [...]} names the cores to take instead."""
        h: Hippocampus = request.app.state.hippocampus
        ids = list((body or {}).get("core_ids") or []) or None
        try:
            return await asyncio.to_thread(h.retell, limit, min_tokens, ids)
        except Busy as e:
            raise HTTPException(409, str(e))

    app.add_middleware(bearer_auth_middleware(bearer))                                   # inner
    app.add_middleware(RequestLoggingMiddleware, service_name="seren-hippocampus",     # outer
                       env_prefix="SEREN_HIPPOCAMPUS")
    return app
