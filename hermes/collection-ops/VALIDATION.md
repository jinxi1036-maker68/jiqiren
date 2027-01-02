# 2026-12-25 Feishu runtime identification

The internal terminal previously resolved the PM virtual environment executable
and returned vunknown. The collection plugin now gives the managed Windows CLI
priority in the detached gateway. The native terminal tool with the installed
plugin returned the same release and commit as the managed CLI.

Plain identity and version questions use the Feishu pre-model hook. The running
gateway and connected adapter must both belong to this process. The model name
comes from the current turn. Offline native replay covers the reported phrasing,
model changes, stale process identity and mixed requests. The normal business
tests passed (39 Node and 34 Python). No live Feishu test message or task was
sent. To revert while idle, restore the two backed-up plugin source files as a
pair and request native idle recycle through the existing supervisor.

# 2026-12-25 v1.1.1 upgrade

- 39 Node and 34 Python tests passed on the new environment. Native hook and
  offline adapter probes verified two ordinary senders in four synthetic groups,
  eight accepted mentions, eight ignored messages, isolated sessions, local
  acknowledgement, reasoning selection, Bitable setup and reminder preparation.
- Five SQLite restore probes passed at both recovery points. Windows, Git Bash
  and the running gateway matched the pinned release. Feishu connected, the
  heartbeat advanced, and the six enabled schedules retained their destinations.
- The first bootstrap outlasted the watcher's initial checks. The engine refused
  a duplicate launch. Six isolated startup checks passed after adding a bounded
  wait. Reloading only the watcher left the live gateway PID unchanged.
- No test submissions or sends. The next normal task, scheduled delivery, cold
  start and sustained resource usage remain separate production observations.

# 2026-12-14 collection operations release

- 39 Node and 34 Python tests passed. The isolated native v1 engine registered
  both tools and short-circuited a synthetic acknowledgement without inference.
  The first isolated fixture lacked a Feishu policy. A synthetic mention-only
  policy was added to exercise the real session and hook path.
- Five SQLite restore probes passed. The original supervisor started one new
  gateway on the pinned version. Feishu connected, the heartbeat matched the
  new process, both tools registered and the six jobs remained unchanged.
- A read-only historical query against the installed ledger returned four
  verified task receipts in 109, 108 and 101 ms. A reminder receipt did not
  count as a group delivery. These durations cover local tool invocation only.
- Role, memory and user preference material fell from 10,493 to 4,364
  characters. Original private references are retained. Provider throttling
  prevented a paired token benchmark. No live model requests or business
  submissions were made by this validation. Bulk writes, real network
  recovery, SOP edits and end-to-end timing still need ordinary business
  evidence. SOP editing stays in preview mode.
- See the [deployment and recovery record](../../knowledge/reports/2026-12-14_HERMES_OPERATIONS.md).

# 2026-12-14 collection speed and precision

Two earlier Feishu creates took 259 s and 274 s across 12 and 13 tool
results. An acknowledgement with no write needed took 335 s and 24
tool results. These are elapsed user-to-reply observations, not latency
estimates for the new endpoint. Provider throttling can dominate elapsed
time. No model or provider change was made.

- 35 Node and 23 Python tests passed. Native plugin discovery and the
  Feishu event path were tested with no model call. A simulated group
  member retrieved an existing task receipt locally in 0.37 s including
  first-turn plugin work. Three standalone local lookups took 104–143 ms.
- Real drawer preview through the new tool core took 8.9 s for 12 field
  checks and confirmed discard. A separate same-name search found zero
  new rows. A real existing record independently matched the saved SOP,
  device serial and claiming account in 6.5 s. These are partial timings,
  not full Feishu turn timings. No production create or edit was submitted.
- Existing manually completed work was marked cancelled. SOP edit writes
  stay disabled until an applicable, authorized unclaimed task can be tested.
  An explicitly cancelled operation must never be resumed for validation.
- A late input had been dated one day early. Receipt type identified a
  missing-figures reminder. Corrected local filing without sending or
  changing schedules. The turn hint now includes current China time.

Rollback after the gateway is idle uses the matched tool, skill and plugin
backup. Remove newly installed quick modules from the active load paths,
restore matching private settings, retain cancellations, receipts and corrected
business files, then reload through the existing watchdog.

# 2026-12-14 group assignment update

The latest delegation covers routine collection work from all human members
directly mentioning the assistant in an approved group. The owner identity
check remains separate. No change to private chats, group membership, bots
or administrative privileges.

28 Node and 23 Python tests passed. Two synthetic human speakers in each
of four existing groups passed the installed adapter mention check, the
gateway group grant and the per-turn assignment hint. Eight unmentioned
messages were ignored. No test message or business record was sent. A new
real non-owner group request has not yet been observed end to end.

