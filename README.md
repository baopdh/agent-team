# agent-team

Run `team` (Claude Code) or `team-codex` (Codex) inside any project: a lead agent starts in tmux, you talk only to the lead, and it spawns one executor per task (each in its own tmux pane or window, git worktree and branch). Both use the same playbooks.

## Use

```bash
cd ~/Desktop/src/<project>
team          # Claude Code agent teams
team-codex    # Codex
```

`team` starts (or attaches to) a tmux session named `team-<project>` and runs `claude --dangerously-skip-permissions --plugin-dir <this repo> --agent agent-team:lead` in the current directory. Inside tmux it just starts Claude. The lead session runs with permission prompts skipped.

`team-codex` starts (or attaches to) a tmux session named `team-codex-<project>`; see [How the Codex team works](#how-the-codex-team-works). Inside tmux it starts the lead in the current pane and adds the relay as a window of the current session; `team-codex --detach` always creates its own session without attaching.

The lead:
1. reads the project's rules (`AGENTS.md`, `CLAUDE.md`, `README.md`, `CONTRIBUTING.md`, anything they link) and tells you which apply;
2. plans one task per executor and waits for your OK;
3. spawns executors (max 15), each with a self-contained brief, its own worktree `../<project>-wt/<task>` and branch (it reuses a clean local copy of a repo instead of cloning again, and asks you first if the copy has uncommitted changes);
4. relays blocked questions between executors and you; each executor runs its own closed loop (implement, test, the project's required review until clean, fix findings, delivery steps such as the MR), then reports;
5. integrates in its own worktree (never in your checkout) and reports honestly; it asks you before stopping executors or removing worktrees, and finished executors keep running until you confirm.

## How the Codex team works

`bin/team-codex` runs three kinds of tmux panes in `team-codex-<project>` (or in your current session when started inside tmux):
- `lead`: Codex (`gpt-6.2-sol`, medium reasoning) in your project (`workspace-write` sandbox, asks you for approval when it needs more). This is where you talk.
- `relay` (its own window, out of the way): a small loop that does everything the agents cannot do from their sandbox. It starts executors in their worktrees, finds each one's Codex session, and delivers messages with `codex queue`. It is the only writer of the team registry.
- one labelled pane per executor, stacked vertically to the right of the lead. When there is no room for another split, the executor opens in a separate window. Each executor runs Codex (`gpt-6.2-astra`, medium reasoning) in its worktree, no sandbox and no approval prompts (`-s danger-full-access -a never`), because Codex's sandbox keeps `.git` read-only and an executor must commit. This matches the Claude version, where teammates inherit the lead's skipped permissions.

Agents talk by writing files that the relay delivers into the recipient's conversation as `[team message from <name>]`:

```bash
team-codex msg <name> "<text>" [--from <me>]   # message a team member
team-codex spawn <name> --brief-file <file>    # [--branch B] [--worktree PATH] [--repo PATH]
team-codex stop <name> [--remove-worktree]
team-codex status
```

Stopping keeps the worktree and both source branches by default. Worktree removal and each branch
deletion require their own opt-in flag. For example, after merging `team/fix-slugify` into remote `main`:

```bash
team-codex stop fix-slugify --remove-worktree \
  --delete-local-branch --delete-remote-branch --merge-target main
```

`--merge-target` is a branch name on `--remote` (default `origin`), such as `main`, rather than
`origin/main`. The remote source branch uses the executor's recorded local branch name. Either deletion
flag can be used alone. Request branch deletion only when the user has authorized it.

Before removing the worktree or deleting branches in a branch-cleanup request, the relay fetches the
target and any existing remote source branch. Both existing source tips must be reachable from that
fetched target, even when only one branch is being deleted. Squash merges and cherry-picks do not
satisfy this ancestry check. A dirty worktree, a source branch checked out elsewhere (including a stale
worktree registration), or a failed fetch refuses cleanup. If the executor worktree still exists, branch
deletion also requires `--remove-worktree`. Worktree removal uses Git's normal protection for local changes.

Local deletion compares the tip against the checked commit; remote deletion uses an explicit
`--force-with-lease` expected tip, so a concurrent push refuses deletion. The relay reports executor,
worktree, local branch, and remote branch outcomes separately. Repeat the command after partial cleanup:
already stopped executors, removed worktrees, and absent branches are accepted. New executors record
their repository location so cleanup also works after a worktree from a different `--repo` is gone.
Older registry entries without that location fall back to the lead's repository when their worktree is
missing; retain or restore repository metadata for old executors that used a different repository.

The team directory is `$TMPDIR/agent-team/<project>` (`mail/`, `requests/`, `agents.json`, prompts, and `delivered/`, `done/`, `failed/` for the record). The lead's and executors' prompts are `agents/lead.md` and `agents/executor.md` with a short Codex preamble that maps the playbook's terms to these commands. If the relay window dies, run `team-codex` again: it restarts the relay, and undelivered messages are still in `mail/`.

## Layout

```
.claude-plugin/plugin.json   plugin manifest (name: agent-team), Claude only
agents/lead.md               the lead's playbook (both providers)
agents/executor.md           the executor's rules and report format (both providers)
bin/team                     Claude launcher (symlink it onto PATH)
bin/team-codex               Codex launcher, relay and agent commands (symlink it onto PATH)
```

Nothing is added to the target project. Each agent loads the project's own rules, settings, MCP and skills because it starts there.

## Setup (once)

1. tmux installed.
2. `ln -s "$PWD/bin/team" ~/.local/bin/team` and `ln -s "$PWD/bin/team-codex" ~/.local/bin/team-codex` (with `~/.local/bin` on PATH).
3. Codex (`team-codex`): signed in, and the project trusted once (answer Codex's "Trust this folder?" the first time the lead starts there). Executor worktrees of a trusted repo need no separate trust.
4. Claude (`team`): `~/.claude/settings.json`:
   ```json
   { "env": { "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1" }, "teammateMode": "tmux" }
   ```

## Known limits

- Teams use many tokens; keep them to 3-15 executors.
- Codex executors run unsandboxed and nobody answers their approval prompts; the brief and playbook are their only bounds.
- Codex: a message sent while an agent is busy is queued and shows up after its current turn, so the prompts tell every agent to end its turn whenever it waits for someone. If an agent still sits on "Working" while waiting, press `Esc` in its pane: the turn ends and the queued message arrives.
- Codex: the team does not survive a reboot or a killed tmux session; `team-codex` then starts a fresh team (finished branches and worktrees stay).
- Claude: `/resume` and `/rewind` do not restore teammates; teammate permission prompts appear in the lead session.
- A worktree has the committed rules files but not untracked or local settings (`settings.local.json`).
- Orphaned tmux session: `tmux ls`, then `tmux kill-session -t <name>`.

## Tested

- Cleanup regression tests: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v` (temporary local repositories and bare remotes; no Codex or tmux sessions required).
- Claude: spike on a fake repo with three independent bugs: lead found the rules in README, asked before spawning, three executors fixed one bug each in their own worktrees, executor-to-lead question worked, integration in a separate worktree, main untouched.
- Codex (codex-cli 0.167.2, same fake repo): lead read the rules, showed a plan and waited for go; three executors ran at once in labelled panes beside the lead, each fixed its bug in its own worktree, committed on its own branch (with a commit identity given in the task) and reported to the lead; the lead then spawned an integration executor that merged the three branches in its own worktree and ran the full suite (3 passed); main untouched. In that run the lead stopped the executors without asking; the prompts now require the user's OK first (not yet re-run).
- Not yet tried on a real project or with an MR flow.
