"""
Config for SerenHippocampus. Follows the family convention (Memory leads):

    server:    host / port / the three bearer pointers / allow_open_lan
    memory:    where SerenMemory is, and the bearer to present to it
    model:     the small model's OpenAI-compatible endpoint
    sleep:     the cycle - interval, tend interval, thresholds, attempts

Resolution: --config -> $SEREN_HIPPOCAMPUS_CONFIG ->
~/seren-hippocampus/seren-hippocampus.yaml -> defaults. Lenient: a missing
or malformed file falls back, a bad value logs and keeps the default.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional, Union

from pydantic import BaseModel, Field, field_validator

from seren_meninges import resolve_token
from seren_meninges.config import ServerConfig as _SharedServer, apply_env_overrides, read_yaml

DEFAULT_PORT = 7424          # the last slot in the brain band: 7420 Memory, 7421 Margin, 7422 Loci, 7423 Callosum
ENV_PREFIX = "SEREN_HIPPOCAMPUS"


class ServerConfig(BaseModel):
    """Pydantic twin of the shared block, like Memory's and Loci's."""
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    bearer_token: str = Field(default="", repr=False)
    bearer_token_env: str = ""
    bearer_token_keyring: str = ""
    allow_open_lan: bool = False

    def resolve_bearer(self) -> str:
        return resolve_token(inline=self.bearer_token or None,
                             keyring_ref=self.bearer_token_keyring or None,
                             env_var=self.bearer_token_env or None)


class MemoryTarget(BaseModel):
    """SerenMemory, and the bearer the hippocampus presents to it. Same three
    pointers as every server block; `token*` accepted too, the way the
    Callosum spells a store's outbound bearer."""
    url: str = "http://127.0.0.1:7420"
    bearer_token: str = Field(default="", repr=False)
    bearer_token_env: str = ""
    bearer_token_keyring: str = ""
    timeout_seconds: float = 30.0

    def resolve_bearer(self) -> str:
        return resolve_token(inline=self.bearer_token or None,
                             keyring_ref=self.bearer_token_keyring or None,
                             env_var=self.bearer_token_env or None)


class LyceumTarget(BaseModel):
    """The Lyceum (seren-lyceum): where the small model's next version is
    trained. Optional. With it, the viewer's Models tab lists the Lyceum's
    finished trainings and brings one over (seren_hippocampus.shelf); the
    Lyceum, the other way, imports this hippocampus's lessons as a dataset.
    The url is one the MODEL BOX can reach too: the node that runs llama
    fetches the file from it directly."""
    url: str = ""
    bearer_token: str = Field(default="", repr=False)
    bearer_token_env: str = ""
    bearer_token_keyring: str = ""
    timeout_seconds: float = 30.0

    def resolve_bearer(self) -> str:
        return resolve_token(inline=self.bearer_token or None,
                             keyring_ref=self.bearer_token_keyring or None,
                             env_var=self.bearer_token_env or None)


class LociTarget(BaseModel):
    """SerenLoci, the store of facts, and the bearer presented to it. Optional:
    with no url nothing is set against the facts and nothing below is read.
    With it, every sleep asks where a short-term memory and a fact sit close
    (seren_hippocampus.checks). Asked directly, never through a Callosum."""
    url: str = ""
    bearer_token: str = Field(default="", repr=False)
    bearer_token_env: str = ""
    bearer_token_keyring: str = ""
    timeout_seconds: float = 30.0

    def resolve_bearer(self) -> str:
        return resolve_token(inline=self.bearer_token or None,
                             keyring_ref=self.bearer_token_keyring or None,
                             env_var=self.bearer_token_env or None)


