import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1] / "bin" / "team-codex"
loader = importlib.machinery.SourceFileLoader("team_codex", str(CLI))
spec = importlib.util.spec_from_loader(loader.name, loader)
team_codex = importlib.util.module_from_spec(spec)
loader.exec_module(team_codex)


class StopTests(unittest.TestCase):
    def git(self, *args, repo=None, check=True):
        return subprocess.run(["git", "-C", str(repo or self.repo), *args],
                              capture_output=True, text=True, check=check).stdout.strip()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo, self.remote, self.wt = root / "repo", root / "remote.git", root / "worktree"
        self.repo.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("commit", "--allow-empty", "-m", "base")
        self.git("init", "--bare", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.git("worktree", "add", "-b", "team/task", str(self.wt))
        self.git("push", "origin", "main", "team/task")
        self.team = root / "team"
        self.team.mkdir()
        self.agent = {"cwd": str(self.wt), "branch": "team/task", "repo": str(self.repo / ".git"),
                      "state": "stopped", "pane": "%123"}
        (self.team / "agents.json").write_text(json.dumps({"lead": {"cwd": str(self.repo)},
                                                         "task": self.agent}))
        self.relay = team_codex.Relay(self.team, "unused")
        self.tmux = patch.object(team_codex, "tmux")
        self.mock_tmux = self.tmux.start()
        self.addCleanup(self.tmux.stop)

    def stop(self, **options):
        req = dict(name="task", remove_worktree=True, delete_local_branch=True,
                   delete_remote_branch=True, merge_target="main")
        req.update(options)
        return self.relay.op_stop(req)

    def local_exists(self):
        return bool(self.git("for-each-ref", "--format=%(refname)", "refs/heads/team/task"))

    def remote_exists(self):
        return bool(self.git("ls-remote", "--heads", "origin", "refs/heads/team/task"))

    def commit(self, repo):
        self.git("commit", "--allow-empty", "-m", "extra", repo=repo)

    def test_complete_cleanup_and_retry(self):
        result = self.stop()
        self.assertIn("executor: already stopped", result)
        self.assertIn("worktree: removed", result)
        self.assertIn("local branch: deleted", result)
        self.assertIn("remote branch: deleted", result)
        self.assertFalse(self.local_exists())
        self.assertFalse(self.remote_exists())
        self.assertFalse(self.wt.exists())
        result = self.stop()
        self.assertIn("worktree: already absent", result)
        self.assertEqual(result.count("branch: already absent"), 2)
        self.mock_tmux.assert_not_called()

    def test_remove_only_keeps_branches_and_saves_legacy_repo(self):
        del self.relay.agents["task"]["repo"]
        result = self.stop(delete_local_branch=False, delete_remote_branch=False)
        self.assertIn("local branch: kept", result)
        self.assertTrue(self.local_exists())
        self.assertTrue(self.remote_exists())
        self.assertIn("repo", json.loads((self.team / "agents.json").read_text())["task"])
        self.assertIn("remote branch: deleted", self.stop())

    def test_missing_worktree_directory(self):
        shutil.rmtree(self.wt)
        self.assertIn("remote branch: deleted", self.stop())

    def test_already_removed_worktree(self):
        self.git("worktree", "remove", str(self.wt))
        self.assertIn("remote branch: deleted", self.stop(remove_worktree=False))

    def test_legacy_already_removed_worktree(self):
        del self.relay.agents["task"]["repo"]
        self.git("worktree", "remove", str(self.wt))
        self.assertIn("remote branch: deleted", self.stop())

    def test_saved_repo_survives_missing_worktree_and_unrelated_lead(self):
        self.git("worktree", "remove", str(self.wt))
        self.relay.agents["lead"]["cwd"] = str(self.repo.parent / "unrelated-project")
        self.assertIn("remote branch: deleted", self.stop())

    def test_executor_stop_failure_blocks_cleanup(self):
        self.relay.agents["task"]["state"] = "running"
        self.mock_tmux.return_value = subprocess.CompletedProcess([], 1, "", "permission denied")
        result = self.stop()
        self.assertIn("executor: failed:", result)
        self.assertEqual(result.count("blocked: executor stop failed"), 3)
        self.assertTrue(self.wt.exists())

    def test_running_executor_is_stopped_and_saved_before_cleanup(self):
        self.relay.agents["task"]["state"] = "running"
        self.mock_tmux.return_value = subprocess.CompletedProcess([], 0, "%123\n", "")
        self.assertIn("executor: stopped", self.stop())
        self.mock_tmux.assert_any_call("kill-pane", "-t", "%123")
        self.assertEqual(json.loads((self.team / "agents.json").read_text())["task"]["state"], "stopped")

    def test_missing_executor_pane_does_not_block_cleanup(self):
        self.relay.agents["task"]["state"] = "running"
        self.mock_tmux.return_value = subprocess.CompletedProcess([], 0, "%999\n", "")
        self.assertIn("remote branch: deleted", self.stop())
        self.assertEqual(self.mock_tmux.call_count, 1)

    def test_worktree_removal_failure_blocks_branches(self):
        self.git("worktree", "lock", str(self.wt))
        result = self.stop()
        self.assertIn("worktree: failed:", result)
        self.assertEqual(result.count("blocked: worktree removal failed"), 2)
        self.assertTrue(self.local_exists())
        self.assertTrue(self.remote_exists())

    def test_alternate_remote(self):
        self.git("remote", "rename", "origin", "upstream")
        self.assertIn("remote branch: deleted", self.stop(remote="upstream"))

    def test_dirty_worktree_blocks_all_cleanup(self):
        (self.wt / "untracked").write_text("keep me")
        result = self.stop()
        self.assertEqual(result.count("refused: executor worktree is dirty"), 3)
        self.assertTrue(self.local_exists())
        self.assertTrue(self.remote_exists())
        self.assertTrue(self.wt.exists())

    def test_unmerged_local_blocks_remote_only(self):
        self.commit(self.wt)
        result = self.stop(delete_local_branch=False)
        self.assertIn("local source branch has commits not in fetched", result)
        self.assertTrue(self.wt.exists())
        self.assertTrue(self.remote_exists())

    def test_unmerged_remote_blocks_local_only(self):
        base = self.git("rev-parse", "HEAD", repo=self.wt)
        self.commit(self.wt)
        self.git("push", "origin", "team/task")
        self.git("reset", "--hard", base, repo=self.wt)
        result = self.stop(delete_remote_branch=False)
        self.assertIn("remote source branch has commits not in fetched", result)
        self.assertTrue(self.local_exists())

    def test_fetches_new_target(self):
        self.commit(self.wt)
        self.git("push", "origin", "team/task:main")
        # Local main is behind; only the fetched remote target contains the source tip.
        self.assertIn("remote branch: deleted", self.stop())

    def test_local_target_ahead_of_remote_is_insufficient(self):
        self.commit(self.wt)
        self.git("merge", "--ff-only", "team/task")
        self.assertIn("local source branch has commits not in fetched", self.stop())

    def test_branch_checked_out_elsewhere(self):
        self.git("worktree", "remove", str(self.wt))
        other = self.repo.parent / "other"
        self.git("worktree", "add", str(other), "team/task")
        self.assertIn("source branch is checked out elsewhere", self.stop())
        self.assertTrue(self.local_exists())
        self.assertTrue(self.remote_exists())

    def test_worktree_kept_blocks_branch_deletion(self):
        self.assertIn("source branch is checked out; use --remove-worktree", self.stop(remove_worktree=False))

    def test_each_branch_flag_is_independent(self):
        result = self.stop(delete_remote_branch=False)
        self.assertIn("local branch: deleted", result)
        self.assertTrue(self.remote_exists())
        self.assertIn("remote branch: deleted", self.stop(delete_local_branch=False))

    def test_remote_only_keeps_local_branch(self):
        self.assertIn("remote branch: deleted", self.stop(delete_local_branch=False))
        self.assertTrue(self.local_exists())

    def test_missing_target_and_source_equals_target(self):
        self.assertIn("requires --merge-target", self.stop(merge_target=None))
        self.assertIn("source branch is the merge target", self.stop(merge_target="team/task"))

    def test_failed_fetch_refuses_cleanup(self):
        self.assertIn("refused:", self.stop(merge_target="missing"))
        self.assertTrue(self.wt.exists())
        self.assertTrue(self.local_exists())
        self.assertTrue(self.remote_exists())

    def test_remote_race_refuses_then_retry_checks_new_tip(self):
        original_git = self.relay.git
        new_tip = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "racing push")
        self.git("push", "origin", f"{new_tip}:refs/heads/race-object")

        def racing_git(*args):
            if "push" in args:
                self.git("update-ref", "refs/heads/team/task", new_tip, repo=self.remote)
            return original_git(*args)

        with patch.object(self.relay, "git", side_effect=racing_git):
            result = self.stop()
        self.assertIn("local branch: deleted", result)
        self.assertIn("remote branch: failed:", result)
        self.assertIn("stale info", result)
        self.assertTrue(self.remote_exists())
        self.assertIn("remote source branch has commits not in fetched", self.stop())

    def test_local_race_refuses_but_reports_remote_success(self):
        original_git = self.relay.git
        new_tip = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "racing commit")

        def racing_git(*args):
            if "update-ref" in args:
                self.git("update-ref", "refs/heads/team/task", new_tip)
            return original_git(*args)

        with patch.object(self.relay, "git", side_effect=racing_git):
            result = self.stop()
        self.assertIn("local branch: failed:", result)
        self.assertIn("remote branch: deleted", result)
        self.assertEqual(self.git("rev-parse", "team/task"), new_tip)

    def test_cli_flags_are_queued(self):
        subprocess.run([str(CLI), "--team", str(self.team), "stop", "task", "--remove-worktree",
                        "--delete-local-branch", "--delete-remote-branch", "--merge-target", "main",
                        "--remote", "upstream"], check=True, capture_output=True)
        req = json.loads(next((self.team / "requests").glob("*.json")).read_text())
        self.assertTrue(req["delete_local_branch"])
        self.assertTrue(req["delete_remote_branch"])
        self.assertEqual(req["remote"], "upstream")
        self.assertEqual(req["merge_target"], "main")


if __name__ == "__main__":
    unittest.main()
