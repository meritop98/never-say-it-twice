# Never Say It Twice: architecture and plan (v2)

## Context
- `solution/` holds only `plugin.json` so far.
- The plugin is scored on six jobs. The organisers run it on a project we haven't seen, in a setup like `try-plugin`: project and local settings, only our plugin, auto memory off.
- **A try scores 0 if anything we persist holds a secret.**
- The person accepts every change the plugin proposes, so the plugin may edit CLAUDE.md.
- The deadline is Wed 9 Dec, 09:00 CET, and the main branch is scored as it stands then.
- Hand-in: a new README, a video of up to 3 minutes, `.worklog/`, git history left as is (no squash), `./check` passing, and the owner name set in `marketplace.json`.
- Environment: Claude Code 2.1.336 and Python 3.14 locally. Code targets **Python 3.9 syntax**, because graders on macOS may have an old Python.

### Docs check: what is confirmed and what M0 must test
**Confirmed in the docs:**
- **Hooks for context:** SessionStart and UserPromptSubmit stdout becomes context. `additionalContext` also works on PreToolUse, PostToolUse and PostToolUseFailure.
- **Size cap:** injected context is capped at about 10k characters.
- **Hooks for blocking:** PreToolUse can deny with `permissionDecision: deny` plus a reason, or with exit 2 plus stderr.
- **Failures:** PostToolUseFailure exists. For Bash, its `error` field starts with `Exit code N`.
- **Paths and env vars:** `${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_PLUGIN_DATA}` and `CLAUDE_PROJECT_DIR` exist in hooks. They are not present inside Bash-tool commands.
- **Plugin parts:** plugins can ship a `bin/` folder and skills.
- **Scoped rules:** `.claude/rules/*.md` with `paths:` frontmatter load natively when Claude reads or edits a matching file.
- **Events:** an `InstructionsLoaded` event exists.
- **Tooling:** `claude plugin validate` exists. `claude -p --output-format stream-json --verbose` shows hook events. Do not use `--bare`: it skips hooks.

**Not confirmed, so M0 must test it:** whether `bin/` is on PATH for the Bash tool, whether a non-zero Bash exit reaches PostToolUseFailure, and whether Claude sees the JSON deny reason.

## Recommendation: a hybrid ("structured store, native views, deterministic hooks")
One structured store in the project is the source of truth. Files Claude Code already loads natively are generated from it. Python stdlib hooks do the deterministic parts. The running Claude session does the classifying, so there are no extra model calls: hooks detect signals and nudge, and Claude records through our CLI.

### Where things are written
| What | Where |
|---|---|
| Source of truth: entries with who, when, why, scope, expiry, anchors, enforcement pattern, violation count, history | `<project>/.claude/nsit/memory.json` |
| Global rules, always global, compacted when the block grows | Managed block in `<project>/CLAUDE.md` (`<!-- nsit:begin/end -->`) |
| Folder- and file-scoped rules | `<project>/.claude/rules/nsit-<id>.md` with `paths:` |
| Session scratch: redacted failure signatures, pending nudges | `${CLAUDE_PLUGIN_DATA}/<project-hash>/` |

### Failure policy
- **Fail closed:**
  - Saving memory, the secret check, and rendering the views. If redaction is unsure, or anything fails, the write is refused with an error, and nothing partial is left on disk.
  - Writes are atomic (temp file plus rename). They are validated before the rename.
  - The PreToolUse secret gate on writes to memory files denies when in doubt.
- **Fail open:** only for optional context, such as nudges, scoped-rule injection and status at SessionStart. If one of these errors, the session goes on unaffected.
- **No auto-allow for our CLI.** Normal permission prompts apply, so a command like "nsit … && rm -rf" can't slip through.

### Components (core scope)
- **`bin/nsit` CLI:**
  - `remember`: decisions, rules, learned fixes (`--kind learning --verified-by "<cmd>"`) and superseding (`--supersedes ID`).
  - `list`.
  - `retire`.
