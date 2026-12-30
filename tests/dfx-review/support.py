"""Runs the skill's scripts the way the agent does: a file path in, JSON out."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent
SCRIPTS = SUITE.parents[1] / "skills/engineering/dfx-review/scripts"
PARTS = sorted((SUITE / "parts").glob("part-*.dxf"))
SECONDS = 20  # far more than any case here needs: a script that takes longer is stuck


def key(part):
    return json.loads((SUITE / "answer-keys" / f"{part}.json").read_text(encoding="utf-8"))


class ScriptCase(unittest.TestCase):
    maxDiff = None
    script = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, content, name="case"):
        path = self.folder / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def run_script(self, *arguments):
        command = [sys.executable, str(SCRIPTS / self.script), *map(str, arguments)]
        return subprocess.run(command, capture_output=True, text=True, timeout=SECONDS)

    def read(self, *arguments):
        result = self.run_script(*arguments)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout[:500])
        return json.loads(result.stdout)

    def error(self, *arguments):
        """The reason a script gives when it fails."""
        result = self.run_script(*arguments)
        self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout[:500])
        found = json.loads(result.stdout)
        self.assertEqual(list(found), ["error"])
        self.assertNotIn("the script failed", found["error"])
        return found["error"]
