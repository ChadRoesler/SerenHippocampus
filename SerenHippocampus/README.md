# SerenHippocampus

The sleep cycle for [SerenMemory](https://github.com/ChadRoesler/SerenMemory),
split out into its own service. It holds no store. It reads short-term
memories from Memory, writes **drafts** to Memory, resubmits what the
reviewer denied, and purges what was flagged.

Port **7424**, the last slot in the brain band (Memory 7420, Margin 7421,
Loci 7422, Corpus Callosum 7423).

## The shape

What a sleep proposes is not one synthesis that becomes one long-term entry.
It is a **draft**: a list of operations on long-term, each reviewed on its
own by the main model.

(Called a *docket* until 25 Sept 2026. In Probe and the Corpus Callosum a
docket is the briefing packet a search hands back, so here it is a draft.
This version talks to Memory's `/drafts` routes, which Memory has only from
the same date: **upgrade Memory first**. Memory keeps `/dockets` as an alias
for a release, so an older hippocampus keeps working against a newer
Memory, not the other way round. A `notify.events` list that still names
`docket_submitted` subscribes to `draft_submitted`.)

| operation | what it means |
| --- | --- |
| `new_core` | a durable statement with the lesson in it |
| `attach` | tonight's short-terms are more evidence for a core that exists; its evidence grows, its wording may be restated |
| `supersede` | yellow arrives; blue becomes a demoted satellite of yellow's story, still recallable through history |
| `verbatim` | "this deserves its own thing and must not be muddled" - one episode, kept word for word |

A memory the reviewer marked word for word is proposed as a `verbatim` core,
and its words are never the worker's to change. When it is a part of a story
that already has a core, the reviewer denies it and says where it goes
("attach it to core <the whole id>", and "also" for another), and it comes
back as an `attach` to that core with no text of its own: Memory keeps the
memory itself there, word for word. That needs no model. Denied with nowhere
to go, it leaves the chain and stays in short-term, still marked.

Long-term is **a core and its surroundings**. Recall returns cores.
Satellites are the supporting episodes with their dates; a superseded core
keeps `superseded_by` pointing forward.

The small model (the Inside Out workers) writes the draft. The main model
reviews it per operation through Memory (`POST /drafts/{id}/review`, or the
`review_draft` MCP tool), approving or denying with a critique. Memory
applies what is approved. Denied operations come back here: the **tend**
loop redrafts them from the critique and resubmits as the next attempt. The
last permitted attempt is submitted `terminal`, which is the reviewer's cue
that edit-on-approve is now allowed - the release valve, never the loop's
shortcut.

Forget is separate. A flag on a long-term memory means *purge*: executed at
the next sleep with a tombstone (id, reason, time, what the cascade removed -
never the content), or immediately through Memory's `purge_memory_now` for
the emergency.

## The loop

The whole cycle, end to end:

``` text
    a sleep starts            bedtime passes, or someone starts one by hand
    the hippocampus asks      "write me a brief?"              (the ripple)
    the main model answers    submit_brief, then nudge         "your turn"
    the hippocampus drafts    one draft, many operations
    the main model reviews    approve or deny each, then nudge
    denied ones are redrafted from the critique, up to max_attempts
    the last attempt          the reviewer takes the best version of each,
                              edits as needed, and approves
    it lands                  written to long-term; near- and short-term age out;
                              the brief is consumed; the small model stops
```

Every few minutes (`tick_seconds`) one tick runs, two steps:

- **tend**: reviewed drafts with denied operations and no later attempt
  in their chain get redrafted from the critique and resubmitted; a chain
  whose every operation has a verdict (or whose last attempt was denied) is
  **culled** - the drafts closed, the brief that opened it consumed, the
  review note completed, a `chain_closed` event.
- **check**: purge what was flagged; then ask Memory for an open brief.
  One there and no chain open means **sleep now**. None means wait.

**The tend cycle.** A tick is cheap: closing a landed chain and looking for a
brief start nothing. The one part that starts the small model is the redraft.
`sleep.tend_cycle: true` (the default) redrafts denied operations every
`tend_interval_seconds` (600). `tend_cycle: false` leaves them until sleep
time - bedtime passing, or a new brief arriving - so the model only comes up
when a sleep is due: for a box where the small model and the main model share
memory, where a redraft on a timer can take the main model down. `sleep_status`
says when redrafts are waiting, and `tend_now` redrafts on request either way.
Starwright: `--tend-cycle on|off`, `--tend-every SECONDS`.

**The nudge.** The tick is the safety net; the nudge is how the cycle
actually moves. The hippocampus can wake the main model (the ripple, below),
and the main model's last act after a brief or a review is `nudge` (the MCP
tool, or `POST /nudge`): "your turn". It returns at once and the hippocampus
runs a tick now - sleeps on the brief, redrafts what was denied (whatever the
tend cycle or its interval say), closes what landed. Without it a chain with
five minutes of work in it took twenty-five, waiting on timers. A nudged tick
first waits for the session that sent it to end (`sleep.nudge_wait_seconds`,
180; it is never killed for being slow), because the next wake-up must not
land on top of it. With `tend_cycle: false` and the nudge, a small box
finishes a whole chain without a single redraft on a timer.

