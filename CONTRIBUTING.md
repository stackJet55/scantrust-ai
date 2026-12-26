# Contributing

Run git fetch origin, switch to main and git pull --ff-only. Create task/P1-01-description (substitute issue ID). Keep one task per PR. Commit small coherent changes with descriptive conventional messages. Run backend checks before pushing your task branch.

PRs explain behavior, requirement IDs, tests and unresolved decisions. Request a review from the area owner; shared contracts need all affected owners. CI must pass before merge. CODEOWNERS.example is inactive until real usernames and ownership are reviewed.

Resolve conflicts by merging updated origin/main into your task branch, reviewing each conflict with its owner, and rerunning checks. Never discard another member's changes or force-push shared history. Coordinate shared-schema edits before starting. Use placeholders in examples; never commit credentials. Issues are prepared in docs/github-issues.md and are not automatically published.
