# Hermes collection operations

Small tools for the existing, single Hermes employee. Business judgment remains
with Hermes; this package enforces operation identity, one submission, and
independent verification. It is not another business database or agent service.

Runtime: `~/.hermes/tools/company-collection-ops/`. Local requests, ledgers,
lessons, credentials and evidence **must not be committed** to this public repo.
Tests use synthetic identities and a simulated platform.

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
