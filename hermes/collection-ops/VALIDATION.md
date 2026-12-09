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