class CheckConfig(BaseModel):
    """A memory set against the facts (seren_hippocampus.checks). Read only
    when loci.url is set."""
    enabled: bool = True
    # How near a sentence must sit to a fact to be asked about, as the fact
    # store's own raw_distance (lower is nearer; 1.0 is about a cosine of 0.5).
    # Nearness finds the neighbourhood, not the claim: on one house the one real
    # conflict in a sample sat below two same-topic neighbours, so this is set
    # wide and the answer does the deciding.
    max_distance: float = 1.0
    # The most questions one sleep asks, nearest first. Each is a line for the
    # reviewer to read; what is left over is asked at a later sleep.
    max_pairs: int = 20
    # THE ONES ABOUT TO BE DECIDED (22 Dec 2026). A memory at the end of its
    # week gets no verdict while a pair of its own is unasked, so its questions
    # cannot share a small nightly budget with everything else: on one house 25
    # such memories sat past their week behind 263 pairs at 20 a night. Every
    # pair of a memory that ages by the sleep after this one is asked tonight,
    # on top of max_pairs, a whole memory at a time and the oldest first, so the
    # answer is in when its turn comes. This is the most of those one sleep
    # asks: the ceiling on a catch-up night, not a budget for an ordinary one.
    # 0 puts them back inside max_pairs, first in line, as before.
    max_aging_pairs: int = 40
    # A memory is asked about a sentence at a time, the first this many of them,
    # and a sentence shorter than this is not asked about on its own.
    max_sentences: int = 12
    min_sentence_chars: int = 25
    # Ask the small model for a guess at each answer, where there is a model.
    # The guess rides beside the question and is never the answer.
    guess: bool = True
    # THE CORES AS WELL (18 Dec 2026). A core is set against the facts the same
    # way, a sentence at a time, and asked about in the same draft. Nothing about
    # a core is urgent, since it does not age out, so its net is tighter and its
    # share of a night small: on one house 350 cores made 785 pairs at the
    # short-term distance and 65 at 0.8, and the short-term net had been answered
    # "neither" eighteen times in twenty. Asked after the short-terms, nearest
    # first, on top of max_pairs. Needs a Memory that takes a check about a core.
    cores: bool = True
    core_max_distance: float = 0.8
    max_core_pairs: int = 5


class ModelLifecycleConfig(BaseModel):
    """Start the small model when it is needed, stop it when it is not.
    See seren_hippocampus.model_lifecycle for the why (a Nano floor, a 4 GB
    card). Off by default: a server that is simply left running still works."""
    manage: bool = False
    # THE EASY WAY: name the server and the model file, and the hippocampus
    # builds the command itself - <server> -m <model_path> --host/--port (both
    # from model.url, so they cannot disagree) <server_args>. Setting both
    # turns management on; `manage` need not be set. The hand-written `start`
    # line was the part nobody could set up without help, and Starwright asks
    # for a url and nothing else.
    server: str = ""                     # path to llama-server (or a compatible server)
    model_path: str = ""                 # path to the .gguf it serves
    server_args: str = "-ngl 99 -c 8192"   # everything else on the line
    # THE ESCAPE HATCH: a whole command line that starts the server (llama-server,
    # ollama serve ...). Wins over server/model_path when set.
    start: str = ""
    # Optional command that stops it. Blank = stop the process we started.
    stop: str = ""
    cwd: str = ""
    # Or ask this node's Observatory to start / stop a registered service.
    observatory_url: str = ""
    observatory_service: str = ""
    observatory_token: str = Field(default="", repr=False)
    observatory_token_env: str = ""
    observatory_token_keyring: str = ""
    # CLUSTER MODE: ask LODESTAR (seren_sinew.orchestration). It picks the node,
    # that node's Observatory starts the service and waits until it answers,
    # and the reply says where the model is - model.url is set from it, so it
    # need only name a placeholder. Naming lodestar_url turns management on;
    # the other ways above are untouched and still what a single box uses.
    lodestar_url: str = ""
    lodestar_service: str = "llama"
    lodestar_node: str = ""              # only this node; blank = Lodestar chooses
    lodestar_holder: str = "seren-hippocampus"   # the name its lease is held in
    lodestar_token: str = Field(default="", repr=False)
    lodestar_token_env: str = ""
    lodestar_token_keyring: str = ""
    # Blank = the model url without /v1, plus /health (llama.cpp answers there).
    health_url: str = ""
    ready_timeout_seconds: int = 240
    poll_seconds: float = 2.0
    # How long the model stays up after its last call, so a review and a
    # redraft reuse it. Stopped on the first tick after that.
    keep_warm_seconds: int = 300
    # THE HAND-OVER, for a box that cannot hold two models at once (the Nano
    # floor): stop the small model BEFORE the main model is poked - when a
    # draft or a redraft is ready for review - instead of keeping it warm.
    # The main model has the memory while it reviews; the next redraft starts
    # the small one again. Off = keep it warm, which is quicker where there
    # is room for both. Only ever stops a server this hippocampus started.
    handover: bool = False
    # After a failed start, wait this long before trying again.
    retry_after_seconds: int = 900

    def resolve_observatory_token(self) -> str:
        return resolve_token(inline=self.observatory_token or None,
                             keyring_ref=self.observatory_token_keyring or None,
                             env_var=self.observatory_token_env or None)

    def resolve_lodestar_token(self) -> str:
        return resolve_token(inline=self.lodestar_token or None,
                             keyring_ref=self.lodestar_token_keyring or None,
                             env_var=self.lodestar_token_env or None)


