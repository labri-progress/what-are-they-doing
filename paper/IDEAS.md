# Research ideas

Ideas raised while writing the paper, each a candidate study of its own. One idea per section: what we saw, the
question, and the data that would answer it.

## In-repository issue trackers

**Seen.** steveyegge, ruvnet and Dicklesworthstone commit agent-maintained state into their repositories:
in-repository issue trackers (Beads' `.beads/`), agent memory, agent instructions. For steveyegge these files are
15.4% of file changes and 51.7% of churn (paper, RQ3, "agents maintaining their own state").

**Question.** Coding agents moved the issue tracker from the forge (GitHub Issues, Jira) into the repository, as
files that agents read and write. How do these trackers work: who opens, triages and closes issues (developer or
agent), how long issues live, how they link to commits, and what this does to the forge's issue tracker of the same
project?

**Data.** The `.beads/` and similar files in the cohort's repositories, their Git history, and the forge issues of
the same repositories (`script/github-sourcing/export-issues-prs.py` already exports issues and PRs).

## Agent state files as an attribution signal

**Seen.** `agent-mining` matches harness instruction files (`CLAUDE.md`, `.claude/`, `.cursor/`) and Cline's
`memory-bank/`, but no issue-tracker state such as `.beads/`.

**Question.** How many of the 75,610 commits without a harness signal touch agent state files, and how precise is
such a file as a signal?

**Data.** The per-commit file lists in `data/commits/`.

## Commit-message format as an attribution signal

**Seen.** 9% of Claude Code commits carry no Conventional Commit label, against 87% for the GitHub Copilot coding
agent (paper, RQ2, task-harness coupling).

**Question.** Does a classifier on message format (prefix, length, body structure, trailers) attribute unattributed
commits to a harness, validated on the developers who confirmed their harness?

**Data.** Commit messages of attributed commits as labels; the developer comments as ground truth for steipete
(Codex) and teamchong (Claude Code with attribution off).

## Sessions of agents, not of developers

**Seen.** Dicklesworthstone has sessions of up to 62.5 hours under a 30-minute inactivity threshold, with a median
of 24 seconds between commits (paper, RQ1).

**Question.** What segmentation recovers the developer's working sessions when agents commit on their own: commit
bursts per repository, harness session identifiers (`Amp-Thread-ID`, `Agent-Logs-Url`), or public interaction logs?

**Data.** Commit timestamps per repository; session-identifying trailers; the interaction logs some developers
publish.
