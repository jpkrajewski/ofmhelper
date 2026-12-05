#!/usr/bin/env bash
# Copyright (C) 2026 jpkrajewski
set -euo pipefail
cd "$(dirname "$0")/.."
settings_dir=$(mktemp -d "${TMPDIR:-/tmp}/semgrep-settings-XXXXXX")
trap 'rm -rf "$settings_dir"' EXIT
export SEMGREP_SETTINGS_FILE="$settings_dir/settings.yml"
semgrep=(uvx --quiet --python 3.13 semgrep@1.187.0)
flags=(--metrics=off --disable-version-check -q)
zero_tolerance=.semgrep.yml
new_code=.semgrep/new-code.yml
case "${1:-}" in
  test)
    "${semgrep[@]}" --test "${flags[@]}" --config "$zero_tolerance" .semgrep/zero-tolerance.py
    "${semgrep[@]}" --test "${flags[@]}" --config "$new_code" .semgrep/new-code.py
    exit
    ;;
  new)
    baseline=$2
    shift 2
    "${semgrep[@]}" scan --config "$new_code" --baseline-commit "$baseline" \
      "${flags[@]}" --error --emacs "$@"
    exit
    ;;
esac
if [ $# -gt 0 ]; then
  "${semgrep[@]}" scan --config "$zero_tolerance" "${flags[@]}" --error --emacs "$@"
  exit
fi
out=reports/semgrep
mkdir -p "$out"
roots=(src tests scripts alembic .claude/hooks)
status=0
"${semgrep[@]}" scan --config "$zero_tolerance" "${flags[@]}" --error --emacs "${roots[@]}" \
  > "$out/latest.txt" || status=$?
"${semgrep[@]}" scan --config "$new_code" "${flags[@]}" --emacs "${roots[@]}" > "$out/new-code.txt"
grep -ho 'error([a-z-]*)' "$out/latest.txt" "$out/new-code.txt" | sort | uniq -c | sort -rn \
  > "$out/counts.txt" || true
cat "$out/latest.txt"
echo "semgrep: $(grep -c ':error(' "$out/latest.txt" || true) zero-tolerance findings -> $out/latest.txt"
echo "semgrep: new-code rules, whole repo, per rule -> $out/counts.txt"
cat "$out/counts.txt"
exit "$status"
