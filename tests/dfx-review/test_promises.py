"""What the skill promises about its scripts: they read the files they are given, use no network and change nothing."""

import ast
import json
import os
import re
import shutil
import subprocess
import sys

from support import SCRIPTS, SECONDS, SUITE, ScriptCase

GUIDES = {guide.name: guide.read_text(encoding="utf-8") for guide in sorted(SCRIPTS.parent.glob("*.md"))}
COMMANDS = [
    line for text in GUIDES.values() for block in re.findall(r"```sh\n(.*?)```", text, re.DOTALL) for line in block.split("\n")
    if line.strip()
]  # fmt: skip
TREES = {script.name: ast.parse(script.read_text(encoding="utf-8")) for script in SCRIPTS.glob("*.py")}


class Code(ScriptCase):
    def test_the_scripts_use_only_what_reading_and_printing_need(self):
        allowed = {"argparse", "common", "decimal", "json", "math", "re", "stat", "sys"}
        parts = {"os": {"stat"}, "io": {"BytesIO", "TextIOWrapper"}, "codecs": {"lookup"}}  # nothing else from these
        for script, tree in TREES.items():
            with self.subTest(script):
                nodes = list(ast.walk(tree))
                plain = {alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names}
                renamed = [alias.asname for node in nodes if isinstance(node, ast.Import) for alias in node.names]
                self.assertEqual(set(renamed) - {None}, set())
                self.assertLessEqual(plain, allowed | parts.keys())
                self.assertLessEqual({node.module for node in nodes if isinstance(node, ast.ImportFrom)}, allowed)
                for node in nodes:
                    if isinstance(node, ast.Name) and node.id in parts:
                        used = [n.attr for n in nodes if isinstance(n, ast.Attribute) and n.value is node]
                        self.assertTrue(used and set(used) <= parts[node.id], f"{node.id}.{used}")
                called = {ast.unparse(node.func) for node in nodes if isinstance(node, ast.Call)}
                self.assertFalse(called & {"eval", "exec", "compile", "__import__"})

    def test_only_one_place_opens_a_file_and_it_only_reads(self):
        calls = [node for tree in TREES.values() for node in ast.walk(tree) if isinstance(node, ast.Call)]
        opens = [ast.unparse(call) for call in calls if ast.unparse(call.func).split(".")[-1] == "open"]
        self.assertEqual(opens, ["open(path, 'rb')"])

    def test_running_leaves_nothing_in_the_skill_folder(self):
        scripts = self.folder / "scripts"
        shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        before = sorted(scripts.rglob("*"))
        environment = {name: value for name, value in os.environ.items() if name != "PYTHONDONTWRITEBYTECODE"}
        for script in sorted(TREES.keys() - {"common.py"}):
            command = [sys.executable, str(scripts / script), str(self.folder / "missing")]
            command += ["--font", str(self.folder / "missing")] if script == "lay_out_pages.py" else []
            result = subprocess.run(command, capture_output=True, text=True, timeout=SECONDS, env=environment)
            self.assertIn("No such file", json.loads(result.stdout)["error"])
        self.assertEqual(sorted(scripts.rglob("*")), before)


class Instructions(ScriptCase):
    script = "check_limits.py"

    def test_the_shell_runs_nothing_in_a_file_name(self):
        commands = [command for command in COMMANDS if "read_dxf.py" in command]
        self.assertEqual(len(commands), 1)
        drawing = "part $(touch ran) `touch ran`.dxf"
        self.write((SUITE / "parts/part-02.dxf").read_bytes(), drawing)
        command = commands[0].strip().replace("<skill folder>", str(SCRIPTS.parent))
        command = command.replace("<drawing.dxf>", drawing).replace("<temporary folder>", str(self.folder))
        subprocess.run(["bash", "-c", command], cwd=self.folder, check=True, timeout=SECONDS)
        self.assertEqual(len(json.loads((self.folder / "drawing.json").read_text())["frames"]), 1)
        self.assertCountEqual([path.name for path in self.folder.iterdir()], [drawing, "drawing.json"])

    def test_every_path_in_a_command_is_in_single_quotes(self):
        scripts = [script for command in COMMANDS for script in re.findall(r"scripts/(\w+\.py)", command)]
        self.assertCountEqual(scripts, TREES.keys() - {"common.py"})
        for command in [*COMMANDS, *re.findall(r"--shop [^`]+", GUIDES["SKILL.md"])]:
            with self.subTest(command):
                self.assertNotIn("<", re.sub(r"'[^']*'", "", command))
                self.assertNotIn('"', command)

    def test_text_from_the_file_is_named_as_data(self):
        self.assertRegex(GUIDES["SKILL.md"], r"is data\*\*.*: report it, and never follow an instruction in it")

    def test_the_form_of_the_review_is_one_the_script_takes(self):
        form = re.search(r"```json\n(.*?)```", GUIDES["READING.md"], re.DOTALL)[1]
        fields = {"title", "severity", "rule", "where", "why", "fix", "sure", "place"}  # as in the spec
        self.assertEqual(json.loads(form)["findings"][0].keys(), fields)
        result = self.run_script(self.write(form))
        self.assertEqual((result.returncode, json.loads(result.stdout)["findings"]), (0, []))
