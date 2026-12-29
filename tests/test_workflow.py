import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOCK = ".agent-dev-workflow.lock.json"
SETTINGS = ".claude/settings.json"
PLANNER = ".claude/agents/planner.md"
PROJECT_CONTEXT = "CLAUDE_PROJECT.md"
PROJECT_IMPORT = "@CLAUDE_PROJECT.md"


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.source = base / "workflow"
        shutil.copytree(ROOT, self.source, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        self.project = base / "project with spaces"
        self.project.mkdir()

    def run_deploy(self, command="install", *args, success=True):
        result = subprocess.run(
            [str(self.source / f"{command}.sh"), str(self.project), *args],
            text=True, capture_output=True, cwd=self.project,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def write(self, path, content):
        file = self.project / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    def tree(self):
        return {str(p.relative_to(self.project)): p.read_bytes()
                for p in self.project.rglob("*") if p.is_file() and not p.is_symlink()}

    def test_dry_run_and_idempotent_install(self):
        self.run_deploy("install", "--dry-run")
        self.assertEqual(self.tree(), {})
        self.run_deploy()
        first = self.tree()
        self.assertEqual(len(list((self.project / ".claude/agents").glob("*.md"))), 13)
        self.assertTrue(os.access(self.project / "scripts/new-task.sh", os.X_OK))
        self.assertEqual(json.loads((self.project / LOCK).read_text())["version"],
                         (self.source / "VERSION").read_text().strip())
        self.assertIn("agent_tasks/**/audit/", (self.project / ".gitignore").read_text())
        self.assertEqual((self.project / PROJECT_CONTEXT).read_bytes(),
                         (self.source / "templates" / PROJECT_CONTEXT).read_bytes())
        self.assertIn(PROJECT_IMPORT, (self.project / "CLAUDE.md").read_text().splitlines())
        self.assertNotIn(PROJECT_CONTEXT, json.loads((self.project / LOCK).read_text())["files"])
        self.assertIn("Already up to date", self.run_deploy().stdout)
        self.assertEqual(self.tree(), first)

    def test_preserve_project_configuration(self):
        local_hook = {"matcher": "Write", "hooks": [{"type": "command", "command": "echo local"}]}
        local_settings = {"permissions": {"deny": ["Read(.env)"]},
                          "hooks": {"PostToolUse": [local_hook]}, "model": "sonnet"}
        self.write(SETTINGS, json.dumps(local_settings))
        self.write("CLAUDE.md", "My project\n")
        self.write(".gitignore", "dist/\n")
        self.write(".claude/rules/project.md", "Local rules")
        self.write("agent_tasks/local/STATUS.md", "Local task")
        self.run_deploy()
        merged = json.loads((self.project / SETTINGS).read_text())
        self.assertEqual(merged["permissions"], local_settings["permissions"])
        self.assertEqual(merged["model"], "sonnet")
        self.assertIn(local_hook, merged["hooks"]["PostToolUse"])
        self.assertEqual((self.project / "CLAUDE.md").read_text(), "My project\n\n" + PROJECT_IMPORT + "\n")
        self.assertTrue((self.project / ".gitignore").read_text().startswith("dist/\n"))
        self.assertEqual((self.project / ".claude/rules/project.md").read_text(), "Local rules")
        self.assertEqual((self.project / "agent_tasks/local/STATUS.md").read_text(), "Local task")

    def test_project_context_never_overwritten(self):
        self.write(PROJECT_CONTEXT, "# local project information\n")
        context = self.project / PROJECT_CONTEXT
        before = context.read_bytes()
        mtime = context.stat().st_mtime_ns
        self.run_deploy()
        self.assertEqual(context.read_bytes(), before)
        (self.source / "templates" / PROJECT_CONTEXT).write_text("# Changed template")
        self.run_deploy("update")
        self.assertEqual(context.read_bytes(), before)
        self.assertEqual(context.stat().st_mtime_ns, mtime)
        self.assertIn(PROJECT_IMPORT, (self.project / "CLAUDE.md").read_text().splitlines())

    def test_empty_project_context_preserved(self):
        self.write(PROJECT_CONTEXT, "")
        self.run_deploy()
        self.assertEqual((self.project / PROJECT_CONTEXT).read_bytes(), b"")

    def test_existing_import_variants_preserved(self):
        for content in ("@CLAUDE_PROJECT.md\n", "See @./CLAUDE_PROJECT.md for details.\n"):
            with self.subTest(content=content):
                self.write("CLAUDE.md", content)
                self.run_deploy()
                self.assertEqual((self.project / "CLAUDE.md").read_text(), content)

    def test_literal_import_examples_not_treated_as_import(self):
        content = "# project\n\n`@CLAUDE_PROJECT.md`\n\n```md\n@CLAUDE_PROJECT.md\n```\n<!-- @CLAUDE_PROJECT.md -->\n"
        self.write("CLAUDE.md", content)
        self.run_deploy()
        expected = content + "\n" + PROJECT_IMPORT + "\n"
        self.assertEqual((self.project / "CLAUDE.md").read_text(), expected)
        self.run_deploy("update")
        self.assertEqual((self.project / "CLAUDE.md").read_text(), expected)

    def test_legacy_install_update_creates_context_and_adds_import(self):
        self.run_deploy()
        (self.project / PROJECT_CONTEXT).unlink()
        path = self.project / "CLAUDE.md"
        existing = "# existing project instructions\r\nLast line".encode()
        path.write_bytes(existing)
        before = self.tree()
        self.run_deploy("update", "--dry-run")
        self.assertEqual(self.tree(), before)
        self.run_deploy("update")
        self.assertEqual(path.read_bytes(), existing + b"\r\n\r\n@CLAUDE_PROJECT.md\r\n")
        self.assertEqual((self.project / PROJECT_CONTEXT).read_bytes(),
                         (self.source / "templates" / PROJECT_CONTEXT).read_bytes())
        self.run_deploy("update")
        self.assertEqual(path.read_bytes().count(b"@CLAUDE_PROJECT.md"), 1)

    def test_unclosed_fence_does_not_write(self):
        self.write("CLAUDE.md", "```md\n@CLAUDE_PROJECT.md\n")
        before = self.tree()
        self.run_deploy(success=False)
        self.assertEqual(self.tree(), before)

    def test_context_symlink_does_not_write(self):
        outside = Path(self.temp.name) / "outside.md"
        outside.write_text("Keep this")
        (self.project / PROJECT_CONTEXT).symlink_to(outside)
        self.run_deploy(success=False)
        self.assertEqual(outside.read_text(), "Keep this")
        self.assertFalse((self.project / "CLAUDE.md").exists())

    def test_conflicting_install_does_not_write(self):
        self.write(PLANNER, "# local agent")
        before = self.tree()
        result = self.run_deploy(success=False)
        self.assertIn(PLANNER, result.stderr)
        self.assertEqual(self.tree(), before)

    def test_update_from_another_version_and_remove_old_file(self):
        self.run_deploy()
        self.write("CLAUDE.md", "# customized")
        (self.source / PLANNER).write_text("updated planner")
        initial_version = (self.source / "VERSION").read_text().strip()
        next_version = f"{int(initial_version.split('.')[0]) + 1}.0.0"
        (self.source / "VERSION").write_text(next_version + "\n")
        manifest = self.source / "managed-files.json"
        entries = json.loads(manifest.read_text())
        removed = ".claude/agents/document-writer.md"
        entries.remove(removed)
        manifest.write_text(json.dumps(entries))
        before = self.tree()
        self.run_deploy("update", "--dry-run")
        self.assertEqual(self.tree(), before)
        self.run_deploy("update")
        self.assertEqual((self.project / PLANNER).read_text(), "updated planner")
        self.assertEqual((self.project / "CLAUDE.md").read_text(), "# customized\n\n" + PROJECT_IMPORT + "\n")
        self.assertFalse((self.project / removed).exists())
        self.assertEqual(json.loads((self.project / LOCK).read_text())["version"], next_version)

    def test_update_conflict_no_partial_changes(self):
        self.run_deploy()
        self.write(PLANNER, "locally edited")
        (self.source / ".claude/agents/code-reviewer.md").write_text("new review agent")
        before = self.tree()
        self.run_deploy("update", success=False)
        self.assertEqual(self.tree(), before)

    def test_update_deleted_file_conflicts(self):
        self.run_deploy()
        (self.project / PLANNER).unlink()
        before = self.tree()
        self.run_deploy("update", success=False)
        self.assertEqual(self.tree(), before)

    def test_update_replaces_only_managed_hooks(self):
        self.run_deploy()
        settings_path = self.project / SETTINGS
        settings = json.loads(settings_path.read_text())
        unrelated = {"hooks": [{"type": "command", "command": "echo custom"}]}
        settings["hooks"]["SessionStart"].append(unrelated)
        settings_path.write_text(json.dumps(settings))
        source_settings = self.source / SETTINGS
        new = json.loads(source_settings.read_text())
        del new["hooks"]["TaskCompleted"]
        new["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] = 5
        source_settings.write_text(json.dumps(new))
        self.run_deploy("update")
        actual = json.loads(settings_path.read_text())["hooks"]
        self.assertIn(unrelated, actual["SessionStart"])
        self.assertEqual(len(actual["SessionStart"]), 2)
        self.assertNotIn("TaskCompleted", actual)
        self.assertIn(new["hooks"]["SessionStart"][0], actual["SessionStart"])

    def test_changed_audit_hook_conflicts(self):
        self.run_deploy()
        settings_path = self.project / SETTINGS
        settings = json.loads(settings_path.read_text())
        settings["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] = 5
        settings_path.write_text(json.dumps(settings))
        before = self.tree()
        self.run_deploy("update", success=False)
        self.assertEqual(self.tree(), before)

    def test_invalid_json_never_overwritten(self):
        self.write(SETTINGS, '{"invalid":')
        before = self.tree()
        self.run_deploy(success=False)
        self.assertEqual(self.tree(), before)

    def test_symlink_rejected(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (self.project / ".claude").symlink_to(outside, target_is_directory=True)
        self.run_deploy(success=False)
        self.assertEqual(list(outside.iterdir()), [])

    def test_update_without_install_rejected(self):
        self.run_deploy("update", success=False)
        self.assertEqual(self.tree(), {})

    def test_task_scripts_and_audit(self):
        self.run_deploy()
        subprocess.run([str(self.project / "scripts/new-task.sh"), "sample"], check=True)
        tasks = list((self.project / "agent_tasks").glob("*_sample"))
        self.assertEqual(len(tasks), 1)
        task = tasks[0]
        self.assertTrue((task / "0000-requirements-definition.md").exists())
        env = os.environ.copy()
        env["CLAUDE_PROJECT_DIR"] = str(self.project)
        env.pop("AGENT_DEV_WORKFLOW_LOG_PROMPTS", None)
        event = {"session_id": "test-session", "hook_event_name": "UserPromptSubmit",
                 "prompt": "work on " + task.name + " secret data"}
        def log_event():
            subprocess.run(["python3", str(self.project / ".claude/hooks/audit.py")],
                           input=json.dumps(event), text=True, env=env, check=True)
        log_event()
        log = task / "audit/events.jsonl"
        record = json.loads(log.read_text())
        self.assertEqual(record["task"], task.name)
        self.assertNotIn("prompt", record)
        env["AGENT_DEV_WORKFLOW_LOG_PROMPTS"] = "1"
        log_event()
        self.assertEqual(json.loads(log.read_text().splitlines()[-1])["prompt"], event["prompt"])
        status = task / "STATUS.md"
        status.write_text(status.read_text().replace("not_started", "done"))
        subprocess.run([str(self.project / "scripts/archive_task.sh"), "-n"], check=True)
        self.assertTrue(task.exists())
        subprocess.run([str(self.project / "scripts/archive_task.sh")], check=True)
        self.assertFalse(task.exists())
        self.assertTrue((self.project / "agent_tasks/_archive" / task.name / "STATUS.md").exists())

    def test_existing_identical_hook_and_agent_adopted(self):
        self.write(SETTINGS, (self.source / SETTINGS).read_text())
        self.write(PLANNER, (self.source / PLANNER).read_text())
        self.run_deploy()
        settings = json.loads((self.project / SETTINGS).read_text())
        self.assertEqual(settings, json.loads((self.source / SETTINGS).read_text()))


if __name__ == "__main__":
    unittest.main()
