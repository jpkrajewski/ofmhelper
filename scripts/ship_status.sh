#!/usr/bin/env bash
# Copyright (C) 2026 jpkrajewski
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
git fetch origin --quiet
main_sha=$(git rev-parse origin/main)
if deploy=$(gh run list --workflow Deploy --branch main --limit 1 --json status,conclusion,headSha --jq '.[0] // empty | "\(.status) \(.conclusion) \(.headSha)"'); then
  case "$deploy" in
    "completed success $main_sha") live=yes ;;
    *) live=no ;;
  esac
else
  live=unknown
fi
echo "live on prod? $live (origin/main ${main_sha:0:7}, last deploy run: ${deploy:-none})"
pr=$(gh pr list --base main --head dev --state open --json number --jq '.[0].number // empty')
if [ -z "$pr" ]; then
  echo "approved? none (no open dev->main PR)"
else
  review=$(gh pr view "$pr" --json reviews --jq '[.reviews[] | select(.author.login | test("coderabbit"; "i"))] | last | .state // "none"')
  echo "approved? $review (PR #$pr)"
fi
echo "dev vs origin/dev: $(git rev-list --left-right --count origin/dev...dev | awk '{print "behind " $1 ", ahead " $2}')"
if [ -n "$pr" ]; then
  echo "PR #$pr checks:"
  gh pr checks "$pr" | awk '{print "  " $0}'
  owner=$(gh repo view --json owner --jq .owner.login)
  repo=$(gh repo view --json name --jq .name)
  open_threads=$(gh api graphql -F owner="$owner" -F repo="$repo" -F number="$pr" -f query='query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){reviewThreads(first:100){nodes{isResolved}}}}}' --jq '[.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length')
  echo "unresolved review threads: $open_threads"
fi
if [ -e reports/.running ]; then echo "test run: reports/.running exists"; else echo "test run: none"; fi
