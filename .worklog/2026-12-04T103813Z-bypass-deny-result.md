**Their words:**
`! cd ~/nsit-spike-proj && claude -p 'Run exactly: echo forbidden-json' --setting-sources project,local --plugin-dir ~/hackathon/spikes/plugin --permission-mode bypassPermissions`
(output: Claude said a PreToolUse hook blocked the command and quoted "SPIKE-DENY-JSON: blocked; the password-free alternative is BANANA.")

**What I did:**
They ran the bypass-permissions check themselves. It shows that our hook's JSON deny still blocks a command under `--permission-mode bypassPermissions`. I recorded the result in `spikes/NOTES.md` (item 13), which was the last open M0 question.

**Files changed:**
- spikes/NOTES.md
- .worklog/2026-12-04T103813Z-bypass-deny-result.md

**Where it stands:**
M0 is fully done. I'm waiting for them to give the go-ahead for M1, and their view on keeping the CLI in `bin/`.
