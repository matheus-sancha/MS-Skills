"""Runs scripts/validate.sh against a throwaway repo tree, one skill per case."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

VALIDATE = Path(__file__).resolve().parents[2] / "scripts" / "validate.sh"
SKILL_MD = "---\nname: demo\ndescription: A demo skill.\n---\n\nDo the thing.\n"


def run_validate(files):
    """Builds a repo with one skill, skills/engineering/demo/, holding SKILL.md
    plus `files` (paths relative to the skill folder), and runs validate.sh."""
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        (root / "scripts").mkdir()
        shutil.copy(VALIDATE, root / "scripts" / "validate.sh")
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": "x", "skills": ["./skills/engineering/demo"]})
        )
        skill = root / "skills" / "engineering" / "demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(SKILL_MD)
        for rel in files:
            path = skill / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
        return subprocess.run(
            ["bash", str(root / "scripts" / "validate.sh")],
            capture_output=True,
            text=True,
        )


class SkillLayout(unittest.TestCase):
    def assertPasses(self, files):
        result = run_validate(files)
        self.assertEqual(result.returncode, 0, result.stderr)

    def assertFails(self, files, message):
        result = run_validate(files)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stderr)

    def test_reference_files_and_python_scripts_pass(self):
        self.assertPasses(["PART.md", "scripts/parse_step.py", "scripts/nx_journal.py"])

    def test_python_bytecode_cache_is_ignored(self):
        self.assertPasses(["scripts/parse_step.py", "scripts/__pycache__/parse_step.cpython-312.pyc"])

    def test_dependency_manifest_in_scripts_fails(self):
        for manifest in ["requirements.txt", "pyproject.toml", "package.json", "setup.py"]:
            with self.subTest(manifest):
                self.assertFails(["scripts/parse_step.py", f"scripts/{manifest}"], "dependency manifest")

    def test_dependency_manifest_next_to_skill_md_fails(self):
        self.assertFails(["package.json"], "dependency manifest")

    def test_other_file_type_in_scripts_fails(self):
        for name in ["run.sh", "notes.txt", "README.md"]:
            with self.subTest(name):
                self.assertFails([f"scripts/{name}"], "not an allowed skill file")

    def test_nested_folder_in_scripts_fails(self):
        self.assertFails(["scripts/lib/util.py"], "not an allowed skill file")

    def test_python_outside_scripts_fails(self):
        self.assertFails(["parse_step.py"], "not an allowed skill file")

    def test_lowercase_reference_file_fails(self):
        self.assertFails(["notes.md"], "not an allowed skill file")

    def test_file_in_folder_without_skill_md_fails(self):
        self.assertFails(["../orphan/NOTES.md"], "not inside a skill folder")


if __name__ == "__main__":
    unittest.main()
