---
name: ship
description: Commit, push and deploy this repo to production, then watch it go live. Use ONLY when the owner says "ship", "commit", "push" or "deploy" in this turn — never on your own initiative. Runs the deploy test gate, commits on dev, pushes, watches CI, merges the promote PR (that merge is the production deploy), watches the Deploy workflow, checks /health, Logfire errors and new Sentry issues for the new release, and reports.
---

# Ship

The owner's word ("ship" / "commit" / "push" / "deploy") is the only trigger.
Without it: report what changed and stop. Approval covers this one batch only.

Each step must pass before the next. A failure: stop, quote the error, fix it
or report it. Never `--no-verify`, never force-push, never `git stash`.

## 0. Open the ship
`mkdir -p reports/hooks && git rev-parse --short HEAD > reports/hooks/ship.open`.
The git and tests hooks (`.claude/hooks/guards/`) let commit, push, the
promote merge and the deploy gate through while this file exists, also in the
next session when a ship was cut short. Step 10 removes it.

## 1. Own files only
Other Claude sessions share this checkout.
- `git status --short` and `git diff --stat`: name every file. Stage only the
  files this session changed (`git add <paths>`, never `git add -A`). A file
  another session is mid-way through: leave it, say so.
- `git fetch origin && git status -sb`: dev behind origin/dev means another
  session pushed. `git pull --ff-only` first; never rebase someone else's work.

## 2. Review
The Agent tool with `subagent_type` `caveman:cavecrew-reviewer`, a read-only
review of the diff that is about to ship (code and config; not uv.lock, not
moved docs). Only if it fails or times out, Kimi as backup (the `kimi` skill;
say why the reviewer failed). Owner 2026-11-20: cavecrew first, Kimi the
fallback.
- The brief carries the `failure-modes` skill (`.claude/skills/failure-modes/SKILL.md`)
  and the `.claude/rules/*.md` files whose `paths` match the changed files. The
  reviewer names each broken failure mode and each broken rule (for a Zalando
  rule, its id), and returns every finding in one pass.
- One fix round for all findings, then one review of the fixes only. Every
  finding that breaks the feature's contract is fixed, none deferred; a finding
  is disproved only with the quoted code. A `tests/unit/architecture/baseline.json`
  that grew is a HIGH finding.
- Name every finding and what happened to it in the report.

## 3. Dependencies (every ship, before the commit)
Renovate opens the bump PRs (into `dev`, label `deps`; `renovate.json`);
GitHub's Dependabot only raises alerts. Both are checked here, so a ship also
keeps the dependencies current.
- `gh pr list --base dev --label deps --json number,title,labels,statusCheckRollup`
  - green, not a major update: merge it (`gh pr merge <n> --merge`), then
    `git pull --ff-only`.
  - a major update (title says "major", or its own PR): do not merge; name it in
    the report, the owner decides.
  - red: open the failing check (`gh pr checks <n>`, `gh run view <id>
    --log-failed`). A small fix (an API rename, a test pinned to an old value):
    fix it on dev in this batch and close the PR as superseded. Otherwise leave
    it open and name it with the error line.
  - Never merge a Renovate PR whose base is `main` ("Configure Renovate"
    targets main): merging main is the production deploy.
- `gh api "repos/jpkrajewski/ofmhelper/dependabot/alerts?state=open" --jq
  '.[] | "\(.security_advisory.severity) \(.dependency.package.name)
  fix:\(.security_vulnerability.first_patched_version.identifier)"'`
  - an alert with a fix and no open Renovate PR for it: `$C --profile test run
    --rm --no-deps -T tests uv lock --upgrade-package <name>` (a security fix
    skips the two-week age rule), rebuild the test image
    (`$C --profile test build tests`).
  - an alert with no fix: name it in the report.
- Anything merged or upgraded here is part of the commit below; the gate runs
  once on the committed tree.

## 4. Commit locally, then the gate once
Conventional message (`feat:` / `fix:` / `test:` / `chore:`), one line saying
what the owner gets, as earlier commits do (`git log --oneline -10`). Commit
alone, no push: a pre-commit hook that reformats a file stops the commit
(re-add that file, commit again).

