#!/usr/bin/env bash
# Runs the test suite in the Docker `tests` service, with a report every time.
#
#   scripts/test.sh              unit + integration + contract (fast, offline, parallel)
#   scripts/test.sh e2e          e2e only (its own app, every outside service faked)
#   scripts/test.sh all          unit + integration + contract, then e2e in a pytest run of its own (no heavy)
#   scripts/test.sh push         default + heavy (ffmpeg): what CI runs on push
#   scripts/test.sh live         live only: REAL Drive sandbox / providers / proxies (free)
#   scripts/test.sh deploy       all + heavy + live: the gate before a deploy (free)
#   scripts/test.sh paid         the real provider jobs that cost money -- by hand only
#   scripts/test.sh snapshot     migrations on a copy of the prod snapshot
#   scripts/test.sh durations    a `push` run, then .test_durations from it
#                                (CI's three test groups split by these times)
#   scripts/test.sh affected     the tests of the files changed since HEAD (scripts/affected_tests.py)
#   scripts/test.sh <args...>    anything else goes straight to pytest (parallel, like the presets)
#
# Every run writes:
#   reports/<timestamp>/output.log   the full output (also shown live)
#   reports/<timestamp>/report.json  pytest-json-report (all / deploy: + report-e2e.json)
#   reports/latest/                  a copy of the newest run's folder
#   volume test_allure               raw Allure results (previous history kept);
#                                    not the Windows bind mount, which doubled
#                                    the run (docker-compose.dev.yml)
#   reports/allure-report/           the generated Allure report (scripts/report.sh)
set -uo pipefail
# Git Bash rewrites /container/paths into C:/... (a stray `C:` folder of
# results in the checkout, 2026-11-08); every path here is the container's.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.." || exit 1

compose=(docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile test)
# Parallel, one test database per xdist worker; every e2e test goes to one
# worker (xdist_group "e2e", tests/conftest.py), which starts the one app.
# At most 4: 6 logical cores on the dev PC, and it has to stay usable (2026-11-09:
# 6 workers + ffmpeg + another project's tests: 24 min instead of 7, PC hanging).
parallel=(-n auto --maxprocesses=4 --dist loadgroup)

argument_count=$#
preset="${1:-default}"
tree_now() { git rev-parse 'HEAD^{tree}'; }
gate_green=reports/hooks/gate.green
clean_at_start="$(git status --porcelain)"