**The brief is the gate.** The hippocampus never drafts on its own clock. A
sleep: group the free short-terms by topic, show the small model each
cluster with the nearest existing cores and the brief as the steer, submit
one draft, leave a review note in Memory naming it, then the mechanical
tidy (age out, maintain near-term, sweep pruned). Short-terms a pending
draft already holds are left alone. One chain at a time: a brief that
arrives while a draft is under review waits its turn.

**The orbit is the first candidate** (Memory's low core orbit, 30 Oct
2026). A memory that was written close to a core carries that core on its
metadata (`orbit`, with the distance): the store's own reading of where it
belongs, taken while the memory was fresh. The drafting worker is shown
those cores first, whatever the searches find, each aging memory is marked
with the core it orbits, and the prompt says what to do with that: support
or refine the orbited core unless the memory says something the core does
not; two orbits is a shared episode; no orbit is a one-off or, over the
bar, a story of its own. Memory's review view shows the same orbit beside
every operation and questions an attach aimed elsewhere, so the drafter and
the reviewer read off one hint. A Memory from before orbits carries none
and nothing changes.

`sleep.mode: thread` runs the tick here; `external` means something else
POSTs `/tend` and `/check` (or `/sleep` by hand), and a `/nudge` runs one
tick itself.

**A sleep started by hand asks first.** `POST /sleep` (the viewer's button,
the `sleep_now` tool) with no brief waiting does not draft blind: it asks for
a brief - the same request bedtime makes - answers `asked_for_brief: true`,
records no sleep, and sleeps on the brief when it arrives.
`POST /sleep?without_brief=true` (`sleep_now(without_brief=true)`) drafts
unsteered, now. Where `brief_request` is off there is nobody to ask, and it
sleeps as before.

**The last attempt.** Attempt `max_attempts` goes out `terminal: true`, and
its wake-up message says so: nothing comes back after it, so the reviewer
lands each operation - approves it, or approves it with their own fixes -
and denies only what should not be in memory at all. A redraft names the
operation it replaces (`redraft_of`), which is how Memory shows the reviewer
every earlier version beside its critique. A redraft never rewords a core
(`restated_content`): it sees only the start of each one, so what it attaches
lands as a satellite and the core keeps its words.

### When the sleep fires

Whenever a brief arrives. Writing one at noon and saying "I'm off to the
forest" puts the hippocampus to bed at noon.

**Bedtime** is `interval_seconds` after the last sleep, or the next
`sleep.at` wall-clock time (local `HH:MM`). Past bedtime with no brief, the
checks are counted as misses, and every `brief_check_misses` of them the
hippocampus asks: "I see you're looking tired, let's get ready for bed." It
has no line to a model session, so it leaves an intent in Memory's
near-term tier - the one place the main model is guaranteed to look at the
start of a session - and emits a `brief_requested` event for whatever
listens on the webhook. Asked and still waiting, it nudges the webhook
again but leaves no second note. `/status` carries `bedtime_at`,
`brief_wanted` and the last check.

### The brief

