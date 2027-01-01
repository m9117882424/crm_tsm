"""Black-box tests on disposable copies, including failure paths. No Git or service calls."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

DEV = Path("docs/05-development")
LOCK = DEV / "freshness.lock.json"


class Handbook(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        records = json.loads(LOCK.read_text(encoding="utf-8"))
        paths = {Path(p) for r in records.values() for p in r["files"]}
        paths.update(DEV.glob("*.py"))
        paths.update([LOCK, Path("README.md")])
        for p in paths:
            self.assertFalse(p.is_absolute() or ".." in p.parts or p.is_symlink())
            (self.root / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, self.root / p)

    def run_check(self, *args, error=None, script="freshness.py"):
        result = subprocess.run([sys.executable, "-B", str(DEV / script), *args],
                                cwd=self.root, text=True, capture_output=True, timeout=30)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0 if error is None else 1, output)
        if error:
            self.assertIn(error, output)
        return output

    def edit(self, file, old, new):
        path = self.root / file
        content = path.read_text(encoding="utf-8")
        self.assertIn(old, content)
        path.write_text(content.replace(old, new, 1), encoding="utf-8")

    def test_baseline_and_render_are_stable(self):
        self.run_check()
        before = (self.root / LOCK).read_bytes()
        self.run_check("--render")
        self.assertEqual(before, (self.root / LOCK).read_bytes())
        self.run_check()

    def test_each_generated_section_is_enforced(self):
        for area in ("03-api", "04-operations", "06-user-guides"):
            with self.subTest(area=area):
                file = f"docs/{area}/README.md"
                self.edit(file, "facts:start -->", "facts:start -->\nStale")
                self.run_check(error=file)
                self.run_check("--render")
                self.run_check()

    def test_invalid_markers_fail_closed(self):
        self.edit("docs/03-api/README.md", "facts:end", "facts:bad")
        self.run_check("--render", error="boundaries")

    def test_review_is_explicit_and_scoped(self):
        for area in ("04-operations", "06-user-guides"):
            self.edit(f"docs/{area}/README.md", "# ", "# Updated ")
        self.run_check("--render")
        output = self.run_check(error="ops: review")
        self.assertIn("guides: review", output)
        self.run_check("--review", "ops", "--note", "OK", error="specific review")
        self.run_check("--review", "ops", "--note", "Checked the heading and release instructions")
        self.run_check(error="guides: review")
        self.run_check("--review", "guides", "--note", "Checked the heading and user steps")
        self.run_check()

    def test_missing_lock(self):
        (self.root / LOCK).unlink()
        self.run_check(error="api: review")

    def test_non_generated_source_change(self):
        path = "portal/telegram.py"
        with (self.root / path).open("a") as stream:
            stream.write("\n# source change\n")
        self.run_check(error=path)

    def test_api_path_change(self):
        self.edit("portal/app.py", '@app.get("/files")', '@app.get("/documents")')
        self.run_check(error="GET /files")

    def test_guide_change(self):
        self.edit("portal/templates/tasks.html", "<button>", "<button>New ")
        self.run_check(error="06-user-guides")
        self.run_check("--render")
        self.run_check(error="guides: review")

    def test_ops_change(self):
        self.edit("portal/reports.py", "time(6, 15)", "time(7, 30)")
        self.run_check(error="DEFAULT_SEND_AT")

    def test_second_route_source(self):
        self.edit("portal/contact.py", '"/contact-center/webhook"', '"/new-webhook"')
        self.run_check(error="03-api")

    def test_duplicate_route(self):
        self.edit("portal/app.py", '@app.get("/tasks")', '@app.get("/works")')
        self.run_check(error="duplicate")

    def test_structural_failure(self):
        (self.root / "README.md").write_text("[bad](missing.md)\n")
        self.run_check("--checkout", script="check_docs.py", error="missing local target missing.md")


if __name__ == "__main__":
    unittest.main()
