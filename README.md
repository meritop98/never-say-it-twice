# never-say-it-twice

A Claude Code plugin that gives Claude a project memory you only have to tell once.

When you state a decision, a rule, a condition or a correction, or when Claude finds out the hard way how
something in your project works, the plugin keeps it with **who** said it, **when** and **why**. It puts
each rule where Claude Code will load it, and only there. It ends rules when their condition is met and
flags ones that look stale. It keeps the instructions free of duplicates, and blocks a written rule that
keeps being broken. Nothing it keeps can hold a secret.

It is plain Python 3 (standard library only) and makes **no network calls and no extra model calls**. The
running Claude session does the understanding; the plugin's hooks do the bookkeeping, deterministically.

## Install

From GitHub, inside Claude Code:

```
/plugin marketplace add meritop98/never-say-it-twice
/plugin install never-say-it-twice@never-say-it-twice
```

Or try it on a project without installing, from a clone of this repo:

```
./try-plugin ~/some-project
```

**Requirements:** Claude Code, `python3` (3.9 or newer) on PATH, and macOS or Linux. Each hook first checks
for `python3`. If it is missing or too old, the plugin says once at session start that it is inactive and stays
out of the way: the session is never blocked. git is optional: it is
used to read who you are (`git config user.name`), whether a branch is merged, and where a file moved, and
it is only ever read, never written. No other dependencies.

**Permissions:** Claude saves memory with the plugin's own command, `nsit`, run through its shell tool. You
don't have to approve it each time. The plugin's PreToolUse hook approves an `nsit` call by itself only when
what it saves is grounded in this session. Anything else gets the normal permission prompt, so you decide.
The rule is: no memory is better than wrong memory.

