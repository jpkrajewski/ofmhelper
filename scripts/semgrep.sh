#!/usr/bin/env bash
# Copyright (C) 2026 jpkrajewski
set -euo pipefail
cd "$(dirname "$0")/.."
scan=(uvx --quiet --python 3.13 semgrep@1.187.0 scan --config .semgrep.yml --metrics=off
  --disable-version-check --error -q --emacs)
if [ $# -gt 0 ]; then
  exec "${scan[@]}" "$@"
fi
out=reports/semgrep
mkdir -p "$out"
status=0
"${scan[@]}" src tests scripts alembic .claude/hooks > "$out/latest.txt" || status=$?
sort -o "$out/latest.txt" "$out/latest.txt"
cat "$out/latest.txt"
echo "semgrep: $(wc -l < "$out/latest.txt") findings -> $out/latest.txt"
exit "$status"