The gate runs ONCE, on the committed tree: `scripts/test.sh deploy` (all +
heavy + live; free, no `paid`). Report what `reports/latest/summary.txt` says
(`scripts/test_summary.py`: counts, files that did not import, each failure
with its error, the 10 slowest). Green = `test.sh` exit 0 AND `RESULT GREEN`;
anything else = stop. Never read report.json with a reader of your own: its
per-test list leaves out files that failed to import (2026-11-20: "6285
passed" reported green over 5 errors).
- A fix after a green gate: its scoped tests (plus the page's e2e if JS
  changed), a new commit. Not the gate again: pre-push and CI rerun the suite,
  and the `push` preset reuses a green gate of the same tree
  (`reports/hooks/gate.green`).

## 4b. Push dev
`git push origin dev` runs the 3+ minute pre-push suite, so it goes with
run_in_background (the git guard denies a foreground push) and its log goes to
a file (`reports/loops/push.log`), not through a pipe; then compare
`git ls-remote origin dev` with HEAD. A push touching `.github/workflows/`
needs the gh token's `workflow` scope; if refused, the owner runs
`! gh auth refresh -s workflow`.

## 5. CI on dev
`gh run list --workflow CI --branch dev --limit 1`, then `gh run watch <id>
--exit-status`. Red: `gh run view <id> --log-failed`, fix, back to step 2
(review of the fix, then its scoped tests). The `tests` guard lets
`scripts/test.sh deploy` (or `all` / `push`) run again only when the tree in
`reports/hooks/gate.green` differs from `git rev-parse HEAD^{tree}` (read with a
5 s timeout). On the same tree it is denied; when git cannot be read it is
denied with the reason. Only the owner's prompt `gate` (the bare word) reruns
it on the same tree.

## 6. Promote = deploy
Green CI opens or updates the "Promote dev to main" PR
(`gh pr list --base main --head dev`). Merging it with a merge commit
(`gh pr merge <n> --merge`) is the production deploy. Two checks come first.

**Review comments.** No PR is merged with an open review comment. Every
reviewer counts, bots included: CodeQL posts each new alert as a review
comment. List them with `gh pr view <n> --comments` and
`gh api repos/jpkrajewski/ofmhelper/pulls/<n>/comments`. For each one:
1. Verify it against the code at the line it names. A CodeQL alert on a line
   that only moved comes back under a new number while the old number is
   marked fixed at the same moment
   (`gh api "repos/jpkrajewski/ofmhelper/code-scanning/alerts?state=fixed"`).
   Say so in the answer, but answer it like any other.
2. Close it one of two ways:
   - **A real defect:** fix it on dev with a test that fails without the fix,
     reply in the thread with what changed, and go back to step 2. The new
     push reruns CodeQL; resolve the thread once the alert shows as fixed.
   - **Not a defect:** reply in the thread with the reason and the evidence
     (the line of code that rules it out), resolve the thread (GraphQL
     `resolveReviewThread`), and dismiss the CodeQL alert with the matching
     reason (`false positive` or `won't fix`) and the same text
     (`gh api -X PATCH .../code-scanning/alerts/<id> -f state=dismissed ...`).
3. A review's summary text has no thread to resolve, whatever the review's
   state and whether it also has inline threads: close each request in it
   the same two ways (fixed with its test, or disproved with the evidence),
   then answer it in a PR comment that names how each one was closed. A
   reply alone closes nothing.
4. A `CHANGES_REQUESTED` review stays open after all its threads are
   resolved and still blocks the merge: once every request in its threads
   and its summary is fixed or disproved, dismiss it with the reason
   (`gh api -X PUT repos/<owner>/<repo>/pulls/<n>/reviews/<id>/dismissals -f message=... -f event=DISMISS`).
5. CodeRabbit pauses itself after several pushed commits (a PR comment
   "Reviews paused"); after that no new review comes, and
   `@coderabbitai review` is refused for commits it already reviewed
   (PR #118, 2026-11-29). Never wait on it: once its last threads and
   summary requests are closed as above, dismiss its change request and go on.

The `pr_comments` guard denies `gh pr merge` while a review thread is
unresolved or a reviewer's latest review requests changes. Name every comment
and how it was closed in the step 9 report. (Owner, 2026-11-20, after #103
was merged over an unanswered CodeQL comment: "YOU CANT MERGE IF THERE ARE
COMMENTS".)

**Running jobs.** Look at what runs on prod: the deploy kills every running
job (120 s grace). `running_jobs()` in the prod app container (read-only):
a job a person waits on (trials Generate/Upload, threads, edit, clone) =
wait for it to end, or tell the owner which and how long, and merge on
their word. Prod 2026-11-18: a deploy cut a trials Upload of 6 at 23 min,
the 6 never reached Drive and lost their selection (owner: "shit is
missing").

## 7. Watch the deploy
CI on main (it reuses the dev run when the tree is identical), then the Deploy
workflow: `gh run watch <id> --exit-status` for each. Deploy red: its
"Report container state on failure" step has `compose ps` + the last 100 log
lines — quote them.

## 8. Live check
- `curl -s -o /dev/null -w '%{http_code}' https://ascendglobal.cash/health` = 200.
- Logfire (skill `logfire`), the release is `git rev-parse --short HEAD` of main:
  errors on production since the deploy started, excluding retried outbound
  HTTP spans. New exception types since the release = report them.
- Sentry (MCP server `sentry`, project `ofmhelpers`): `search_issues` with
  `environment:production firstSeen:-1h` and that release. Every issue first
  seen since the deploy = report it with its link. First prove production
  reaches Sentry at all: `find_monitors` (project `ofmhelpers`, environment
  `production`): the `sweeps` monitor's last check-in is after the deploy
  (the sweeps process checks in every 5 minutes, `ofmhelpers/monitoring/sentry.py`
  `heartbeat`). If it is not there yet, one background wait (`run_in_background`
  loop, notified when done), never foreground sleeps. No fresh check-in = production
  sends nothing: report that, never "no issues". The MCP not signed in: say so.

## 9. Report
Start with `bash scripts/ship_status.sh`: live on prod, approved by the reviewer, dev vs origin/dev, PR checks, open review threads, running tests.
Commit sha, what shipped (one line per feature/fix), test counts, CI and
deploy run links, /health, Logfire errors since release (or "none"), Sentry
issues new since release (or "none", or why it could not be read), anything
not run. Then delete the shipped items' lines from `backlog.txt` (CLAUDE.md ONE
ITEM, SHIP, NEXT) and their entries from `backlog_processed.txt` (the owner's
sorted copy, untracked: an item shipped but still listed there was called
"not checked" 2026-11-27), also when the batch stopped at the commit.

## 10. Reflect
After the report (CLAUDE.md "SELF-LEARNING"), also when the owner's word covered only
the commit and the batch stops after step 4 (owner 2026-11-22: "self reflect after every
approved commit or deploy"; the `self_learn_after_deploy` guard holds a commit too): run the `self-learn` skill. It
reads every saved session log since the last pass (this ship's included):
owner corrections, failed calls, guard blocks, token waste; lessons become
checks, `BRAIN.md` lines (critical only, max 40) or `IMPROVEMENTS.md` lines,
then `scripts/self_learn.py --done`. Say in one line what was added or removed.
The `self_learn_after_deploy` guard keeps the session from ending until it ran.
- Read the session's plan file (if any) against what shipped: every item
  dropped, reverted or done another way is a candidate lesson.
- A trap a test or hook can catch: write that check instead of a line (or
  delete the line it replaces).
- `BRAIN.md` lines keep `<added> / hit <date>:`; bump the hit date of every
  line that helped this session. `IMPROVEMENTS.md` lines keep their
  `[agent can do]` / `[owner decides]` / `[needs owner check]` tag.
- Close the ship: `rm -f reports/hooks/ship.open`.