The main model writes it (`submit_brief` on Memory: a summary of what
mattered, `promote_hints`, `noise_hints`, `completed_intents`). It is how
the hippocampus is not making every decision alone, and it is what turns a
one-off joke into an inside joke. A matched promote hint drops a topic's
promotion threshold to `hint_min_evidence` (one by default; a pin or a
verbatim flag still promotes one) and a matched noise hint raises it out of
reach, so a running bit becomes a core from few fragments and a one-off
never does. One instance runs `hint_min_evidence: 2`: measured on that
store on 21 Oct 2026, 80 of 132 drafted cores carried one episode's
evidence, because the brief waved singletons through, so there a hinted
topic still needs two short-terms. The worker is told what a core is
(prompt 2026-10-21): the retelling, what the person would say to "remember
that?", a paragraph at most, never a fragment's own words, and the
fragments about one memory are one core; Memory keeps those fragments
under the core as its episodes when it lands.
The summary itself, plus the hints that matched this cluster, go into the
drafting worker's prompt as the *steer*, marked as written by the main model
or pulled from the fragments. A brief steers the one sleep it opened and is
consumed when that chain lands (or at once, if there was nothing to draft).
A one-off mention of a fish dream stays short-term. A consistent bit about
Fred Durst as the warrior poet of our time becomes a core, because the brief
named it.

`brief_pull: true` is for a headless install with no main model: after
`brief_check_misses` misses the small model pulls a brief from the fragments
and sleeps on it. Off by default, by design.

### The month away

A month with no brief is a month with no sleeps: nothing drafted, nothing
aged out. Flagged memories are still purged on every tick, because a flag
is a decision already made. The first sleep back (a gap longer than
`gap_grace_intervals` bedtimes, or the first sleep ever on a store) is a
**catch-up**: it drafts and purges but does not age out and does not sweep,
so nothing that never had its chance is gone before someone has looked.

### Quiet

A sleep whose brief finds nothing free to draft from calls no model,
consumes the brief, tidies, and records itself as `quiet`.

### The model, on only when needed

The drafting model runs a few minutes a night and after a review; it should
not hold VRAM the rest of the day, on a Nano floor or on a 4 GB card. With
`model.lifecycle.manage: true` the hippocampus starts the server when a sleep
or a redraft needs it (a `start` command line, or the node's Observatory for a
registered service), waits for its health check, keeps it warm for
`keep_warm_seconds` after the last call, and stops it on the next tick after
that - or at once, as soon as no chain is open: the cycle is over and nothing
will call it before the next sleep. It never stops a server it did not start:
one that already answered was started by someone else.

**The hand-over: one model in memory at a time.** On a box that cannot hold
the small model and the main model together, keeping the small one warm while
the main one reviews is how a review runs out of memory. With
`model.lifecycle.handover: true` (Starwright: `--model-handover`) the
hippocampus stops its model *before* it pokes the main model - when a draft
or a redraft is ready - and the next redraft starts it again. Off (the
default) keeps it warm between a review and a redraft, which is quicker where
there is room for both. On a cluster this is the hippocampus's half of the
baton: the Observatory stops the main model's server once the brief is in and
nudges the hippocampus; the hippocampus drafts, stops its own model, and
ripples back.

The easy way to set it up is to name the server and the model file, and let
the hippocampus build the command line itself:

``` yaml
model:
  url: "http://127.0.0.1:7200/v1"          # host and port for the server come from here
  lifecycle:
    server: "C:\\llama\\llama-server.exe"  # on a node: ~/llama.cpp/build/bin/llama-server
    model_path: "C:\\models\\qwen3-4b-q5.gguf"
    server_args: "-ngl 99 -c 8192"          # the default; add -fa on, cache types...
```

Naming both turns management on. A missing file fails the sleep with its path
in the error. A hand-written `start` line still works and wins over the two.
Starwright: `--model-server` / `--model-path` / `--model-args`.

**The answer cap.** `model.max_tokens` (2000 by default; Starwright:
`--model-max-tokens`) is how long one answer may be. An answer that runs into
it is cut off mid-operation: the operations it finished are kept, the sleep
report counts it as `cut_off`, and an answer cut off before one operation was
complete is a model failure that names the cap. Keep the prompt (about 1,900
tokens) plus this under the context the server was started with. The first
sleep that ran on its own, on 30 Sept 2026, lost seven of eleven answers to a
900-token cap, reported as "not the JSON asked for".

**A setting in the wrong place is named.** A yaml key the config does not
have is ignored, and the service says so at start, with where it likely
belongs: `'model.lifecycle.max_tokens' is not a setting and was ignored - did
you mean model.max_tokens?`

A configured model that cannot be reached is a failed sleep that keeps its
brief for the next check - never a mechanical copy of the fragments. After a
failed start the next attempt waits `retry_after_seconds`. `/status` carries
`model_lifecycle`; events `model_started`, `model_stopped`,
`model_start_failed`.