class ModelConfig(BaseModel):
    """The small model. Empty url = mechanical mode: drafts are built from
    thresholds and verbatim flags alone, with no attach / supersede, because
    those are judgement calls."""
    url: str = "http://localhost:8090/v1"
    name: str = "default"
    timeout_seconds: int = 120
    # The cap on one answer. It was 900 until the first sleep that ran on its
    # own (30 Sept 2026): seven of eleven answers ran into it mid-string and
    # were lost whole. A drafting prompt is about 1,900 tokens, so 2000 here
    # still fits a 4096-token context; raise it with the context you serve.
    max_tokens: int = 2000
    # Merged into every chat request. The default turns OFF the "thinking"
    # of Qwen3-style models (llama.cpp and vLLM honour chat_template_kwargs;
    # servers that do not know it ignore it). Seen live 25 Sept 2026: a 2B
    # model spent every token of a redraft on hidden reasoning at 4.7 tok/s,
    # hit the timeout, and never wrote the JSON. {} sends nothing extra.
    extra_body: dict = Field(default_factory=lambda: {"chat_template_kwargs": {"enable_thinking": False}})
    lifecycle: ModelLifecycleConfig = Field(default_factory=ModelLifecycleConfig)


class SleepConfig(BaseModel):
    # "thread": the loops run inside this process. "external": something
    # POSTs /sleep and /tend on its own schedule (systemd timers, Lodestar).
    mode: str = "thread"
    # ~20h, deliberately not 24: the window drifts through the day.
    interval_seconds: int = 20 * 3600
    # THE HEARTBEAT: how often the loop turns. One turn is cheap - it closes
    # chains that landed, looks for a brief, counts the misses after bedtime
    # and stops an idle model - and none of that starts the small model.
    tick_seconds: int = 300
    # THE TEND CYCLE: redrafting what the reviewer denied, which DOES start the
    # small model. On (the default), denied operations are redrafted every
    # tend_interval_seconds. Off, they wait for sleep time - bedtime passing,
    # or a new brief arriving - so the model only comes up when a sleep is due.
    # For a box where the small model and the main model share memory: a tend
    # that runs whenever it likes can OOM the main model. tend_now by hand
    # redrafts either way.
    tend_cycle: bool = True
    tend_interval_seconds: int = 600
    # A nudge ('your turn', from the main model or an Observatory) carries on
    # at once - after the session that sent it has ended, waited for up to
    # this long. A woken session nudges as its last act and is still alive
    # for a moment; the next wake-up must not land on top of it.
    nudge_wait_seconds: int = 180
    max_entries_per_run: int = 500
    # WHAT A SLEEP TOUCHES (design note, 22 Oct 2026). "aging": only the
    # short-terms that reach the end of their lifetime (Memory's
    # lifetimes.short_term_seconds) before the next sleep. Each gets a
    # verdict - support a core, refine one, replace one, a new core, or age
    # out - and the rest of short-term stays whole for its week: it is the
    # quick access, and it ranks above long-term in recall. The younger
    # memories on the same topic are shown as evidence and context, never
    # moved. Nothing leaves short-term without a verdict the reviewer saw.
    # "all": the earlier flow - every free short-term is drafted every sleep
    # and whatever was not promoted ages out silently in Memory's tidy.
    flow: str = "aging"
    # aging: how many younger short-terms on a pile's topic the model sees
    # beside it, newest first, and how much of each (cut visibly, with a
    # marker: the aging ones themselves are always shown whole).
    context_shorts: int = 6
    context_chars: int = 300
    # A topic needs this many short-terms before a new core is made from it -
    # in the aging flow counted across ALL of short-term, the aging ones and
    # the younger ones together. Below it an aging memory can still support,
    # refine or replace a core that exists, or it ages out. Pins and verbatim
    # marks are the only way past the bar.
    promote_min_evidence: int = 3
    # flow "all" only: a matched promote hint lowers a cluster's bar to this.
    # In the aging flow the brief is context and lowers nothing (brief-gives-
    # context-not-promotion, 22 Oct 2026): on one store 80 of 132 drafted
    # cores carried one episode's evidence, because the brief waved
    # singletons through.
    hint_min_evidence: int = 1
    # Glitter that gets strong enough becomes a core (Memory's promote operation,
    # 8 Nov 2026): at sleep, satellites that were the episode a core was found
    # through at least promote_satellite_min_hits times (Memory's recall ledger,
    # GET /long/hot-satellites) are proposed as cores of their own, at most
    # promote_satellites_per_sleep a night, retold by the model when it can and
    # in their own words when it cannot. The reviewer decides, like any operation.
    promote_satellites: bool = True
    promote_satellite_min_hits: int = 3
    promote_satellites_per_sleep: int = 3
    # The draft cap: attempts per chain, the last submitted terminal (the
    # reviewer may then edit on approve, and a denial ends the chain - no
    # endless draft/critique loop). Held to 1-10: 1 = one draft, no redraft.
    max_attempts: int = 3
    # How many existing cores to show the model per cluster as attach /
    # supersede candidates, and how much of each one's text. 5 cores at 300
    # characters was too little to see that a core already said something, or
    # that it was about something else (2 Oct 2026: of 30 first-round
    # denials, about 15 were a wrong core or a repeat of one). Each core costs
    # about core_chars / 4 tokens of the model's context; fragments, rules and
    # the answer (model.max_tokens) share the rest.
    candidate_cores: int = 8
    core_chars: int = 600
    # What each memory finds BY ITSELF, written beside the call and shown to
    # nobody (29 Dec 2026): the cores a search for that one memory reaches, in
    # order, with their distances, this many rows deep. The candidates above
    # are one list for the whole pile, with the orbit first; when the reviewer
    # sends a memory to another core, this says whether that core was there to
    # be found, and how far down. Measured after the fact on 28 Dec it could
    # only be guessed: a memory that has landed finds itself. 0 turns it off.
    nearest_rows: int = 24
    # Sleep at a wall-clock time instead of every interval_seconds: "03:30"
    # (local time, HH:MM). Empty keeps the drifting interval. Either way a
    # process that boots overdue sleeps after warmup_seconds, not a full
    # interval later - a month with the computer off is not a month of waiting.
    at: str = ""
    warmup_seconds: int = 300
    # A sleep that comes after a gap longer than this many intervals is a
    # CATCH-UP: it drafts and purges but does not age out or sweep, so nothing
    # that never had its chance is trashed before someone has looked.
    gap_grace_intervals: float = 3.0
    # THE BRIEF IS THE GATE. Every tick (tick_seconds) the
    # hippocampus checks Memory for an open brief. One there means sleep now:
    # the draft cycle runs on it. None means wait. Once bedtime has passed
    # (interval_seconds / at, above) the misses are counted, and every
    # brief_check_misses of them the hippocampus asks: it leaves an intent in
    # Memory's near-term tier where the main model will see it, and emits a
    # brief_requested event for whatever listens on the webhook.
    # In the aging flow the brief is OPTIONAL (design note, 22 Oct 2026): the
    # clock picks what is drafted, so bedtime sleeps with or without one, and
    # nobody is asked or pulled. A brief that is waiting still starts the
    # sleep at once and is read as context. One asked for with no session
    # behind it only retells the short-terms the small model is about to read.
    brief_request: bool = True
    brief_check_misses: int = 3
    # brief_pull: with no main model to write briefs, let the small model pull
    # one from the fragments after brief_check_misses misses and sleep on it.
    # Off by design: the brief is the main model's, and it is what turns a
    # one-off into an inside joke. A headless install may turn it on.
    brief_pull: bool = False
    # Where the hippocampus keeps its own last-run record (it has no store).
    state_path: str = "~/.seren-hippocampus/state.json"

    @field_validator("flow")
    @classmethod
    def _known_flow(cls, v: str) -> str:
        v = (v or "aging").strip().lower()
        if v not in ("aging", "all"):
            raise ValueError(f"sleep.flow must be aging or all, not {v!r}")
        return v

    @field_validator("max_attempts")
    @classmethod
    def _cap(cls, v: int) -> int:
        # 0 would mean no draft at all, 999 a chain that runs until the
        # reviewer gives up: both are typos, not choices.
        return max(1, min(10, int(v)))

    @field_validator("tick_seconds")
    @classmethod
    def _tick_floor(cls, v: int) -> int:
        return max(30, int(v))

    @field_validator("tend_interval_seconds")
    @classmethod
    def _tend_floor(cls, v: int) -> int:
        return max(60, int(v))

    def heartbeat_seconds(self) -> int:
        """How often the loop turns. Never slower than the tend interval: a
        config from before the two were split set only tend_interval_seconds
        (it WAS the heartbeat), and a redraft due every two minutes on a
        five-minute heartbeat would never be on time."""
        return min(self.tick_seconds, self.tend_interval_seconds) if self.tend_cycle else self.tick_seconds

    @field_validator("interval_seconds")
    @classmethod
    def _bedtime_floor(cls, v: int) -> int:
        # Bedtime less than ten minutes after the last sleep would ask for a
        # brief on nearly every tick.
        return max(600, int(v))


