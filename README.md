# agent-team

A Claude Code plugin. Run `team` inside any project: a lead agent starts in tmux, you talk only to the lead, and it spawns one executor teammate per task (each in its own tmux pane, git worktree and branch).

## Use

```bash
cd ~/Desktop/src/<project>
team
```

`team` starts (or attaches to) a tmux session named `team-<project>` and runs `claude --dangerously-skip-permissions --plugin-dir <this repo> --agent agent-team:lead` in the current directory. Inside tmux it just starts Claude. The lead session runs with permission prompts skipped.

The lead:
1. reads the project's rules (`AGENTS.md`, `CLAUDE.md`, `README.md`, `CONTRIBUTING.md`, anything they link) and tells you which apply;
2. plans one task per executor and waits for your OK;
3. spawns `agent-team:executor` teammates (max 15), each with a self-contained brief, its own worktree `../<project>-wt/<task>` and branch (it reuses a clean local copy of a repo instead of cloning again, and asks you first if the copy has uncommitted changes);
4. relays blocked questions between executors and you; each executor runs its own closed loop (implement, test, the project's required review until clean, fix findings, delivery steps such as the MR), then reports;
5. integrates in its own worktree (never in your checkout) and reports honestly, then shuts teammates down and cleans up worktrees once you confirm.

## Layout

```
.claude-plugin/plugin.json   plugin manifest (name: agent-team)
agents/lead.md               the lead's playbook
agents/executor.md           the executor's rules and report format
bin/team                     launcher (symlink it onto PATH)
```

Nothing is added to the target project. It loads its own CLAUDE.md, settings, MCP and skills because Claude starts there.

## Setup (once)

1. tmux installed.
2. `~/.claude/settings.json`:
   ```json
   { "env": { "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1" }, "teammateMode": "tmux" }
   ```
3. `ln -s "$PWD/bin/team" ~/.local/bin/team` (with `~/.local/bin` on PATH).

## Known limits

- Agent teams are experimental and use many tokens; keep teams to 3-15 executors.
- `/resume` and `/rewind` do not restore teammates.
- Teammate permission prompts appear in the lead session.
- A worktree has the committed rules files but not untracked or local settings (`settings.local.json`).
- Orphaned tmux session: `tmux ls`, then `tmux kill-session -t <name>`.

## Tested

Spike on a fake repo with three independent bugs: lead found the rules in README, asked before spawning, three executors fixed one bug each in their own worktrees, executor-to-lead question worked, integration in a separate worktree, main untouched. Not yet tried on a real project.