## The retell pass

A core is the retelling - what the person would say if asked "remember
that?", a paragraph at most - and the episodes hang under it. Cores promoted
before 21 Oct 2026 were whole episodes (median 110 tokens on one persona store,
90 of 146 with no satellite), so there is a pass to reshape them through the
same review loop, not a migration script: `POST /retell?limit=12&min_tokens=80`
(the MCP `retell_now`) asks the small model for a retelling of each of the
fattest cores that carry no episode yet, keeps only answers that are shorter,
grounded in the original and not its own words, and submits them as one
terminal draft of Memory `retell` operations. Memory replaces each core's
wording and hangs the old wording under it as its episode (`was_core`), so
nothing is lost and `undo_restate` brings it back. The reviewer approves,
approves with their own `edited_content`, or denies. One chain at a time,
like a sleep; needs the model.

## A memory set against the facts

A memory and a fact can disagree. When the fact is the newer word, the memory
is history and nothing is wrong. When the **memory** is the newer word, the
fact is behind, and the memory may be the only place the newer word is, a week
from being let go. Name a store of facts and every sleep looks:

```yaml
loci:
  url: http://127.0.0.1:7422      # SerenLoci, asked directly, never through a Callosum
check:
  max_distance: 1.0               # how near a sentence must sit to a fact to be asked about
  max_pairs: 20                   # the most questions one sleep asks, nearest first
  max_aging_pairs: 40             # on top of that: every pair of a memory that ages by the sleep after this one,
                                  # a whole memory at a time, oldest first; the ceiling for a catch-up night
  cores: true                     # the cores as well, with a tighter net and a small share of their own
  core_max_distance: 0.8
  max_core_pairs: 5
```

- **Every short-term, every night, a sentence at a time.** A long memory
  smears across everything it mentions; a sentence does not. A pair is asked
  once: Memory marks the memory with each fact it was set against, by the
  fact's own id, so a fact that changes is asked about again and nothing here
  has to notice.
- **It asks, it does not decide.** What sits close goes into the night's draft
  as a `check` operation: the sentence, the fact as it reads, which of the two
  is the newer word, and the small model's guess when there is a model. The
  reviewer answers with a label: `same`, `different` or `neither`. Nearness
  finds the neighbourhood and not the claim, and a small model's label is a
  guess: on one house's 68 hand-labelled pairs a 1.7B drafting model with four
  worked examples got 47 right, found 2 of 6 real conflicts and raised 4 false
  ones. So the guess rides beside the question and is never the answer.
- **No model, no problem.** With no model the question arrives with no guess
  and the reviewer decides, which is the whole of it wherever nobody can train
  a model of their own. The review is the one every draft already gets, so
  whatever wakes a reviewer for a draft delivers the questions too.
- **An aging memory is asked about before it is decided.** The memories at
  the end of their week are asked about first. One with a question in
  tonight's draft gets no verdict tonight, and neither does one the night's
  questions did not reach: it is decided at a later sleep, with the answer in.
- **"different", and the memory is newer.** Memory holds the memory in
  short-term. The next tend raises a recheck on the fact in Loci (once: who
  says so, which memory, the sentence), and when the fact has been looked at,
  written again or said to still hold, the memory is let go to age like any
  other. A fact confirmed since, or gone, has nothing waiting on it. Which of
  the two is right is never decided here: that belongs to whoever lives in the
  fact store.
- **The cores as well.** A core is not about to be let go, so nothing about it
  is urgent; but a core is what a recall leads with, and one that disagrees
  with a fact is wrong in front of everybody, whichever of the two is the
  newer. So every sleep sets the cores against the facts too, with a tighter
  net (`core_max_distance`) and a small share of the night's questions
  (`max_core_pairs`, on top of `max_pairs`, asked after the short-terms). On
  one house 350 cores made 785 pairs at the short-term distance and 65 at 0.8.
  A core is reworded as it grows, so its questions are marked by the words
  asked about: a new sentence is a new question, an old one is not asked
  twice. `different` holds nothing. Memory marks the core as at odds with the
  fact (`GET /long/at-odds`, and it rides in a recall of that core); the tend
  raises a recheck on the fact where the core is the newer, and drops the mark
  once the fact has a new value or the core no longer says the sentence. A
  fact said to still hold leaves the mark: then it is the core that is behind,
  and that is for whoever lives there to settle. Satellites are not asked
  about: an episode is what happened, and its core is the claim.
