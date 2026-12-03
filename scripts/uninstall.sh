#!/bin/sh
set -eu
BASE=${RECURSIVE_HOME:-"$HOME/Library/Application Support/RecursiveLabInstall"}
DATA=${RECURSIVE_DATA:-"$HOME/Library/Application Support/RecursiveLab"}
printf 'Stop Recursive Lab before uninstalling. Persistent data will be kept at:\n%s\n' "$DATA"
case "$BASE" in ''|/|"$HOME"|"$DATA") printf 'Refusing unsafe installation path.\n' >&2; exit 1 ;; esac
if [ -x "$BASE/recursive-lab" ]; then
  "$BASE/recursive-lab" --emergency-stop || true
fi
rm -rf "$BASE/releases" "$BASE/python" "$BASE/ollama" "$BASE/recursive-lab" "$BASE/ollama.log"
rm -rf "$HOME/Applications/Recursive Lab.app"
printf 'Application removed. Shared Ollama models and evolution history were preserved.\n'
