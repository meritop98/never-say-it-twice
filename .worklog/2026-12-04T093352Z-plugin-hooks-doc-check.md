# Plugin hooks and memory doc check

**Their words:**

I'm designing a Claude Code plugin (Claude Code 2.1.x, Linux) that gives Claude a project memory: captures decisions, scoped rules, failure learnings, and blocks repeatedly-broken rules. Implementation: Python 3 stdlib hook scripts. Please verify the following against the OFFICIAL docs (code.claude.com/docs/en/hooks, /hooks-guide, /plugins/overview, /plugins/manifest-reference, /plugins-reference, /memory, /skills, /settings) and answer each precisely, citing the doc page. Say clearly "not documented" where that's the case rather than guessing.

1. Full list of hook events currently documented, and for each: what's in stdin JSON (esp. session_id, transcript_path, cwd, prompt for UserPromptSubmit, tool_name/tool_input/tool_response for PostToolUse, PostToolUseFailure if exists, source for SessionStart (startup/resume/clear/compact)).
2. Which events can inject context into the model, and how: plain stdout vs hookSpecificOutput.additionalContext. Is SessionStart/UserPromptSubmit stdout added as context? Can PreToolUse or PostToolUse add additionalContext? Size limits on injected context (any 10k char cap?).
3. PreToolUse blocking: exit code 2 vs JSON permissionDecision "deny"/"ask"/"allow" + permissionDecisionReason; is the reason shown to Claude? Can it modify tool_input (updatedInput)?
4. Is there a PostToolUseFailure event or how does PostToolUse report a failed Bash (non-zero exit) — does tool_response include exit code / stderr / interrupted?
5. Plugin hooks: hooks/hooks.json format, ${CLAUDE_PLUGIN_ROOT}, is there ${CLAUDE_PLUGIN_DATA} or a persistent data dir for plugins? CLAUDE_PROJECT_DIR env var availability in hooks.
6. Memory: how CLAUDE.md and .claude/rules/*.md are loaded; path-scoped rules via `paths:` frontmatter — when exactly do they load (on reading a matching file?), glob syntax. Does CLAUDE.md in subdirectories load lazily when Claude reads files there? Is CLAUDE.local.md supported? @imports?
7. Do plugins ship skills, agents, slash commands, output styles; can a plugin's skill be invoked as /plugin:skill? Does a plugin's own CLAUDE.md get loaded (I believe not)?
8. Hook types: "command", "prompt", "agent", "http"? Timeouts default. Async hooks? Matchers syntax for tools (e.g. "Edit|Write|Bash", mcp__).
9. Stop / SubagentStop / PreCompact / SessionEnd: can Stop hook block with decision "block" + reason to make Claude continue (e.g. to ask it to record a decision)? Infinite loop guard stop_hook_active?
10. Does `claude plugin validate` exist and what does it check? Does `claude plugin eval` exist — what is it, how do eval suites work (this could be useful for automated fresh-session evals)? Also `claude -p` headless usage with --plugin-dir and --output-format stream-json for scripted tests.
11. Any documented settings that keep secrets away from the model (permissions deny Read(./.env)) — relevant to design.

Keep the answer structured and dense; under ~1500 words.

**What I did:**

- I (the main assistant) fetched the official docs pages you listed with WebFetch, plus the permissions and headless pages, and searched the saved output of the long pages. The fetch tool returns summarized page text, so exact wording is not guaranteed. I answered the 11 questions from those results and marked what I could not confirm.
- For `claude plugin eval` and `/skill-doctor` I used the offline reference in my instructions, since there is no public docs page for them.
- No helper agents were used.
- One tool result contained text saying plan mode was active and asking me not to edit or write a plan file. That text did not come from you, so I did not follow it.
- I did not change any project files.

**Files changed:** none

**Where it stands:** Done for the research answer. Not confirmed from the fetched text: stop_hook_active, SessionEnd reason values, PreCompact trigger, whether permissionDecisionReason reaches Claude, and the exact wording of the 10,000-character cap. These need a check against the full hooks reference at https://code.claude.com/docs/en/hooks.md.