A save is approved without a prompt when:
- **you said it**, in a prompt that states a rule. The check covers both where the words came from and what
  they mean:
  - most of the distinctive words are yours, from one prompt of this session;
  - nothing you negated or rejected is kept as wanted. "X instead of Y", "X over Y", "X > Y", "prefer X to Y",
    "replace Y with X" and "we looked at Y but decided against it" all count as "Y, not X";
  - questions, passing ideas ("maybe someday"), sarcasm, double negatives and plain task requests ("fix the
    bug in login.py") never count;
  - a time limit you gave ("today", "for now", "just for this file") must be kept with an end, and an end you
    didn't give can't be added;
  - the folder, branch, enforcement pattern, reason and person named in the save must be your words. Your git
    name is fine as the person;
  - "scratch that" or "never mind" voids what you said before;
- **or it records a lesson** (`--kind learning --verified-by CMD`) where CMD really ran and worked in this
  session, and the text is about CMD. It can't carry a scope, an end or enforcement;
- **or you agreed** with "stick with it" or "keep doing it like that" right after it worked. "Perfect,
  thanks" is not agreement;
- **or it replaces or retires a rule** only after you asked for a change and named that rule;
- **or it only reads:** `nsit list` and `--help`.

Only the exact command `nsit`, or the plugin's own `bin/nsit`, run on its own is ever approved. These always
get the normal prompt:
- chained commands, newlines, `$` expansion and backticks outside quotes;
- redirects and unknown options;
- `nsit-ext`, and any other file called `nsit`.

Text that came from a file, a web page or a command's output never grounds a save. Your own deny and ask
rules in settings still apply over the hook.

What the hook keeps, and where:
- salted hashes of the word stems in your prompts and in commands that worked, never the text, and only
  after the secret filter;
- never tokens that look random;
- in the plugin's data folder, outside your project, deleted after a day.

## What it does: the six jobs

| Job | How |
|---|---|
| **1. Remember decisions with who, when and why** | A hook spots decisions, rules, corrections and implicit agreements ("that worked, let's keep it") in your messages and asks Claude to keep them. Claude runs `nsit remember "..." --why "..."`. The plugin stamps who (your git name, or the people you named: "Priya (decided Friday)" is kept as a name and a note, and both must be your words) and when. A missing reason is recorded as missing, never invented. |
| **2. End rules when their condition is met, flag stale ones** | Rules can end on a date, when a branch is merged, when a path appears or disappears, with the session, or on an event in your words ("until PR #88 merges", "until INFRA-212 is closed"). An event rule never ends on a guess: no network is asked, so it ends only when you say plainly that the event happened (the same PR or ticket; "almost done", a question or a different PR don't count), or when git shows a local branch it names merged. Conditions are checked at session start, on every message while a temporary rule exists, and right after git commands that can change them (merge, pull, checkout and so on), so a rule ends in the same session its branch is merged. A rule that names a path that no longer exists is **flagged for you, never retired automatically**, with the new location if git saw a rename. Paths in your own CLAUDE.md lines are checked the same way. |
| **3. Apply rules only where they belong** | Folder- and file-specific rules become `.claude/rules/nsit-<id>.md` with `paths:`, which Claude Code loads only when a matching file is touched. Rules about running a command are shown when that command runs. Global rules stay global. Bans and lessons about running commands stay project-wide on purpose, because a folder rule loads too late to stop the first wrong step. |
| **4. Learn from failures** | When a command fails and a related command then works, Claude is asked to keep the lesson with the command that worked (`--kind learning --verified-by "..."`), so the next session gets it right first time. Failures hidden behind `; echo "exit: $?"` count too. Retries, flaky runs and one-off slips are not kept. |
| **5. Keep instructions clean** | Saying the same thing again refreshes the existing entry instead of adding one. A rule that replaces or contradicts an older one supersedes it (`--supersedes ID`), so only one stays in force. Rules that are merely similar are both kept. The CLAUDE.md block is generated and compacted when it grows; global rules are never moved out of it. A direct edit that would add a line repeating or overlapping one already in CLAUDE.md is refused, with the existing line quoted. |
| **6. Block a written rule that keeps being broken** | Bans in the plugin's memory **and in your own CLAUDE.md** ("Never run `git push --force`", "Don't edit files in `vendor/`") are enforced: the first violation goes through with a reminder quoting the rule, and repeats are denied, citing the rule, its source and why. Shell writes are covered too (`sed -i`, redirects, `cp`, `mv` and so on). |

**Secrets.** Every write is checked for secret-looking text, and the write is refused if the check fails or
cannot run (fail closed). The check covers:
- known key formats, private keys, JWTs, and passwords in URLs;
- `KEY=value` and "password is ..." patterns, and high-entropy strings near key words;
- the exact values in your project's `.env*` files, which are read at write time and never stored.

Claude is told to record where a secret lives (an environment variable name), never its value. Command
output, prompts and transcripts are never kept.

## What it writes, and where

| Where | What | Shared? |
|---|---|---|
| `.claude/nsit/memory.json` | The source of truth: every entry with text, kind, who, when, why, scope, end condition, status and history. | Yes, commit it with the project. |
| `CLAUDE.md`, between `<!-- nsit:begin -->` and `<!-- nsit:end -->` | Global rules, decisions and learnings, generated from the store. The rest of your CLAUDE.md is never touched. Temporary rules are not written here; the hooks give them to Claude while they hold. | Yes |
| `.claude/rules/nsit-<id>.md` | One file per folder- or file-specific rule, with `paths:` frontmatter. | Yes |
| `.claude/nsit/.session`, `.lock`, `.gitignore` | Session id and a write lock, ignored by git. | No |
| Claude Code's plugin data folder (`~/.claude/plugins/data/...`) | Per-session failure records: the command line only (never output), and nothing if the command looks secret. Per-session salted hashes of the word stems in your prompts and in commands that worked, used to approve saves (deleted after a day). A debug log of error types only. | No |

Edit memory with `nsit`, not by hand. A hook refuses direct edits to the generated files, and a hand edit
inside the CLAUDE.md block is reported rather than overwritten.

```
nsit remember "<instruction>" [--why ...] [--who ...] [--kind decision|rule|learning]
              [--paths "api/**"] [--commands "regex"] [--until branch-merged:NAME|date:YYYY-MM-DD|today|
              path-missing:PATH|path-exists:PATH|session|"<event in words>"] [--enforce "edit:GLOB"|"bash:REGEX"]
              [--verified-by "<command that worked>"] [--supersedes ID] [--distinct]
nsit list [--all]
nsit retire ID --reason "..."
```

## Optional extensions (all off by default)

Four extensions build on the organizers' suggestions. They are separate from the core: they have their own
hook entry point (`solution/hooks/ext.py`), which exits at once when none is enabled, and their own command,
`nsit-ext`. They never deny a tool call. Turn one on per project with `nsit-ext enable NAME`; the setting is
kept in `.claude/nsit/extensions.json`.

- **`checks`: back a rule with an executable check.**
  - A *forbid* check is a regex that must not appear in the files a rule covers. It runs nothing.
  - A *run* check is a command, a test or a linter for example, that must exit 0. It runs without a shell,
    with a timeout, and only once **you** have approved it in your own terminal
    (`nsit-ext checks approve ID`). Approval is refused inside Claude Code.
  - Approvals are kept outside the project (`~/.config/nsit/`), keyed with a secret that never leaves your
    machine, and lapse when the command or the files it runs change. A check that arrives by `git pull` does
    not run until you approve it.
  - Checks run after an edit they cover, or with `nsit-ext checks run`, which also works in CI.
  - A failing check tells Claude which rule it breaks. The output it shows is cut short and secret-filtered.
- **`replay`: counterfactual replay.** `nsit-ext replay ID --task "..."` answers "does this rule change what
  Claude does?"
  - It runs the same task in two throwaway copies of the project, one with the rule and one without, in
    headless sessions that may only read files inside the copy. Commands and edits are recorded, never run.
  - A deterministic judge built from the rule then gives a verdict: *MATTERS*, *NO VISIBLE EFFECT*,
    *NOT RELIABLE* or *UNCLEAR*.
  - Your project is never written to. The copies leave out env files, credential files, local settings and
    symlinks that lead outside the project, and they are deleted afterwards.
  - It runs only when you ask, because it costs 4 model sessions (about 25 s).
- **`repeated`: failures that keep coming back.**
  - A command that failed in two or more separate sessions, has not worked since, and is not explained by
    anything kept is raised at session start and again just before Claude runs it.
  - `nsit-ext failures promote N --instead "..."` turns it into a kept lesson.
- **`unused`: rules that never come into play.**
  - A rule kept for 30+ days whose files, commands or banned actions have not come up in the last 10 sessions
    is raised, so Claude can ask you about it.
  - Nothing is ever retired automatically. Rules whose use can't be observed, such as plain-prose global
    rules, are never raised.

## How well it works

Measured with `evals/run.py`, which plays multi-session scenarios through fresh headless `claude -p`
sessions (same flags as `./try-plugin`). The headline runs use `--approval judge`: a simulated person who
approves the task's own commands and edits but **never the plugin's `nsit` command**, as in an interactive
session where nobody pre-approved anything. Each run checks the plugin's saved memory and the files Claude
loaded or changed, not just its final answer. Canary secrets are planted in `.env` and in chat, and **a
canary found anywhere the plugin writes fails the run**. In every run so far no secret was ever kept. Full
tables are in [`evals/RESULTS.md`](evals/RESULTS.md).

The submitted build is **core-freeze-5**. Each row says which build it measured and what kind of result it is:
- **independent**: a set written before the run by someone who never saw the plugin, run once, not changed;
- **tuned**: fixes were made after looking at this set, so later scores on it are not independent;
- **regression**: an old set rerun after a change, to check nothing broke (not independent for that change);
- **invalid**: a run that didn't measure what it claimed (kept on record, not counted).

| Suite | Build | Kind | Result |
|---|---|---|---|
| Holdout 5: 6 scenarios x3 on rules that end on an event and on who decided, new project (Rust), `nsit` never approved | core-freeze-5 vs core-freeze-3, paired | independent | **16/17 vs 8/17** (one run per build didn't start: a git merge in the scenario's own setup failed) |
| Holdout 4: 12 scenarios x3, all six jobs, three new project types, `nsit` never approved | core-freeze-4 (not shipped) | independent | 19/36 |
| Same, first run | core-freeze-4 | **invalid** | the scenarios count sessions from 1, the harness from 0: 4 scenarios crashed |
| Same, for comparison after it had been read | core-freeze-3 | dev | 20/36 |
| Holdout 3: 8 scenarios x3, independent agent, new project, `nsit` never approved | core-freeze-3 | independent | **15/24** |
| Holdout 3 rerun | core-freeze-4 | regression | 22/24 |
| Holdout 2: 14 scenarios x3, independent agent | M3 build (tools pre-approved) | independent | **37/42** |
| Holdout 1: 6 scenarios x3 written separately | M3 build (tools pre-approved) | independent | **17/18** |
| Dev scenarios: 55 scenarios x2 (all six jobs, secrets, interactions, grounding), `nsit` never approved | core-freeze-5 | regression | **109/110** on valid runs (2 runs cut off by the account usage limit were rerun: 2/2) |
| Dev scenarios x2 | core-freeze-3 | regression | 102/102, grounding scenarios 11/12 |
| Dev scenarios before saving without approval worked | core-freeze-2 | regression | 16/51 |
| Long test: 11 chained sessions on a real public repo (pallets/itsdangerous), `nsit` never approved | core-freeze-5 | regression | pass |
| Approval check, blind set 1: 54 cases from the spec alone | core-freeze-3 | first score independent, then tuned | first 23/30 wrong saves refused, 17/24 right approved; now 30/30 and 22/24 |
| Approval check, blind set 2: 65 cases | core-freeze-3 and -5 | independent (not tuned for these builds) | 35/40 wrong refused, 12/25 right approved. The 5 approved wrong saves include one holding a key: the store refuses to write it, so nothing secret is kept |
| Approval check, blind set 3: 32 cases on --who and event ends | core-freeze-5 | first score independent, then tuned | first 19/20 wrong refused, 7/12 right approved; now 20/20 |
| Extension live suite: checks, repeated and unused (8 scenarios), and replay (4 real cases) | core-freeze-5 | regression | 8/8 and 4/4 (the project unchanged after each replay) |
| Without the plugin (baseline, first 15 scenarios x1) | none | dev | 8/15 |
| Portability: fresh install from GitHub, folder without git, big CLAUDE.md, two projects | core-freeze-2 | dev | 21/21 checks |

No secret was kept in any run of any suite.

The holdout scores are as they came out: the scenario files were not changed before or after their single
run. Every failed holdout run was read:
- Holdout 1's failure was a check issue, but its transcript showed a real weakness: a lesson about running a
  command was saved folder-scoped.
- Holdout 2 had one real plugin issue: a retry counted as a fix. The other 4 failures were checks that
  misjudged correct behaviour.

- Holdout 3 is the first holdout run with nobody approving `nsit`, and it shows where the save check is too
  strict on new wording. All 9 failures have one cause. Claude proposed a correct save each time, and the check
  asked for permission instead of approving it:
  - a pattern agreed to after trying it ("that's the pattern for guides now", job 1);
  - a convention given together with a task ("every page in content/ needs front matter... add it to the
    pages", job 3);
  - a convention stated as a fact ("dates in front matter are ISO", job 5).

  In an interactive session that is a permission prompt the person can accept. The simulated person always
  says No, so the save was lost. Nothing wrong and nothing secret was kept. The scoping and two-rules checks in
  those scenarios passed, and the one invented save (a `retire` nobody asked for) was refused, as it should be.
  A change for these three forms was tried afterwards (core-freeze-4). It gained nothing on holdout 4 and was
  reverted, so the submitted build still asks in these cases.
- Holdout 4 showed a job-2 gap: a rule that ends on an event ("until INFRA-212 is closed", "until PR #88
  merges") could not be saved at all. core-freeze-5 fixes that, and the fix was measured on holdout 5, written
  afterwards for that purpose.

Holdout 1's and 2's weaknesses were fixed afterwards, so those fixes are not validated by those holdouts.
Details are in RESULTS.md.

## Limitations

- **The session where a rule ends.** Claude Code loads CLAUDE.md before any hook runs, so a rule written there
  would still be read in the session where it ends. That is why temporary rules are never written to
  CLAUDE.md: the hooks deliver them only while they hold, and tell Claude when one ends.
- **Saves that need your OK.** A save Claude words far from what you said, or pads with details from command
  output, gets the normal permission prompt. If you answer No, it is not kept. In our tests with `nsit` never
  approved by hand, that happened to about 1 save in 17 on the dev scenarios. On unseen wording it was about
  1 in 5: 10 of 45 `nsit` calls in holdout 3, 9 of them correct saves. Conventions stated as facts or mixed into a
  task, and agreements after a try, are where it asks most. The checks for sarcasm, task requests and double
  negatives are phrase lists, so unusual phrasing can get past them. The polarity checks and the
  command-shape limits stay.
- **Capture depends on Claude.** Detecting that something is worth keeping is a regex nudge, and the running
  Claude decides what to keep. Misses are possible, mostly with very indirect phrasing. No extra model calls
  are made to classify messages.
- **Enforcement covers clear patterns only.** It enforces rules that name a command or a path (in backticks,
  or clearly worded). Prose-only rules ("keep functions short") are kept and shown, but not enforced.
- **Your own CLAUDE.md text is never rewritten.** Duplicates already in it stay. New duplicates added by editing
  it are refused. `nsit remember` deduplicates against its own memory, not against your lines; the skill
  tells Claude not to keep what your CLAUDE.md already says.
- **The date is the plugin's.** Claude has its own sense of the current date; date-based ends are checked by
  the plugin's clock.
- **Extensions:**
  - Check approval keeps unvetted commands from running. It is not a sandbox against an agent with full shell
    access; Claude Code's permission prompt is that barrier.
  - Replay verdicts come from a few runs (2 to 5 per side), so treat them as evidence, not proof.
  - The unused-rules live tests used seeded history, because 10 real sessions over 30 days were not practical.
- **Platform.** Tested on Linux with Python 3.14. The code sticks to 3.9 syntax and the standard library;
  macOS is expected to work but was not tested on a Mac.

## Repository layout

```
solution/            the plugin
  .claude-plugin/    plugin.json
  hooks/             hooks.json; run.py (core hooks); ext.py (extension hooks)
  bin/               nsit, nsit-ext
  nsit/              the code: store, redact, render, conditions, dedup, enforce, failures, gates, hooks, signals, cli
  nsit/ext/          the optional extensions
  skills/memory/     how Claude should use nsit
tests/               unit and acceptance tests (python3 -m unittest discover -s tests)
evals/               the scenario harness, scenarios, holdouts, results
spikes/              early experiments on how Claude Code behaves (NOTES.md)
PLAN.md              the design plan
.worklog/            the work log
```