if [[ "$preset" == push && $# -eq 1 && -z "$clean_at_start" && -f "$gate_green" ]]; then
    read -r green_tree green_time < "$gate_green"
    if [[ "$green_tree" == "$(tree_now)" ]]; then
        echo "test.sh: push skipped, the deploy gate passed on this exact tree ($green_tree at $(date -d "@$green_time" '+%F %T' 2>/dev/null || echo "$green_time"))"
        exit 0
    fi
fi

browser_args=()
no_tests_collected=5

split_marker() {
    caller_marker=""
    rest=()
    while [[ $# -gt 0 ]]; do
        if [[ "$1" == -m && $# -gt 1 ]]; then
            caller_marker+=" and ($2)"
            shift 2
        else
            rest+=("$1")
            shift
        fi
    done
}

case "${1:-}" in
    "") args=("${parallel[@]}") ;;
    e2e) shift; args=(-m e2e "$@") ;;
    all)
        shift
        split_marker "$@"
        selected="not live and not snapshot and not heavy and not paid$caller_marker"
        args=(-m "not e2e and $selected" "${parallel[@]}" "${rest[@]}")
        browser_args=(-m "e2e and $selected" "${rest[@]}")
        ;;
    push) shift; args=(-m "not e2e and not live and not snapshot and not paid" "${parallel[@]}" "$@") ;;
    live) shift; args=(-m "live and not paid" "$@") ;;
    deploy)
        shift
        split_marker "$@"
        selected="not snapshot and not paid$caller_marker"
        args=(-m "not e2e and $selected" "${parallel[@]}" "${rest[@]}")
        browser_args=(-m "e2e and $selected" "${rest[@]}")
        ;;
    paid) shift; args=(-m paid "$@") ;;
    snapshot) shift; args=(-m snapshot "$@") ;;
    durations) shift; args=(-m "not e2e and not live and not snapshot and not paid" "${parallel[@]}" "$@"); store_durations=1 ;;
    affected)
        shift
        mapfile -t changed < <({ git diff --name-only HEAD; git ls-files --others --exclude-standard; } | sort -u)
        if ! selected=$("${compose[@]}" run --rm --no-deps -T tests uv run --frozen python scripts/affected_tests.py "${changed[@]}"); then
            echo "test.sh: affected: the selector crashed, no test list" >&2
            exit 1
        fi
        mapfile -t picked <<< "$selected"
        [[ -n "$selected" ]] || picked=()
        if [[ ${#picked[@]} -eq 0 ]]; then
            echo "test.sh: affected: no test belongs to the changed files"
            exit 0
        fi
        echo "test.sh: affected: ${#picked[@]} test files:"
        printf '  %s\n' "${picked[@]}"
        browser_files=()
        plain_files=()
        for file in "${picked[@]}"; do
            if [[ "$file" == tests/e2e/* ]]; then browser_files+=("$file"); else plain_files+=("$file"); fi
        done
        selected="not live and not snapshot and not paid"
        if [[ ${#plain_files[@]} -eq 0 ]]; then
            args=(-m "e2e and $selected" "${browser_files[@]}" "$@")
        else
            args=(-m "not e2e and $selected" "${parallel[@]}" "${plain_files[@]}" "$@")
            [[ ${#browser_files[@]} -eq 0 ]] || browser_args=(-m "e2e and $selected" "${browser_files[@]}" "$@")
        fi
        ;;
    *) preset=files; args=("${parallel[@]}" "$@") ;;
esac

stamp="$(date +%Y%m%d-%H%M%S)"
run_dir="reports/$stamp"
mkdir -p "$run_dir"

lock=reports/.running
printf '%s\n%s %s\n' "$preset" "$$" "$stamp" > "$lock"
trap 'rm -f "$lock"' EXIT

# The results volume starts empty but for the previous report's history
# (Allure trends and flaky detection). Inside the container: the volume is
# only there. The old bind-mounted results folder goes once.
rm -rf reports/allure-results
# shellcheck disable=SC2016  # $@ is the container shell's
prepare='find /allure-results -mindepth 1 -delete && if [ -d reports/allure-report/history ]; then cp -r reports/allure-report/history /allure-results/history; fi && exec "$@"'

pytest_run() {
    local results=$1 report=$2
    shift 2
    local setup=()
    if [[ "$results" == fresh ]]; then setup=(sh -c "$prepare" sh); fi
    echo "test.sh: pytest $* -> $run_dir"
    "${compose[@]}" run --rm tests "${setup[@]}" uv run --frozen pytest \
        --alluredir=/allure-results \
        --json-report --json-report-file="$run_dir/$report" --json-report-omit=log \
        --durations=20 \
        "$@" 2>&1 | tee -a "$run_dir/output.log"
    return "${PIPESTATUS[0]}"
}

start=$(date +%s)
pytest_run fresh report.json "${args[@]}"
status=$?
summarized=(reports/latest/report.json)
if [[ ${#browser_args[@]} -gt 0 ]]; then
    pytest_run kept report-e2e.json "${browser_args[@]}"
    browser_status=$?
    summarized+=(reports/latest/report-e2e.json)
    if [[ "$argument_count" -eq 1 ]]; then
        [[ "$status" -ne 0 ]] || status=$browser_status
    elif [[ "$status" -eq "$no_tests_collected" ]] \
        || [[ "$status" -eq 0 && "$browser_status" -ne "$no_tests_collected" ]]; then
        status=$browser_status
    fi
fi
echo "test.sh: pytest exit $status in $(( $(date +%s) - start ))s" | tee -a "$run_dir/output.log"

# Generate the report now so the history moves on with every run.
"${compose[@]}" run --rm --no-deps -T allure generate --clean \
    -o reports/allure-report /allure-results > "$run_dir/allure.log" 2>&1 \
    || echo "test.sh: allure generate failed, see $run_dir/allure.log"

# A plain copy, not a symlink: Windows hosts do not follow WSL symlinks.
rm -rf reports/latest
cp -r "$run_dir" reports/latest
# The last 10 runs: 1030 folders had piled up, in the way of every file watcher.
find reports -maxdepth 1 -type d -name '20*' | sort -r | tail -n +11 | xargs -r rm -rf

if [[ -n "${store_durations:-}" && "$status" -eq 0 ]]; then
    "${compose[@]}" run --rm --no-deps -T tests uv run --frozen python scripts/test_durations.py \
        || status=1
fi

summary_flags=()
if [[ ${#browser_args[@]} -gt 0 && "$argument_count" -eq 1 ]]; then
    summary_flags=(--every-run-collects)
fi
"${compose[@]}" run --rm --no-deps -T tests uv run --frozen python scripts/test_summary.py "${summary_flags[@]}" "${summarized[@]}" | tee reports/latest/summary.txt "$run_dir/summary.txt"
[[ ${PIPESTATUS[0]} -eq 0 ]] || status=1

if [[ "$preset" == deploy && "$argument_count" -eq 1 && "$status" -eq 0&& -z "$clean_at_start" && -z "$(git status --porcelain)" ]] \
    && grep -q '^RESULT GREEN' reports/latest/summary.txt; then
    mkdir -p "$(dirname "$gate_green")"
    echo "$(tree_now) $(date +%s)" > "$gate_green"
    echo "test.sh: gate green on tree $(tree_now) -> $gate_green"
fi

echo "test.sh: report -> reports/latest/report.json, open with scripts/report.sh"
exit "$status"
