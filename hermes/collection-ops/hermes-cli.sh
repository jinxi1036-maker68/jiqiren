#!/usr/bin/env bash
# Git Bash entry for the same managed CLI used by Windows and the formal gateway.
# Resolve at call time so an upgrade never leaves this shim pinned to an old tree.
set -e
hermes_runtime_home="${HERMES_HOME:-$HOME/.hermes}"
if command -v cygpath >/dev/null 2>&1; then
  hermes_runtime_home="$(cygpath -u "$hermes_runtime_home")"
fi
exec "$hermes_runtime_home/bin/hermes.exe" "$@"
