# Hermes collection operations

Small tools for the existing, single Hermes employee. Business judgment remains
with Hermes; this package enforces operation identity, one submission, and
independent verification. It is not another business database or agent service.

Runtime: `~/.hermes/tools/company-collection-ops/`. Local requests, ledgers,
lessons, credentials and evidence **must not be committed** to this public repo.
Tests use synthetic identities and a simulated platform.

## Command entry consistency

Git Bash's existing `~/bin/hermes` uses `hermes-cli.sh` to forward arguments to
the managed `$HERMES_HOME/bin/hermes.exe` (default `~/.hermes`). It contains no
versioned engine path. Back up the prior user-bin file before replacing it.
`verify_v1_cutover.py` checks the live gateway, managed Windows CLI **and** Git
Bash CLI against the same engine. Package metadata from an unrelated `pip show`
is not evidence of the running gateway's version. The current retained package
record is not uninstalled because existing company tools use that environment.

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

For policy rollback, first let business work finish. Restore the backed-up config
and two startup scripts, then reload only the existing watcher and request a clean
gateway restart. Preserve all newer business data; no database restore is needed
for these config-only changes. The prior v1 engine/Feishu-only selection stays in
place. Private before/after samples and file hashes live under the formal home's
`state/collection-ops/memory-20261209/` and `backups/memory-policy-20261209-1718/`.

The [versioned request interface](skills/ldp-platform-map/references/operation-interface.md)
describes the private request and one-shot Ego entry. [Validation](VALIDATION.md)
distinguishes deployed components from synthetic and pending real acceptance.
The automatic task adapter is held until the current page's no-autosave and
independent detail/recipient contract is established; no preview is a real task.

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
