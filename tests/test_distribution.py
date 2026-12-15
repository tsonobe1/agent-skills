import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1]


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pstack-distribution-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "source"
        (self.root / "scripts").mkdir(parents=True)
        for name in ("sync-live.sh", "sync-live.py"):
            source = SOURCE / "scripts" / name
            if source.exists():
                shutil.copy2(source, self.root / "scripts" / name)
        shutil.copytree(SOURCE / "runtime-templates", self.root / "runtime-templates")
        self.vendor = self.root / "vendor/pstack"
        for name in ("poteto-mode", "tdd"):
            path = self.vendor / "skills" / name / "SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\nname: " + name + "\ndescription: Example\ndisable-model-invocation: true\n---\n\n# Example\n")
        self.worker = self.vendor / "skills/poteto-mode/worker.md"
        self.worker.write_text("Delegate work with the caller's contract.\n")
        (self.vendor / "LICENSE").write_text("MIT fixture\n")
        self.write_manifest()
        local = self.root / "skills/local-check"
        local.mkdir(parents=True)
        (local / "SKILL.md").write_text("---\nname: local-check\ndescription: Local\n---\n")
        self.homes = {host: Path(self.temp.name) / host for host in ("codex", "claude", "grok")}
        self.env = dict(os.environ, **{host.upper() + "_HOME": str(home) for host, home in self.homes.items()})

    def write_manifest(self):
        files = {str(p.relative_to(self.vendor)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.vendor.rglob("*") if p.is_file()}
        (self.root / "pstack-source.json").write_text(json.dumps({"files": files}))

    def sync(self, *args):
        return subprocess.run(["bash", str(self.root / "scripts/sync-live.sh"), *args],
                              cwd=self.root, env=self.env, capture_output=True, text=True, timeout=20)

    def test_each_host_receives_pstack_and_local_skills(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        for host, home in self.homes.items():
            skill = home / "skills/poteto-mode"
            self.assertTrue(skill.is_symlink(), host)
            self.assertIn("runtime.md", (skill / "SKILL.md").read_text())
            self.assertIn(host, (skill.resolve().parents[1] / "runtime.md").read_text().lower())
            self.assertTrue((home / "skills/local-check/SKILL.md").exists())
            self.assertTrue((skill / "../../LICENSE").is_file())

    def test_codex_rules_survive_resync_only_on_the_intended_skills(self):
        leaf = self.vendor / "skills/principle-prove-it-works"
        leaf.mkdir()
        (leaf / "SKILL.md").write_text("# Prove It Works\n")
        self.write_manifest()
        for _ in range(2):
            result = self.sync()
            self.assertEqual(result.returncode, 0, result.stderr)
        for host, home in self.homes.items():
            for name in ("poteto-mode", "principle-prove-it-works", "tdd"):
                text = (home / "skills" / name / "SKILL.md").read_text()
                for target in ("poteto-mode", "principle-prove-it-works"):
                    rule = self.root / "runtime-templates/codex" / (target + ".md")
                    expected = int(host == "codex" and rule.stem == name)
                    self.assertEqual(text.count(rule.read_text().strip()), expected, (host, name, rule))

    def test_worker_receives_the_runtime_contract(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        for home in self.homes.values():
            worker = home / "skills/poteto-mode/worker.md"
            self.assertIn("runtime.md", worker.read_text())

    def test_matt_and_pstack_tdd_are_published_under_distinct_names(self):
        matt = self.root / "skills/matt-tdd"
        matt.mkdir()
        (matt / "SKILL.md").write_text("---\nname: matt-tdd\ndescription: Matt TDD\n---\n")
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        for home in self.homes.values():
            self.assertIn("name: matt-tdd", (home / "skills/matt-tdd/SKILL.md").read_text())
            self.assertIn("name: tdd", (home / "skills/tdd/SKILL.md").read_text())
            self.assertTrue((home / "skills/matt-tdd").samefile(matt))

    def test_invalid_managed_name_cannot_escape_the_skills_directory(self):
        home = self.homes["codex"]
        (home / "skills").mkdir(parents=True)
        outside = home / "personal.txt"
        outside.write_text("keep")
        (home / "skills/.agent-skills-managed").write_text("../personal.txt\n")
        result = self.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(outside.read_text(), "keep")

    def test_removed_managed_link_does_not_delete_its_source(self):
        old = self.root / "archive/mattpocock/skills/ask-matt"
        old.mkdir(parents=True)
        for home in self.homes.values():
            target = home / "skills"
            target.mkdir(parents=True)
            (target / "ask-matt").symlink_to(old, target_is_directory=True)
            (target / ".agent-skills-managed").write_text("ask-matt\n")
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        for home in self.homes.values():
            self.assertFalse((home / "skills/ask-matt").is_symlink())
        self.assertTrue(old.is_dir())

    def test_an_unowned_collision_preserves_all_runtime_targets(self):
        target = self.homes["grok"] / "skills/tdd"
        target.mkdir(parents=True)
        (target / "personal.txt").write_text("keep")
        result = self.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((target / "personal.txt").read_text(), "keep")
        self.assertFalse((self.homes["codex"] / "skills/poteto-mode").exists())

    def test_a_retired_name_with_unowned_content_is_preserved(self):
        target = self.homes["codex"] / "skills/ask-matt"
        target.mkdir(parents=True)
        (target / "personal.txt").write_text("keep")
        (target.parent / ".agent-skills-managed").write_text("ask-matt\n")
        result = self.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((target / "personal.txt").read_text(), "keep")

    def test_modified_upstream_is_rejected_before_publication(self):
        self.worker.write_text("unrecorded change\n")
        result = self.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.homes["codex"] / "skills/poteto-mode").exists())

    def test_check_reports_changes_without_publishing(self):
        result = self.sync("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(home.exists() for home in self.homes.values()))

    def test_check_after_install_preserves_the_installed_runtime(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        runtimes = [home / "skills/poteto-mode/../../runtime.md" for home in self.homes.values()]
        before = [path.read_bytes() for path in runtimes]
        common = self.root / "runtime-templates/common.md"
        common.write_text(common.read_text() + "\nChanged runtime contract.\n")

        result = self.sync("--check")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([path.read_bytes() for path in runtimes], before)
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(all(b"Changed runtime contract." in path.read_bytes() for path in runtimes))

    def test_rejected_publish_preserves_the_installed_runtime(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        runtimes = [home / "skills/poteto-mode/../../runtime.md" for home in self.homes.values()]
        before = [path.read_bytes() for path in runtimes]
        common = self.root / "runtime-templates/common.md"
        common.write_text(common.read_text() + "\nChanged runtime contract.\n")
        local = self.root / "skills/new-check"
        local.mkdir()
        (local / "SKILL.md").write_text("---\nname: new-check\ndescription: Local\n---\n")
        collision = self.homes["grok"] / "skills/new-check"
        collision.mkdir()
        (collision / "personal.txt").write_text("keep")

        result = self.sync()

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([path.read_bytes() for path in runtimes], before)
        self.assertEqual((collision / "personal.txt").read_text(), "keep")

    def test_check_validates_templates_without_changing_the_installed_runtime(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        runtimes = [home / "skills/poteto-mode/../../runtime.md" for home in self.homes.values()]
        before = [path.read_bytes() for path in runtimes]
        common = self.root / "runtime-templates/common.md"
        common.write_text(common.read_text() + "\nChanged runtime contract.\n")
        (self.root / "runtime-templates/grok.md").unlink()

        result = self.sync("--check")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([path.read_bytes() for path in runtimes], before)

    def test_generated_runtime_files_are_readable(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        for host in self.homes:
            runtime = self.root / ".generated/pstack" / host / "runtime.md"
            self.assertEqual(runtime.stat().st_mode & 0o777, 0o644, host)

    def test_bundled_entrypoints_start_without_permission_errors(self):
        for skill in ("statechart", "poteto-mode", "show-me-your-work"):
            shutil.copytree(SOURCE / "vendor/pstack/skills" / skill / "scripts",
                            self.vendor / "skills" / skill / "scripts")
            entry = self.vendor / "skills" / skill / "SKILL.md"
            if not entry.exists():
                entry.write_text("---\nname: " + skill + "\ndescription: Example\n---\n")
        self.write_manifest()
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        directory = self.homes["codex"] / "skills"
        log = Path(self.temp.name) / "decisions.tsv"
        result = subprocess.run([str(directory / "show-me-your-work/scripts/log.sh"),
                                 str(log), "fix", "preserve runtime", "dry run", "regression", "pass"],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("\tfix\tpreserve runtime\tdry run\tregression\tpass\n", log.read_text())
        result = subprocess.run([str(directory / "statechart/scripts/statechart")],
                                capture_output=True, text=True, timeout=20)
        self.assertIn(result.returncode, (2, 127), result.stderr)
        self.assertIn("statechart", result.stderr)
        empty_bin = Path(self.temp.name) / "empty-bin"
        empty_bin.mkdir()
        result = subprocess.run([str(directory / "poteto-mode/scripts/watch-pr/watch-pr"), "--help"],
                                env=dict(self.env, PATH=str(empty_bin)),
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 127, result.stderr)
        self.assertIn("bun", result.stderr)

    def test_repeat_publication_keeps_unmanaged_skills(self):
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        personal = self.homes["codex"] / "skills/personal"
        personal.mkdir()
        (personal / "note").write_text("keep")
        result = self.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((personal / "note").read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
