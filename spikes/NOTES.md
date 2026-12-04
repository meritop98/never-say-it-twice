# M0 spike results (2026-12-04)

Setup: `spikes/plugin` logs every hook payload and answers with marker strings. It ran headless with the try-plugin flags
(`--setting-sources project,local --plugin-dir …`, auto memory off), `--output-format stream-json --verbose`,
Claude Code 2.1.336, model claude-opus-5-5.

| # | Question | Result |
|---|---|---|
| 1 | Is the plugin's `bin/` on PATH in the Bash tool? | **Yes.** `spike-bin` ran by its bare name. `claude plugin validate` warns: "claude.ai refuses a plugin with files in its bin/ folder, though Claude Code loads it." |
| 2 | Plugin env vars inside Bash-tool commands? | **No.** `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA` and `CLAUDE_PROJECT_DIR` were all unset. The CLI must find the project from cwd or git. |
| 3 | Env vars in hooks | All set. `CLAUDE_PLUGIN_DATA` = `~/.claude/plugins/data/<plugin>-inline` for `--plugin-dir`. It is keyed by install source, so don't rely on it across install methods. |
| 4 | A non-zero Bash exit → PostToolUseFailure? | **Yes.** `error` = `"Exit code 2\n<stderr>"`, `is_interrupt: false`. PostToolUse does **not** fire for it. A successful Bash `tool_response` has `stdout`, `stderr`, `interrupted`, `isImage`, `noOutputExpected`, with no exit code. |
| 5 | Does Claude see the deny reason? | **Yes, both ways.** JSON `permissionDecision: deny` shows as `PreToolUse:Bash hook error: <reason>`, which is clean. Exit 2 also shows the script path and "This hook comes from the … plugin". **Use JSON deny.** |
| 6 | additionalContext from UserPromptSubmit / PreToolUse / PostToolUse / PostToolUseFailure | **All reach Claude** as system messages. PreToolUse context shows up *after* the tool result, not before the call. |
| 7 | SessionStart plain stdout | **Reaches Claude.** It also appears in the stream as `hook_response`, which is useful for eval assertions. |
| 8 | `paths:` rules under try-plugin | **Work.** Nothing loaded on reading `web/app.js`. Reading `api/handler.py` loaded `.claude/rules/api.md` as a system reminder after the Read result. |
| 9 | InstructionsLoaded payload | `file_path`, `memory_type: "Project"`, `load_reason` (`session_start` / `path_glob_match`), `globs`, `trigger_file_path`. **A deterministic eval signal for "the rule loaded only where it belongs".** |
| 10 | **Projects under `/tmp` load no CLAUDE.md** | In a project under the session scratchpad (`/tmp/...`), neither CLAUDE.md nor rules loaded, even with no flags at all. The same project copied under `$HOME` loaded both. **Eval fixtures must live outside `/tmp`.** Not investigated further. |
| 11 | Rename lookup from an old path | `git log --follow -- <old>` shows only the delete, so **it can't find the new path.** `git log -M --diff-filter=R -- <old>` with a pathspec finds nothing either. **What works:** a rename scan of the whole log, `git log -M --diff-filter=R --format= --name-status` filtered by the old path (bound it with `-n`/`--since`), which gave `R100 old new`. For uncommitted moves, use a **temporary index**: copy `.git/index`, `GIT_INDEX_FILE=tmp git add -A`, `git diff --cached -M --name-status HEAD`. That gave `R086 old new` and left the real index untouched. `git add -N` also works but changes the user's index, so it is rejected. |
| 12 | `claude plugin validate` | Passes with warnings: no author, the `bin/` warning, no LICENSE (directory profile only). |
| 13 | Hook deny under `--permission-mode bypassPermissions` | **The deny holds.** The person ran it by hand (the auto-mode classifier blocked it for Claude). The command didn't run, Claude quoted the JSON reason, and it didn't try to work around the block. |
| 14 | Python 3.9 | No 3.9 interpreter or Docker available locally. Fallback: `ast.parse(src, feature_version=(3, 9))` grammar check, plus avoiding newer stdlib APIs. |

Side effect: a headless `claude -p` test run inside this repo followed its CLAUDE.md and wrote
`.worklog/2026-12-04T102448Z-claude-md-context-check.md`. Lesson: never run headless tests in this repo.