The local role and cross-chat guidance distinguish direct work from read-only
history. Revert only the changed guidance, learning plugin, helper and skill
files from their matching backup while idle. Keep all business records.

# 2026-12-14 sender identity follow-up

Verified an original group message against the configured Owner open ID,
tenant ID, union ID and known DM. A different sender did not match. A
second explicitly requested create completed once with 14 readback
checks. The App claim remained pending. The live turn hint was tested
in the engine session context with the Owner, another actor and a mixed
turn. No synthetic messages were sent. End-to-end autonomous handling
of a new inbound message remains to be observed. 28 Node and 22 Python
tests passed.

# 2026-12-14 update

The [SN create report](../../knowledge/reports/2026-12-14_HERMES_CREATE.md)
supersedes earlier holds for the observed single-device create flow. 28 Node
and 20 Python tests passed. One authorized task was submitted once through
the installed adapter, then re-read by ID. No App claim was observed. The
existing-task edit flow remains unverified.

# Validation and deployment — 2026-12-09

## Local package

`node --test hermes/collection-ops/tests/operations.test.mjs` — 16 passed,
including the 14 planned historical cases, concurrent team edits and dead-process lock recovery.
`python -m unittest discover -s hermes/collection-ops/tests -p 'test_*.py'` —
5 passed: message preview/dedup/readback, disconnected send reconciliation,
unknown outcome without resubmission, incremental candidate recording and the
Owner P2P target (which is not listed by Feishu's group-membership endpoint).

These are synthetic behavioral tests. They do not certify real LDP submission,
Feishu delivery, current device ownership or recipient claim.

Native hook dispatch was exercised in isolated homes on v0.23.1 and v1.0.0:
correction and failed-tool events each produced a candidate, without loading a
whole transcript or modifying formal SOP. No model requests or external writes.

## v1.0.0 evaluation

Core commit `2e0157dd930767521e3f9ed1a7f61a7b59a0576d`, official release tag.
Official Feishu plugin pinned to release-catalog commit
`e4bebe24b33aabd1680aec8409b6d79699b3a8d0`; the installer initially offered a
newer live-catalog pin, then it was explicitly reinstalled at the release pin.
The evaluation has no production channel credentials or scheduler.

Canonical upstream runner, three files:

```
scripts/run_tests.sh tests/hermes_cli/test_left_core_feishu.py \
  tests/agent/test_compression_persistence.py \
  tests/agent/test_compaction_archive_once.py -j 1 -q --file-timeout 90
```

57 passed, zero failed. This is a focused subset, not a claim about all upstream
tests. A private consistent copy of the formal DB opened through v1's public
storage interface: session/message/system-prompt counts and a recent-message
sample hash were retained. The production database was not migrated.

Both native engines returned the expected synthetic SOP-only decision with
all tools vetoed, using the existing Agnes provider. The test budget recorded
24 physical/reserved requests in total (including two reserved for the first
native probe whose HTTP instrumentation missed the rebuilt client). No more
model probes are scheduled. Full native streaming usage/cache details were not
captured. The native logs for the matched SOP-only turn show input 1,022 → 1,032,
output 12 → 12. That narrow sample cannot certify full-workflow cost non-regression.

## Production boundary

After the Owner's explicit immediate-cutover instruction, the formal engine was
switched to v1.0.0 at the permanent installation path. Version/SHA in the live
gateway, the global CLI, fresh heartbeat and one connected Feishu platform were
verified. The same home, model, credentials, SOUL, six schedules and historical
record counts/sample were retained. The original supervisor/watcher chain is
pinned to the new source/PM launcher; no second resident gateway was created.

The first cold SDK import exceeded the default 30-second adapter window.
Automatic retry connected; the native `gateway.platform_connect_timeout=180`
setting supplies a bounded cold-start allowance. A clean restart subsequently
connected in about 13 seconds and reported the correct live code version/SHA.

Short skills, execution tooling, incremental learning and collection cron scripts
remain deployed. Automatic business writes remain separately held: current UI
exposes SN assignment/App claim, and no-autosave/full detail/recipient proof is
incomplete. Engine cutover does not certify that business write contract or
full-workflow fee savings. No extra task submission/group test was performed.

Runtime evidence and restore manifest are private local files. Public report:
`knowledge/reports/2026-12-09_HERMES_COLLECTION_OPTIMIZATION.md`.

## Memory cleanup and growth controls

The formal v1 employee was measured, then the two historical lab MCP processes
were disabled. The retained Bitable MCP is configured for lazy registration and
600-second idle recycling. Its advertised schema TTL is zero, so current cold
startup still refreshes schemas. A setting is not evidence of a cold no-spawn.

`powershell -NoProfile -File hermes/collection-ops/tests/memory-policy.tests.ps1`
passed 12 synthetic decisions: spikes, sustained pressure, foreground/background
work, stale or wrong-PID status, restart cooldown, replacement processes, child
pressure, recovered pressure, startup grace and unknown activity.
`python -m unittest discover -s hermes/collection-ops/tests -p test_idle_recycle.py`
passed four tests for busy/unknown work, PID incarnation, non-force ACK and lost
ACK. They make no model or external business calls.

The official upstream runner passed 50 tests, zero failures, two Linux-only skips:
`test_agent_cache_pressure.py`, `test_restart_wait_unreal_work.py`, and
`test_mcp_pure_contracts.py`. These verify the native safeguards, not long-term
production memory behavior. The three deployed PowerShell scripts parsed, and
the pinned source launcher's version check passed under Windows PowerShell 5.1.

A real idle native-exit request and recovery through the existing watcher were
observed. During recovery, inherited temporary Git environment triples caused
unknown code identity; adding a preflight exposed the failure. The launcher now
excludes that entirely Codex-specific transient overlay, and recovery reported the
correct v1.0.0/SHA and connected Feishu. No fabricated version stamp or core patch.
The full read-only cutover check passed again: model/credentials/identity, all six
schedules, historical row counts and old-message samples were retained.

Private bytes for the owned process tree were about 882 MiB before, about 570 MiB
after warm recovery. At 17:37:37 the retained Bitable stdio server logged actual
idle recycling; its child processes exited, leaving about 506 MiB in the formal
gateway tree. Reconnection on the next normal tool call remains separate from
this idle-release observation. Short idle samples cannot establish a permanent absence of
leaks. Cache bounds, tool idle release and sustained-pressure idle recovery are
deployed; no hard memory cap or interruption of busy work is claimed.

## Git Bash version-report correction

At 19:02 the formal employee's terminal resolved `~/bin/hermes` to a historical
v0.23.1 shim, despite the live Feishu gateway and managed Windows CLI being v1.
The user-bin shim was backed up and changed to forward to the managed CLI with
no pinned old path. No gateway restart, model call or external message was used.

Git Bash and the v1 native `terminal_tool` both replayed the screenshot's exact
read-only command sequence and returned v1.0.0 / 2e0157dd, Python 3.14.9. The
same published gateway PID remained alive and Feishu connected. The old pip
metadata still exists; it describes a different installation, not live identity.
Cutover acceptance now checks both shell entry points, preventing a successful
Windows-only check from hiding an obsolete Bash entry. Runtime evidence and
the original reply stay private; the public report contains only the defect
and verified result.

## One retained version — Owner cleanup decision

The Owner then explicitly requested retaining only v1.0.0. Bitable moved from
the old AppData venv to the existing v1 PM environment; its six tools were listed
through a native MCP handshake with no business API calls. Both collection cron
interpreters moved too, with schedules/targets/payloads unchanged; previews made
zero external writes. Nine package tests passed in the retained environment.

Retired 0.21/0.23.1 source trees, the 0.20.4 AppData tree/nested copy, its old
backup/test venv, old PM install registries, global 0.19 package, 0.18 tombstones,
old installer and stale binaries/launch entries were removed. Six historical
record folders were retained as data. A fresh five-database consistent backup
passed independent restore probes. Old engine rollback artifacts are retired;
data recovery uses v1 and the latest migrated config, not obsolete interpreters.

The only primary engine tree is v1.0.0; Windows and Git Bash both resolve the
same managed CLI after removing the redundant user-bin shim. A native idle exit
and the original watcher's recovery succeeded after deletion. The live gateway
reports v1.0.0/SHA, Feishu connected, and Bitable re-registered its tools and later
recycled while idle. Read-only acceptance retains identity/model/credentials,
all six schedules and historical samples. At 20:54 the original 20:00 reminder's
receipt was verified using the migrated interpreter; no extra test message.

Cutover acceptance now also checks absent retired artifacts, sole Windows CLI
resolution, and migrated MCP/cron interpreters. Runtime PM dependency workspaces
belong to this v1 source; its upstream `0.0.0` build label is not an old install.

## 2026-12-12 incident replay

22 Node and 18 Python tests passed. Additional V1 hook dispatch in an isolated
temporary home vetoed a retired script, allowed prepare-run and returned
unverified for a failed readback with exit code zero. A live read-only
five-page history check completed. The gateway loaded the hooks and
emitted over 50 health samples after a clean idle recycle. Outage recovery
and task creation tests used fakes. See the [sanitized report](../../knowledge/reports/2026-12-12_HERMES_RELIABILITY.md).