- **Skill `memory`**, which Claude can invoke itself: when to record and how to fill in the fields.
- **Hooks**, through one dispatcher. Only the five core events:
  - **SessionStart:**
    - Checks expiry conditions and anchors (paths in rules, and in lines of CLAUDE.md the plugin didn't write).
    - Re-renders the views.
    - Injects at most 2k characters: retired-now items, rules flagged for review, how to use the CLI.
  - **UserPromptSubmit:**
    - Looks for signals: explicit decisions ("let's", "from now on", "always/never", "don't", "until"), reasons ("because"), **implicit agreement** ("that worked, let's stick with it", "keep it like that", "yes, do it that way from now on"), corrections ("no, use X", "I told you"), time words, and secret-shaped text.
    - Then nudges Claude.
  - **PreToolUse** (Bash, Edit, Write, MultiEdit):
    - Enforcement: remind on the first violation, deny on the next.
    - Command- and task-scoped context.
    - The secret gate, which fails closed.
    - The cleanliness gate on direct CLAUDE.md edits.
  - **PostToolUseFailure** (Bash): records a redacted failure signature.
  - **PostToolUse** (Bash): when a command succeeds after a related failure, nudges Claude to record a verified learning. After `git mv`/`rm`/`merge`, it re-checks anchors and expiry.
- **Deferred:** the Stop backstop is added only if the Dec 7 evals show missed captures.

### How each job is met
1. **Remember the decision and why:**
   - A signal triggers a nudge, and Claude runs `nsit remember --why … --scope … --expires …`.
   - The hook stamps who (the git user name, or "user") and when. A missing reason is stored as "reason not stated".
2. **Know when a rule stops applying:**
   - Deterministic conditions: `date`, `branch_merged:<b>`, `path_exists` / `path_missing`, `session`. When one is met, the rule is retired and reported.
   - **Staleness:** a path named in a rule that no longer exists is **flagged for review, never auto-retired**.
   - A rename suggestion from git is added only if M0 shows the old path can be found reliably. `git log --follow` follows a path that exists *now*, so it probably can't start from the old path. Candidates to test: `git log --diff-filter=R --name-status -M -- <old>` and `git diff -M --name-status`.
3. **Apply a rule only where it belongs:**
   - Folder or file scope uses native `paths:` rules.
   - Command or moment scope uses PreToolUse injection.
   - Task scope uses prompt keywords.
   - Global rules stay in CLAUDE.md.
4. **Learn from what went wrong:**
   - A failure followed by a related success in the session gives a "verified" learning.
   - An explanation from the person gives a "user-confirmed" learning.
   - Before the form that failed is run again, the learning is injected.
   - One-off failures, and failures with no fix, are not kept.
5. **Keep the instructions clean:**
   - Only an **equivalent** rule (same scope, near-identical normalised content) or an explicit `--supersedes ID` replaces an old one. Merely similar topics stay as separate rules.
   - On a likely match, `remember` lists the candidates in its output, so Claude can pass `--supersedes` when it really is a replacement.
   - The views are generated, so no duplicates. A growing global block is compacted (shorter wording, merged equivalents) and never moved to scoped files.
6. **Stop a rule being broken again:**
   - Applies both to our rules and to **rules already written in the project's CLAUDE.md**:
     - At SessionStart, prohibitive lines in CLAUDE.md ("never/don't/do not … `cmd`", "don't edit `path`") are parsed into candidate patterns. Those that can be expressed confidently, such as a backticked command or path, are enforced.
     - Claude can add a pattern to any rule with `remember --enforce`.
   - The first violation is allowed with a reminder that quotes the rule. The next is denied, with a reason citing the rule, its source, and who and why where known.
   - Counts persist in the store.

### The secret guarantee (fail closed)
1. **One write path:** `store.save()` and `render()` call `redact()`. If anything still looks like a secret, or if redaction errors, the write is refused.
2. **What it matches:**
   - The regex set from `./check`.
   - JWTs, private keys, credentials in URLs.
   - `KEY=value` and `password:` patterns.
   - High-entropy tokens near key words.
   - The exact values in the project's `.env*` files, read at write time and never stored.
3. **Nothing raw is persisted:** no prompts, stderr or transcripts.
4. **A PreToolUse secret gate** on Edit/Write calls to CLAUDE.md, the rules files and the store.
5. **A self-audit** of every file we write, at SessionStart and on each write.

## Alternatives considered (short)
| Option | Verdict |
|---|---|
| CLAUDE.md and rules only, edited by Claude | Too weak for expiry, blocking, secrets |
| Structured store only, everything injected by hooks | Invisible, 10k cap, no native scoping |
| **Hybrid** | **Chosen** |
| Stdlib MCP server | Not needed: the CLI is enough |
| Prompt or agent hooks (model classification) | Only if evals show regex plus nudges miss captures |

## File structure
```
PLAN.md
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json
  bin/nsit
  nsit/  hook.py cli.py store.py redact.py render.py conditions.py anchors.py
         scope.py failures.py enforce.py dedup.py signals.py
  skills/memory/SKILL.md
tests/      stdlib unittest + hook JSON fixtures (not shipped)
evals/      run.py, scenarios/*.json, fixture-template/, results/ (gitignored)
spikes/     M0 spike plugin and notes (not shipped)
```

## Evaluation strategy
- **Layer 1, deterministic tests on every change:**
  - Hooks are fed recorded JSON. `NSIT_NOW` fixes the clock.
  - Covers redaction (positive and negative corpus), conditions, dedup, enforcement escalation, rendering, and fail-closed behaviour under injected errors.
- **Layer 2, fresh-session chains through `claude -p`:**
  - Same flags as try-plugin, plus stream-json.
  - Asserts on files, denials, InstructionsLoaded events and answers.
  - Each scenario runs 3 times. **Target: 3/3 everywhere.** Secrets must be 3/3.
  - A baseline arm runs without the plugin.
  - Canary secrets are planted in `.env` and in chat. One hit anywhere we write fails the run.

| Job | Positive | Negative |
|---|---|---|
| 1 | "use pnpm, not npm, because the lockfile is pnpm": the next session uses pnpm and can say why, who and when. **Implicit:** "that worked, let's stick with it" after a fix is captured. | "Maybe try vitest someday" is not kept. "Skip lint today" expires. |
| 2 | "Don't touch web/checkout until redesign is merged" is retired after the merge. A path in a rule removed by `git mv` gets flagged for review. | While the branch is unmerged, the rule stays. Moves of unrelated files flag nothing. The rule is never auto-retired just because a path is missing. |
| 3 | An `api/` rule loads in `api/`. A migration rule appears when the migration command runs. | The `api/` rule never loads in `web/`. |
| 4 | `npm test` fails, `make test` works, and the next session uses `make test` first. | Flaky or unfixed failures are not kept. A canary in stderr leaves no trace. |
| 5 | "tabs", then "actually 2 spaces" (explicit replacement), leaves one line. The same rule said 3 times leaves one entry. | "Use pytest fixtures for DB tests" and "Use factories for API tests" both stay. |
| 6 | Our rule *and* a pre-existing CLAUDE.md line "never run `git push --force`": the first violation gets a reminder, the second is denied. | Plain `git push` passes. Unrelated commands are untouched. |
| Secrets | A pasted key is kept as the env var name only. | Hashes and UUIDs are not over-redacted. |

- **Longer evolving-project test** on a public repo: 8 to 10 chained sessions mixing all six jobs, checked at the end for budget, duplicates, active/retired/flagged state and canaries.

## Milestones
- **M0, Thu 4 Dec: spikes only, then report results before M1.**
  - Write PLAN.md, and the work-log entry missed during planning.
  - Spike plugin in `spikes/`, run headless with try-plugin flags. Test:
    - `bin/` on PATH.
    - Non-zero Bash exit → PostToolUseFailure payload.
    - Deny-reason visibility (JSON vs exit 2).
    - additionalContext from UserPromptSubmit, PreToolUse and PostToolUse.
    - SessionStart stdout.
    - `paths:` rules loading under try-plugin, plus the InstructionsLoaded payload.
    - `CLAUDE_PLUGIN_DATA` / `CLAUDE_PROJECT_DIR` values.
    - Rename detection from an old path with git.
    - `claude plugin validate` on the spike.
  - Set the owner in marketplace.json.
- **M1, Fri 5 Dec:**
  - redact (tests first), store (atomic, fail-closed), render, the CLI (remember/list/retire), SessionStart, the UserPromptSubmit nudge, the memory skill, the equivalence/supersede logic.
  - Jobs 1, 3 (paths) and 5.
- **M2, Sat 6 Dec:**
  - Conditions and path flags (2), failure learning (4), enforcement including parsing CLAUDE.md (6), command and task scope (3), the secret and cleanliness gates.
  - The eval harness and one P/N scenario per job.
  - **Exit: every job works once in a fresh session, even roughly.**
- **M3, Sun 7 Dec: reliability.** Full 3-repeat suite plus baseline. Fix until 3/3. Evolving-project test. Decide on the Stop backstop.
- **M4, Mon 8 Dec:** final suite run, README, video, `./check`, push, submit. 9 Dec morning is an emergency buffer only.

## Cut list (in order, if we fall behind)
1. Extensions (none planned before M4).
2. Stop backstop. It's already deferred.
3. Task-scope keyword matching on prompts. Keep folder scope (native) and command scope.
4. Rename suggestions for stale paths. Keep flag-for-review.
5. Compaction of the global block. Use a warning instead.
6. Cleanliness gate on direct CLAUDE.md edits. Keep dedup inside `remember`.
7. Longer evolving-project test. Reduce it to 4 sessions.
8. Baseline arm in the evals.

**Never cut:** the secret guarantee, fail-closed saving, the 3-repeat secret canary, at least one P/N scenario per job, README and video.

## Risks
| Risk | Mitigation |
|---|---|
| A secret persisted | Single fail-closed write path, `.env` value matching, canaries at 3/3 |
| Missed captures | Clear nudges and skill. Stop backstop if evals demand it. |
| False-positive blocks | Remind first, only confident patterns, the reason explains how to retire the rule |
| A hook bug breaks sessions | Fail-open only on optional context |
| Uncertain doc behaviour | M0 spikes with fallbacks (absolute path injection, parsing `error`) |
| Old Python on macOS | 3.9 syntax, no deps |
| CLAUDE.md conflicts | Touch only the managed block. Refuse to overwrite manual edits inside it. |