- **The lessons.** Every answered check is an example for the small model, the
  question as it is asked and the label the reviewer gave, in the same
  `/training-set.jsonl` the Lyceum already imports.

It needs a Memory that takes the operation (the release after 5.18.0) and a
Loci with a vector finder and claim dates (5.15 or later); with either missing the sleep
goes on without questions and its report says why (`checks.why_none`). Asking
about a core needs a Memory that takes that too (the release after 5.19.0);
on an older one the short-terms are asked about as before and the report says
so (`checks.cores.why_none`). The
hippocampus's own searches of Memory no longer count in Memory's recall
ledger: looking for the nearest cores while drafting is not recalling.

## Mechanical mode

With no model configured (`model.url: ""`) the hippocampus still sleeps:
clusters over `promote_min_evidence` become `new_core` operations by their
longest entry, verbatim flags are honoured, flagged memories are purged.
It never proposes `attach` or `supersede`, because deciding that tonight's
fragments are more evidence for core 41, or that yellow replaces blue, is a
judgement, and a threshold is not one.

## Install and run

```bash
pip install seren-hippocampus            # + [mcp] for the tools below, + [corp] behind a TLS-intercepting proxy
cp seren-hippocampus.yaml.sample ~/seren-hippocampus/seren-hippocampus.yaml
python -m seren_hippocampus --config ~/seren-hippocampus/seren-hippocampus.yaml
```

