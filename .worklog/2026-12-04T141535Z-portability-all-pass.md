**Their words:**
(no new message; the portability run finished)

**What I did:**
- On the copy installed from the local marketplace (newest commit), the portability checks: 21/21 pass. That covers the empty folder without git, the big CLAUDE.md (121 ms hook), two projects, and no Bash permission.
- Noted that the "plugin data is per project" line is informational only (it always passes). Non-sharing is shown by the checks on project B.
- I'm waiting on the regression run (50 × 3) and the long test.

**Files changed:** none

**Where it stands:** not finished. Waiting on regression and long. Then the new holdouts run once.
