import ast
import dataclasses
import os
import pathlib
import re
import subprocess
import sys
import unittest

from live_rec_pi import config

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "live_rec_pi"


class PackageTest(unittest.TestCase):
    def test_help_runs(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        result = subprocess.run([sys.executable, "-m", "live_rec_pi", "--help"],
                                cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--config", result.stdout)

    def test_only_storage_starts_external_programs(self):
        for path in PACKAGE.glob("*.py"):
            if path.name == "storage.py":  # lsblk, mount, umount
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                elif isinstance(node, ast.Attribute) and node.attr in ("system", "popen", "execv", "execvp", "spawnv"):
                    self.fail(f"{path.name} calls os.{node.attr}")
                else:
                    continue
                self.assertNotIn("subprocess", names, path.name)

    def test_readme_documents_every_key(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for field in dataclasses.fields(config.Config):
            self.assertIn(f"`{field.name}`", readme)

    def test_installer_downloads_only_over_https(self):
        script = (ROOT / "install.sh").read_text(encoding="utf-8")
        urls = re.findall(r"[a-z]+://", script)
        self.assertTrue(urls)
        self.assertEqual(set(urls), {"https://"})
        self.assertIn("--proto '=https'", script)  # redirects can't downgrade either

    def test_default_config_file_matches_defaults(self):
        self.assertEqual(config.load(ROOT / "config.default.toml"), config.Config())


if __name__ == "__main__":
    unittest.main()
