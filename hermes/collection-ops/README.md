# Hermes collection operations

Small tools for the existing, single Hermes employee. Business judgment remains
with Hermes; this package enforces operation identity, one submission, and
independent verification. It is not another business database or agent service.

Runtime: `~/.hermes/tools/company-collection-ops/`. Local requests, ledgers,
lessons, credentials and evidence **must not be committed** to this public repo.
Tests use synthetic identities and a simulated platform.

## Routine Feishu requests

Use `collection_task` in an approved group. The gateway supplies the current
sender, chat and source message. Use `status` for historical receipts and
`lookup` for live claim verification. For a same-day create, supply a verified
reference task in the same group, collector and device suffix, plus a new SOP
or explicit copy instruction. The reference fixes project, scene, hours and
annotation. Use the full operation interface for other cases. Preview is the
default. A single authorized execute includes preflight and task-ID readback.
An error or unknown outcome requires ledger review before further action.
SOP edits remain preview-only on the current deployment.

## Command entry consistency

Windows and Git Bash both resolve the single managed `~/.hermes/bin/hermes.exe`.
After the Owner requested removal of every older installation, the redundant
`~/bin/hermes` shim was removed too. The source launcher filters retired PATH
entries inherited by the login supervisor; the user PATH no longer names the
old AppData venv. Do not recreate a versioned alias or reinstall a retired copy.
`verify_v1_cutover.py` checks the live gateway, managed Windows CLI **and** Git
Bash CLI against the same engine. Package metadata from an unrelated `pip show`
is not evidence of the running gateway's version. Old global packages were
uninstalled. The official v1 source's `pyproject.toml` uses build metadata
`0.0.0`; its PM dependency environment is part of this v1 install, with the live
Git version/SHA as the runtime identity.

`consolidate_v1.py` migrates Bitable and the two script-cron interpreters to the
v1-owned PM environment, after a six-tool native probe and verified data backup.
`Remove-LegacyHermes.ps1` defaults to a preflight: exact path allowlist, healthy
v1, completed dependency migration and no process running from a deletion target.
`-Apply` removes only the private manifest's approved targets. Active source,
formal business data, unrelated Python and other applications stay in place.
PowerShell 7 and literal extended paths handle legacy links/reserved filenames.

## Runtime memory

`configure_memory.py` backs up the existing config and startup scripts before
applying the scoped v1 policy. It disables the historical browser simulation
and Xianyu lab MCP entries, retaining their files. The Feishu Bitable tool stays
enabled, with a 600-second stdio idle timeout and native lazy registration.
The current server advertises schema TTL zero, so a cold launch still connects
to obtain fresh schemas; lazy registration needs a valid cache. Do not forge
cache metadata to avoid that refresh. Business data is never cached by this policy.

Native `agent.agent_cache` has at most eight warm sessions, a 30-minute idle TTL
and a 768 MiB pressure threshold. Running agents and unflushed transcripts are
protected by native pressure eviction. Persisted history remains authoritative;
recent sessions stay warm where possible. Code kernels retain native idle/LRU
limits (30 minutes/four kernels), with no session-state policy change.

`GatewayMemory.ps1` is loaded by the **existing watcher**, not another service.
It samples private committed bytes for the published PID and descendants every
60 seconds and overwrites one small local state file. Sustained root >1,200 MiB
or tree >1,800 MiB for five minutes, five observed idle minutes, 30 minutes uptime
and a six-hour cooldown permit a native restart-when-idle request. Exact boundary
values use `>=`. The helper checks native identity and live foreground/background
work; native cutover then rechecks incoming work atomically. Missing/stale status,
unknown ACK or active work never leads to a force-kill fallback. Busy periods can
exceed these soft thresholds; they are not a hard process memory limit.

The source launcher supports `-Action idle-recycle -ExpectedGatewayPid <pid>`.
It only requests a clean native exit; the one existing watcher owns recovery.
It also excludes an entirely Codex-specific transient Git credential overlay
from the long-lived runtime (Windows PowerShell 5.1 drops its empty reset values),
exposes installed Git, and checks the source checkout. User Git config is not edited.

For memory-policy rollback, first let business work finish. Restore only the
memory settings being reverted, retaining the migrated v1 interpreter paths.
The latest matching runtime config/scripts are in the single-v1 data recovery
point's `current-runtime/`, followed by the existing watcher's clean restart.
Preserve all newer business data; no database restore is needed for config-only
changes. Old engine rollback was retired by the Owner's single-v1 decision.
Private before/after samples and file hashes live under the formal home's
`state/collection-ops/memory-20261209/` and `backups/memory-policy-20261209-1718/`.

The [versioned request interface](skills/ldp-platform-map/references/operation-interface.md)
describes the private request and one-shot Ego entry. [Validation](VALIDATION.md)
distinguishes deployed components from synthetic and pending real acceptance.
The managed create flow was validated on 2026-12-14 using a single authorized
non-pi SN task. It distinguishes device dispatch, current binding and App
claim. The edit dialog may show the first label for a shared SN. The actual
assignment is checked against the response to the visible task-ID query.
See [scope and rollback](../../knowledge/reports/2026-12-14_HERMES_CREATE.md).

Use `--space-name` when provisioning. A new configuration starts on hold until
the operator verifies the current form and no-autosave behavior. Reconfiguration
of the same account, page and name retains the observed contract. The read-only
`source_check.py` helper compares sender-scoped Feishu sessions with the known
Owner DM. This identity helper is optional for routine work. All human members of
approved Feishu groups can directly mention the employee for daily collection
tasks, including task creation. The gateway's group list and mention rules
are authoritative. Only instructions from the current group speaker apply. Retrieved group history does not grant additional permissions.

## Recovery point

Run `python backup.py --home <formal-home> --destination <new-private-directory>`.
SQLite uses the online backup API and a separate restore probe. Other files are
hashed; config/skills/plugins/startup/cron are copied. This supports rollback,
not a new employee. A live backup is not a final upgrade cutover backup: stop
admissions, drain, and take another one before a schema-changing upgrade.

Do not restore only an old executable after a database migration. Stop the
single startup chain, reconcile any uncertain external submissions, then
restore the matching executable target, config and database as a set. Never
overwrite a live SQLite file or discard an uncertain task to make a test pass.

## 2026-12-12 maintenance

The gateway startup hook lives under `hooks/collection_health`. It uses the
same gateway PID and reads the existing watchdog sample. Seven rotating files
and `health/latest.json` live under the private collection state. DNS health
and SDK connection events are separate from delivery receipts. The latest
sample may predate a reboot, so always check its time and PID.

A normal scheduled invocation writes a ticket under `outbox`. It retains a
digest and deadline. The worker rechecks the date, current enabled job,
target and content before a retry. The reminder window is one hour and the
forecast window is four hours, with at most sixteen attempts. Automatic
recovery never posts to a group. A later explicit request with the day's
figures uses `--kind late-forecast` and defaults to preview. Unknown POST
outcomes remain query-only. Check both native cron history and the local
receipt because successful recovery does not rewrite a failed cron record.

For rollback, use the private deployment manifest and pre-change recovery
point. Drain active turns first. Restore changed code and settings as a unit,
including the prior plugin and skills. Move the new startup hook outside
the hooks directory if reverting. Preserve later memory additions, requests,
receipts and business data. Recover selectively from archived notes or routing
rows only where appropriate. Never overwrite the current database to revert
a config change. Keep only V1 and Feishu. After native idle recycle, verify
PID, heartbeat, connection and six job definitions. Reconcile outstanding
external actions by ID before resuming.