The config has seven blocks: `server` (this service's bind and bearer),
`memory` (where SerenMemory is and the bearer to present to it - the same
three pointers as every server block), `model` (the small model's
OpenAI-compatible endpoint), `sleep` (intervals or a wall-clock time,
thresholds, attempts, the catch-up grace), `notify`, `ripple` and `voice` (below).
Beyond loopback with no bearer the service refuses to start, like every
Seren service.

## API

| route | what |
| --- | --- |
| `GET /` | service, version, mode, whether a model is configured |
| `GET /health` | liveness, and whether Memory answers |
| `GET /status` | last sleep and last tend, intervals |
| `POST /sleep` | sleep now by hand, on the open brief; with none waiting it asks for one (`?without_brief=true` drafts unsteered). 409 if busy |
| `POST /nudge` | "your turn": run a tick now instead of at the next interval; returns at once |
| `POST /tend` | pick up denied operations now; cull chains that landed |
| `POST /retell` | a retell pass: the fattest cores that still are their episode, as one terminal draft (`limit`, `min_tokens`) |
| `POST /check` | check for a brief now; sleep on it if there is one |
| `GET /queue` | what is waiting for review, read from Memory |
| `GET /history` | the last runs, newest first |
| `GET /events` | what happened, newest first, and whether it was sent |
| `GET /viewer` | the window (below) |
| `/mcp` | the MCP tools (below), with the `[mcp]` extra |

## The tools, for the main model

The reviewer is a model in a session, and a session does not reach the
viewer. It could always see the drafts and write the brief - those are
Memory's tools, because the record lives there - but not the sleep itself:
did last night's run fail, is a chain still open, when is bedtime, is the
model even up. With `pip install seren-hippocampus[mcp]` (Starwright:
`--mcp` / `-Mcp`) the same process serves an MCP endpoint at `/mcp`, behind
the same bearer as every other route:

| tool | what |
| --- | --- |
| `sleep_status` | where it stands in one call: last sleep and tend, bedtime, a brief waiting, a chain open, drafts to review, the model up or down - and a sentence saying so |
| `sleep_now` | sleep now on the open brief; with none waiting it asks for one (`without_brief=true` drafts unsteered) |
| `nudge` | "your turn": the last thing to call after `submit_brief` or `review_draft`. Returns at once; the hippocampus carries on now |
| `tend_now` | redraft what was just denied, cull chains that landed, now instead of next tick |
| `retell_now` | a retell pass: up to `limit` cores of `min_tokens` or more that carry no episode yet, retold by the small model as one terminal draft for your review |
| `check_now` | one tick by hand: purge, then sleep only if the gate is really open |
| `sleep_history` | the last runs, newest first |
| `audit_sleeps` | per-model numbers and the last few chains - verdicts and critiques, not the wording (that is Memory's `audit_drafts`) |
| `list_replays` | which drafts kept their prompts |
| `replay_draft` | one draft's prompts on a candidate model, side by side; nothing reaches Memory |
| `voice_card` | the voice card the prompts carry: its text, version, and why (opt in - see below) |
| `set_voice_card` | write a new version of it; the old ones are kept |
| `voice_card_history` | every version, newest first |

A sleep or tend already running comes back as `busy`, and a Memory that
does not answer as a message - not an exception, and not a failed sleep on
the record. The tools call the same Hippocampus the routes do, off the event
loop, so a sleep started from a session holds the same lock as one the loop
started. `SEREN_HIPPOCAMPUS_MCP_MOUNT` moves the endpoint;
`SEREN_HIPPOCAMPUS_MCP_ALLOWED_HOSTS` turns the SDK's host check back on.

## Saying what happened

Every sleep and tend leaves **events**: `draft_submitted` (with the draft
id and its operation count), `sleep_failed`, `sleep_done`, `purged` (ids,
never content), `restored` (cores Memory put back to their earlier wording),
`tend_resubmitted`, `chain_ended`, `nudged`, `catch_up`. They are kept
on the service (`GET /events`, the History tab) whatever else is configured.

With `notify.webhook_url` set, each event in `notify.events` is POSTed as
JSON with the configured bearer, best effort: a webhook that does not answer
is recorded on the event and never fails the sleep. This is the seed of
"shoot me a text": Lodestar, Symposium, or a messaging bridge sits at the
other end and decides who to tell. Until something does, the reviewer pulls -
`list_drafts` on Memory at the start of a session shows what is waiting.

## The ripple: waking the model

The webhook is the record; the ripple is the question. At bedtime the
hippocampus asks the main model for its brief, and when a draft or a redraft
lands it asks for a review - rather than waiting for the model to remember.
Named for the sharp-wave ripples a sleeping hippocampus fires to reach the
cortex. The woken model answers with its Memory tools (`submit_brief`,
`get_draft`, `review_draft`), so the cycle runs on its own:

``` text
    hippocampus: "it's bedtime - want to write a brief?"   -> the model writes one, and nudges
    hippocampus: "I drafted tonight's memories - review?"  -> approve, or deny with a critique; nudge
    hippocampus: "redrafted what you denied - again?"      -> ...until it lands
    hippocampus: "this is the last attempt"                -> take the best, edit, approve
```

It fires on `brief_requested`, `draft_submitted`, `tend_resubmitted` and
`brief_unmatched` (`ripple.events`), one at a time per event, and each event
records what the ripple did. A ripple that could not start because the last
one for that event was still running is fired again on the next tick.

Every default message opens by saying nobody is at the keyboard, and ends by
asking for the nudge. The review messages name the safe verdict for an attach
that would reword its core (`"restate": false`). The last attempt has its own
wording; `ripple.messages` takes `tend_resubmitted_terminal` if you write
your own.

**Where the model lives decides the route.** Pick the first one that fits:

| setup | on the hippocampus |
| --- | --- |
| the model is on this box | `type: script` - the hippocampus runs the command itself |
| the model's box runs an Observatory | `type: endpoint`, `url: http://<box>:7777/api/v1/system/ripple`, that Observatory's bearer |
| there is a Lodestar | `type: endpoint` at Lodestar's `/api/v1/system/ripple`; Lodestar's `ripple.target` names the node (or `local`) |
| two boxes, neither installed | `type: script`, `command: ssh <box> claude -p`, `stdin: true` |

The receiving end (an Observatory with `ripple.enabled`, or Lodestar with a
`target`) runs its own configured command; a caller only ever sends the
message. With `stdin: true` the message goes on the command's stdin instead
of `{message}`, so a remote shell never parses it.

**Waking Claude Code on this box** - the script route, set up for Claude Code:

```yaml
ripple:
  type: script
  command: ["claude", "-p", "{message}",
            "--allowedTools", "mcp__seren-memory,mcp__seren-loci,mcp__seren-corpuscallosum,mcp__seren-margin,mcp__seren-hippocampus"]
  cwd: "D:\\work\\project"     # the project the memory MCP servers are registered for
  run_as: "alice"                       # whose login `claude` uses
```

Starwright writes this for you: give the hippocampus card
`--ripple-claude <project folder>` (`-RippleClaude`). It reads
`~/.claude.json`, finds the MCP servers registered for that folder, and
writes the command with those servers' tools pre-approved and the folder as
the working directory. For it to work:

- **Claude Code is installed and logged in** as `run_as`.
- **The memory MCP servers are registered for `cwd`.** Claude Code keeps
  local-scope servers per folder; started anywhere else, the model wakes
  without its memory. (User-scope servers work from any folder.)
- **Their tools are pre-approved** (`--allowedTools`). A headless
  `claude -p` cannot answer a permission prompt, so an unapproved
  `submit_brief` just stalls.
- **The person is logged on**, when the hippocampus runs as LocalSystem. It
  starts the command in their logged-on session - their PATH, their profile,
  no stored password. Logged out, the ripple says so, and the brief gate asks
  again later.

**Whose account.** `run_as` is the account the command runs as
(`seren_sinew.runas`): a root service drops to it with `runuser`, a
LocalSystem one borrows the person's logged-on session, and the same account
runs it directly. A root or LocalSystem hippocampus with **no** `run_as`
refuses to run the command - a config edit must not be a root shell. The
Starwright cards fill `run_as` with whoever runs the install.

Starwright flags: `--ripple script|endpoint|off` (a dropdown in the TUI),
`--ripple-command`, `--ripple-url`, `--ripple-token`, `--ripple-run-as`,
`--ripple-stdin`, `--ripple-claude`.

## The voice card: whose memories these are

A small drafting model writes long-term memory *about* someone, in its own
voice. Seen live: a dream the user told the assistant came back as "\<the
assistant> has wild black hair ... her identity" - third person, the wrong
pronouns, and someone else's dream turned into a fact. As the assistant put
it, the difference between remembering something and having it written down
about you.

The voice card is a short text the main model writes about itself - its
voice, its pronouns, what is its own and what is someone else's - and every
draft and redraft prompt starts with it. It is:

- **opt in** - `voice: {enabled: true}` in the yaml, or Starwright's
  `--voice-card` / `-VoiceCard`. How someone's memory speaks is theirs to
  decide, not a default of this service.
- **written by the model, not the config** - `set_voice_card` over MCP, or
  `PUT /voice` with `{"text": ..., "why": ...}`. The yaml only turns it on.
- **versioned** - nothing is overwritten. Every version keeps its text, when,
  and why, in `voice.json` beside the state file (`voice_card_history`,
  `GET /voice/history`). The history is how its owner sees themselves change,
  and where a change they would not have made shows up.
- **stamped** - a draft written under the card records which version
  (`model_voice` in the draft's extra), so the audit can tell drafts before
  and after a change apart.
- **capped** - `voice.max_chars` (1500 by default), because it rides in every
  prompt a small model reads.

## The window

`/viewer` is for whoever runs this and did not build it. It answers three
questions on the shared Seren shell: did the sleep run (and when is the next
one), what is waiting for review in Memory, and when it broke, what broke.
Two buttons, Sleep now and Tend now, and a plain-words explanation of the
state the service is in - Memory unreachable, mechanical mode, external mode,
the last error. The accent is wisteria (`#c9a0dc`): a climber that hangs its
blooms off a structure that was already there.

## Tests

```bash
pip install -e ".[dev]"
python -m pytest tests -q
```

The tests run the **real SerenMemory app in-process** behind the
hippocampus's HTTP client, so what they exercise is the contract between the
two services. Only the small model is faked. `tests/test_verbatim_rehome.py`
pins a marked verbatim that is denied and sent under a core. `tests/test_fact_checks.py` sets
memories against a stand-in fact store and `tests/test_core_fact_checks.py` sets the cores against it;
`tests/test_fact_checks_real_loci.py`
runs the same road with the real SerenLoci app as well, and is skipped where
seren-loci is not installed.

## License

AGPL-3.0-only. See `LICENSE`.

## Promotion: a satellite that keeps answering becomes a core

Memory counts, per satellite, how often it was the episode a core was found
through (`GET /long/hot-satellites`). At sleep the hippocampus proposes a
`promote` operation for each one past `sleep.promote_satellite_min_hits`
(default 3), at most `promote_satellites_per_sleep` a night: the model retells
the episode when it can, and when it cannot the operation carries the episode's
own words with the reason, which Memory's review view flags. On approval the
satellite becomes a core of its own and the episode stays under the core it grew
under as well as the new one. A denied promote is retold again with the
critique; when the model still cannot, the same words come back so the chain
reaches its last attempt and the reviewer retells it there or lets it go.
Skipped, and said so in the sleep report, on a Memory from before the operation.