class RippleConfig(BaseModel):
    """Ask the model, don't just tell the log (seren_hippocampus.ripple has the
    why). type "" is off; "script" runs `command` (an argument list, or one
    string split like a shell would, never run BY a shell); "endpoint" POSTs
    the event and its message to `url`. `messages` overrides the default
    wording per event; {message}, {event} and {draft_id} fill the command."""
    type: str = ""
    command: Union[list[str], str] = Field(default_factory=lambda: ["claude", "-p", "{message}"])
    cwd: str = ""
    # Whose account the script runs as (seren_sinew.runas). Blank = this
    # service's own - refused when that is root or LocalSystem.
    run_as: str = ""
    # true: the message goes on the command's stdin instead of {message} - for
    # `ssh desktop claude -p` with neither Lodestar nor an Observatory, where
    # a remote shell would re-parse an argument.
    stdin: bool = False
    timeout_seconds: int = 900
    url: str = ""
    bearer_token: str = Field(default="", repr=False)
    bearer_token_env: str = ""
    bearer_token_keyring: str = ""
    events: list[str] = Field(default_factory=lambda: ["brief_requested", "draft_submitted", "tend_resubmitted",
                                                       "brief_unmatched"])
    messages: dict[str, str] = Field(default_factory=dict)

    @field_validator("type")
    @classmethod
    def _known_type(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v in ("", "off", "none"):
            return ""
        if v not in ("script", "endpoint"):
            raise ValueError(f"ripple.type must be script, endpoint or empty, not {v!r}")
        return v

    def resolve_bearer(self) -> str:
        return resolve_token(inline=self.bearer_token or None,
                             keyring_ref=self.bearer_token_keyring or None,
                             env_var=self.bearer_token_env or None)


class NotifyConfig(BaseModel):
    """Where to say that something happened. Events are always kept on the
    service (GET /events); a webhook_url gets each one POSTed as JSON, best
    effort, with the bearer below. This is the seed of "shoot me a text":
    Lodestar, Symposium or a messaging bridge sits at the other end."""
    webhook_url: str = ""
    bearer_token: str = Field(default="", repr=False)
    bearer_token_env: str = ""
    bearer_token_keyring: str = ""
    # Which events go out. Everything the service emits: draft_submitted,
    # sleep_failed, sleep_done, tend_resubmitted, chain_ended, purged, catch_up.
    events: list[str] = Field(default_factory=lambda: ["draft_submitted", "sleep_failed", "chain_ended", "purged"])

    @field_validator("events")
    @classmethod
    def _renamed_events(cls, v: list[str]) -> list[str]:
        # docket_submitted until 25 Sept 2026; a config naming it still subscribes
        return ["draft_submitted" if e == "docket_submitted" else e for e in v]
    timeout_seconds: float = 10.0

    def resolve_bearer(self) -> str:
        return resolve_token(inline=self.bearer_token or None,
                             keyring_ref=self.bearer_token_keyring or None,
                             env_var=self.bearer_token_env or None)


class VoiceConfig(BaseModel):
    """The voice card (seren_hippocampus.voice has the why): a short text the
    main model writes about itself, carried by every draft and redraft
    prompt. Off unless opted in; the card itself is written over MCP
    (set_voice_card) or PUT /voice, never here, and every version is kept."""
    enabled: bool = False
    max_chars: int = Field(default=1500, ge=100, le=8000)


class UpdatesConfig(BaseModel):
    """"Is there a newer seren-hippocampus" checking. Core in seren-meninges,
    on by default, cosmetic, opt-outable."""
    enabled: bool = True
    check_interval_hours: float = 6.0
    index_url: str = "https://pypi.org/pypi/{distribution}/json"
    allow_prerelease: bool = False


class BackupConfig(BaseModel):
    """Snapshots of what this service keeps (seren_sinew.stores): its state
    file, the voice card with every version, and the replay packets. Logs are
    left out. GET /stores says what is kept; POST /stores/snapshot takes one."""
    enabled: bool = True
    dir: str = ""                 # blank = `backups` beside the state file
    every_hours: float = 24.0     # 0 = never on its own
    keep_daily: int = 14
    keep_weekly: int = 8
    # THE RESTORE. A snapshot folder (or its .tar.gz) to put back at startup,
    # and why. Only into an EMPTY store: a store that holds anything is never
    # overwritten, and the key is then passed by with a line in the log. There
    # is no route and no tool for this, on purpose - it is these two keys and
    # a restart. See seren_sinew.stores.restore_at_startup.
    restore_from: str = ""
    restore_reason: str = ""


class HippocampusConfig(BaseModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    memory: MemoryTarget = Field(default_factory=MemoryTarget)
    model: ModelConfig = Field(default_factory=ModelConfig)
    sleep: SleepConfig = Field(default_factory=SleepConfig)
    notify: NotifyConfig = Field(default_factory=NotifyConfig)
    ripple: RippleConfig = Field(default_factory=RippleConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    updates: UpdatesConfig = Field(default_factory=UpdatesConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    lyceum: LyceumTarget = Field(default_factory=LyceumTarget)
    loci: LociTarget = Field(default_factory=LociTarget)
    check: CheckConfig = Field(default_factory=CheckConfig)

    def resolved_backup_dir(self) -> Path:
        if self.backup.dir.strip():
            return Path(os.path.expanduser(self.backup.dir)).resolve()
        return self.resolved_state_path().resolve().parent / "backups"

    def resolved_state_path(self) -> Path:
        p = Path(os.path.expanduser(self.sleep.state_path))
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


_DEFAULT_CONFIG_PATH = Path.home() / "seren-hippocampus" / "seren-hippocampus.yaml"


def _resolve_config_path(explicit: Optional[str]) -> Optional[Path]:
    if explicit:
        return Path(explicit).expanduser()
    env = os.getenv(f"{ENV_PREFIX}_CONFIG")
    if env:
        return Path(env).expanduser()
    return _DEFAULT_CONFIG_PATH if _DEFAULT_CONFIG_PATH.exists() else None


def _server_block(raw: Any) -> ServerConfig:
    shared = _SharedServer.from_dict(raw if isinstance(raw, dict) else {}, default_port=DEFAULT_PORT)
    shared = apply_env_overrides(shared, prefix=ENV_PREFIX)
    return ServerConfig(host=shared.host, port=shared.port, bearer_token=shared.bearer_token,
                        bearer_token_env=shared.bearer_token_env,
                        bearer_token_keyring=shared.bearer_token_keyring,
                        allow_open_lan=shared.allow_open_lan)


def _memory_block(raw: Any) -> MemoryTarget:
    d = dict(raw) if isinstance(raw, dict) else {}
    # the Callosum's spelling for an outbound bearer is accepted as the same pointer
    for short, long_ in (("token", "bearer_token"), ("token_env", "bearer_token_env"),
                         ("token_keyring", "bearer_token_keyring")):
        if short in d and not d.get(long_):
            d[long_] = d.pop(short)
        else:
            d.pop(short, None)
    try:
        return MemoryTarget(**{k: v for k, v in d.items() if k in MemoryTarget.model_fields})
    except Exception as e:  # noqa: BLE001
        print(f"[seren-hippocampus] config: bad memory block ({e}); using defaults")
        return MemoryTarget()


def _block(model: type[BaseModel], raw: Any, name: str) -> BaseModel:
    d = raw if isinstance(raw, dict) else {}
    try:
        return model(**{k: v for k, v in d.items() if k in model.model_fields})
    except Exception as e:  # noqa: BLE001
        print(f"[seren-hippocampus] config: bad {name} block ({e}); using defaults")
        return model()


def _setting_paths(model: type[BaseModel], where: str = "") -> dict[str, list[str]]:
    """Every setting name -> the blocks that have it, for 'did you mean'."""
    out: dict[str, list[str]] = {}
    for name, f in model.model_fields.items():
        here = f"{where}.{name}" if where else name
        ann = f.annotation
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            for k, v in _setting_paths(ann, here).items():
                out.setdefault(k, []).extend(v)
        else:
            out.setdefault(name, []).append(here)
    return out


def _unknown_settings(model: type[BaseModel], raw: Any, where: str = "") -> list[tuple[str, str]]:
    """(path, key) for every key in the yaml that the config does not have."""
    out: list[tuple[str, str]] = []
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        f = model.model_fields.get(str(k))
        here = f"{where}.{k}" if where else str(k)
        if f is None:
            out.append((where, str(k)))
            continue
        ann = f.annotation
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            out += _unknown_settings(ann, v, here)
    return out


def warn_unknown_settings(data: Any) -> list[str]:
    """One line per yaml key this config does not have, with where it likely
    belongs. Such a key used to be dropped without a word: on 30 Sept 2026 a
    max_tokens typed one indent too deep sat under model.lifecycle, the service
    kept its old cap, and nothing said so. Returns the lines (also printed)."""
    known = _setting_paths(HippocampusConfig)
    lines = []
    for where, key in _unknown_settings(HippocampusConfig, data):
        at = f"{where}.{key}" if where else key
        homes = [p for p in known.get(key, []) if p != at]
        hint = f" - did you mean {' or '.join(homes)}?" if homes else ""
        lines.append(f"[seren-hippocampus] config: '{at}' is not a setting and was ignored{hint}")
    for line in lines:
        print(line)
    return lines


def load_config(explicit_path: Optional[str] = None) -> HippocampusConfig:
    path = _resolve_config_path(explicit_path)
    data: dict[str, Any] = {}
    if path is not None:
        try:
            data = read_yaml(str(path))
        except Exception as e:  # noqa: BLE001
            print(f"[seren-hippocampus] config: failed to read {path}: {e} (using defaults)")
            data = {}
    warn_unknown_settings(data)
    cfg = HippocampusConfig(
        server=_server_block(data.get("server")),
        memory=_memory_block(data.get("memory")),
        model=_block(ModelConfig, data.get("model"), "model"),      # type: ignore[arg-type]
        sleep=_block(SleepConfig, data.get("sleep"), "sleep"),      # type: ignore[arg-type]
        updates=_block(UpdatesConfig, data.get("updates"), "updates"),  # type: ignore[arg-type]
        notify=_block(NotifyConfig, data.get("notify"), "notify"),      # type: ignore[arg-type]
        ripple=_block(RippleConfig, data.get("ripple"), "ripple"),      # type: ignore[arg-type]
        voice=_block(VoiceConfig, data.get("voice"), "voice"),          # type: ignore[arg-type]
        backup=_block(BackupConfig, data.get("backup"), "backup"),      # type: ignore[arg-type]
        lyceum=_block(LyceumTarget, data.get("lyceum"), "lyceum"),      # type: ignore[arg-type]
        loci=_block(LociTarget, data.get("loci"), "loci"),              # type: ignore[arg-type]
        check=_block(CheckConfig, data.get("check"), "check"),          # type: ignore[arg-type]
    )
    off = os.getenv(f"{ENV_PREFIX}_UPDATES_ENABLED")
    if off is not None:
        cfg.updates.enabled = off.strip().lower() not in ("0", "false", "no", "off")
    url = os.getenv(f"{ENV_PREFIX}_MEMORY_URL")
    if url:
        cfg.memory.url = url
    murl = os.getenv(f"{ENV_PREFIX}_MODEL_URL")
    if murl is not None:
        cfg.model.url = murl
    return cfg
