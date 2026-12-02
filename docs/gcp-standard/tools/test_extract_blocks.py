"""Tests for extract_blocks.py. Standard library only.

    python -m unittest discover -s docs/gcp-standard/tools -v
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import extract_blocks

TOOL = Path(extract_blocks.__file__).resolve()
REAL_DOCS = TOOL.parent.parent


def block(path: str, body: str, ticks: int = 3) -> str:
    fence = "`" * ticks
    return f"**File: `{path}`**\n\n{fence}python\n{body}\n{fence}\n"


class ExtractTests(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        self.docs = base / "docs"
        self.docs.mkdir()
        self.target = base / "target"
        self.target.mkdir()

    def doc(self, name: str, text: str) -> None:
        (self.docs / name).write_bytes(text.encode("utf-8"))

    def run_tool(self, *extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = extract_blocks.main(["--docs", str(self.docs), "--target", str(self.target), *extra])
        return code, out.getvalue(), err.getvalue()

    def written(self) -> list[str]:
        files = (path for path in self.target.rglob("*") if path.is_file())
        return sorted(path.relative_to(self.target).as_posix() for path in files)

    def test_a_block_becomes_a_file_with_lf_endings_and_one_final_newline(self):
        self.doc("01.md", "# Title\n\nProse.\n\n" + block("midtier/app/main.py", "print(1)\n\nprint(2)"))
        code, out, err = self.run_tool()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.target / "midtier/app/main.py").read_bytes(), b"print(1)\n\nprint(2)\n")
        self.assertRegex(out, r"created +midtier/app/main\.py")
        self.assertIn("Created 1, overwrote 0, skipped 0; 0 unchanged.", out)

    def test_a_document_with_crlf_endings_gives_lf_files(self):
        self.doc("01.md", block("a.txt", "one\ntwo").replace("\n", "\r\n"))
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual((self.target / "a.txt").read_bytes(), b"one\ntwo\n")

    def test_a_byte_order_mark_at_the_start_of_a_document_is_ignored(self):
        (self.docs / "01.md").write_bytes(b"\xef\xbb\xbf" + block("a.txt", "x").encode("utf-8"))
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.written(), ["a.txt"])

    def test_one_marker_can_name_several_identical_files(self):
        self.doc(
            "01.md",
            "**Files (identical content): `a/__init__.py`, `b/c/__init__.py`**\n\n"
            "```python\n# package marker\n```\n",
        )
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.written(), ["a/__init__.py", "b/c/__init__.py"])
        self.assertEqual((self.target / "b/c/__init__.py").read_bytes(), b"# package marker\n")

    def test_an_empty_block_gives_an_empty_file(self):
        self.doc("01.md", "**File: `empty.txt`**\n\n```text\n```\n")
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual((self.target / "empty.txt").read_bytes(), b"")

    def test_a_longer_fence_can_hold_a_shorter_one(self):
        inner = "```python\nprint(1)\n```"
        self.doc("01.md", block("example.md", inner, ticks=4))
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual((self.target / "example.md").read_bytes(), (inner + "\n").encode())

    def test_a_closing_fence_may_be_longer_than_the_opening_one(self):
        self.doc("01.md", "**File: `a.txt`**\n\n```text\nline\n````\n")
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual((self.target / "a.txt").read_bytes(), b"line\n")

    def test_examples_prose_and_markers_inside_examples_are_ignored(self):
        self.doc(
            "01.md",
            "Prose that mentions **File: `inline.txt`** in the middle of a line.\n\n"
            "```bash\nnpm install\n```\n\n"
            "   ```bash\n   indented example\n   ```\n\n"
            "````markdown\n**File: `example.txt`**\n\n```text\nnot a file\n```\n````\n\n"
            + block("real.txt", "yes"),
        )
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.written(), ["real.txt"])

    def test_only_markdown_files_directly_in_the_folder_are_read(self):
        self.doc("01.md", block("a.txt", "x"))
        self.doc("notes.txt", block("b.txt", "x"))
        (self.docs / "tools").mkdir()
        (self.docs / "tools" / "02.md").write_bytes(block("c.txt", "x").encode())
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.written(), ["a.txt"])

    def test_unsafe_paths_are_refused_and_nothing_is_written(self):
        unsafe = [
            "../outside.txt",
            "/etc/passwd",
            "C:/Windows/x.txt",
            "a\\b.txt",
            "a/../b.txt",
            "a/./b.txt",
            "a//b.txt",
            "a/",
            ".git/config",
            "a/.GIT/hooks/pre-commit",
            "a/b:stream",
            "a/b*.txt",
        ]
        for path in unsafe:
            with self.subTest(path):
                self.doc("01.md", block("fine.txt", "ok") + "\n" + block(path, "bad"))
                code, _, err = self.run_tool()
                self.assertEqual(code, 2)
                self.assertIn(repr(path), err)
                self.assertEqual(self.written(), [])

    def test_a_marker_that_cannot_be_honoured_is_an_error(self):
        cases = {
            "no fence": "**File: `a.txt`**\n\nSome prose.\n",
            "marker at the end of the document": "**File: `a.txt`**",
            "block never closed": "**File: `a.txt`**\n\n```text\nnever closed\n",
            "example never closed": "```bash\nnever closed\n",
            "shorter closing fence": "**File: `a.txt`**\n\n````text\nx\n```\n",
            "path without backticks": "**File: a.txt**\n\n```text\nx\n```\n",
            "plural without the words": "**Files: `a.txt`, `b.txt`**\n\n```text\nx\n```\n",
            "singular with two paths": "**File: `a.txt`, `b.txt`**\n\n```text\nx\n```\n",
            "indented marker": "   **File: `a.txt`**\n\n```text\nx\n```\n",
            "text after the marker": "**File: `a.txt`** is generated\n\n```text\nx\n```\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.doc("01.md", block("fine.txt", "ok") + "\n" + text)
                code, _, err = self.run_tool()
                self.assertEqual(code, 2)
                self.assertIn("01.md:", err)
                self.assertEqual(self.written(), [])

    def test_two_blocks_for_one_path_are_an_error(self):
        self.doc("01.md", block("a.txt", "one"))
        self.doc("02.md", block("A.TXT", "two"))  # one file on Windows and macOS
        code, _, err = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIn("defined twice: 01.md:1 and 02.md:1", err)
        self.assertEqual(self.written(), [])

    def test_a_path_cannot_be_a_file_and_a_folder(self):
        self.doc("01.md", block("a", "file") + "\n" + block("a/b.txt", "inside"))
        code, _, err = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIn("needs it as a folder", err)
        self.assertEqual(self.written(), [])

    def test_documents_without_file_blocks_are_an_error(self):
        self.doc("01.md", "# Nothing here\n\n```bash\nls\n```\n")
        code, _, err = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIn("no file blocks", err)

    def test_a_missing_documents_folder_is_an_error(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = extract_blocks.main(["--docs", str(self.docs / "missing"), "--target", str(self.target)])
        self.assertEqual(code, 2)
        self.assertIn("is not a directory", err.getvalue())

    def test_a_file_in_the_way_stops_everything_unless_you_choose(self):
        self.doc("01.md", block("keep.txt", "new") + "\n" + block("fresh.txt", "fresh"))
        (self.target / "keep.txt").write_bytes(b"mine\n")
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("exists with other content: keep.txt", err)
        self.assertEqual(self.written(), ["keep.txt"])
        self.assertEqual((self.target / "keep.txt").read_bytes(), b"mine\n")

    def test_skip_existing_keeps_your_files_and_writes_the_rest(self):
        self.doc("01.md", block("keep.txt", "new") + "\n" + block("fresh.txt", "fresh"))
        (self.target / "keep.txt").write_bytes(b"mine\n")
        code, out, err = self.run_tool("--skip-existing")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.target / "keep.txt").read_bytes(), b"mine\n")
        self.assertEqual((self.target / "fresh.txt").read_bytes(), b"fresh\n")
        self.assertRegex(out, r"skipped +keep\.txt")

    def test_force_replaces_your_files(self):
        self.doc("01.md", block("replace.txt", "new"))
        (self.target / "replace.txt").write_bytes(b"mine\n")
        code, out, err = self.run_tool("--force")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.target / "replace.txt").read_bytes(), b"new\n")
        self.assertRegex(out, r"overwritten +replace\.txt")

    def test_files_that_already_match_are_left_alone_even_with_crlf_endings(self):
        self.doc("01.md", block("a.txt", "same"))
        (self.target / "a.txt").write_bytes(b"same\r\n")
        code, out, err = self.run_tool()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.target / "a.txt").read_bytes(), b"same\r\n")
        self.assertRegex(out, r"unchanged +a\.txt")
        self.assertIn("1 unchanged.", out)

    def test_running_twice_changes_nothing_the_second_time(self):
        self.doc("01.md", block("a.txt", "x") + "\n" + block("b/c.txt", "y"))
        self.assertEqual(self.run_tool()[0], 0)
        code, out, err = self.run_tool()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Created 0, overwrote 0, skipped 0; 2 unchanged.", out)

    def test_a_dry_run_writes_nothing_and_finds_the_same_problems(self):
        self.doc("01.md", block("a.txt", "x") + "\n" + block("b.txt", "y"))
        (self.target / "b.txt").write_bytes(b"mine\n")
        code, _, err = self.run_tool("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("exists with other content: b.txt", err)
        self.assertEqual(self.written(), ["b.txt"])
        (self.target / "b.txt").unlink()
        code, out, err = self.run_tool("--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.written(), [])
        self.assertRegex(out, r"would create +a\.txt")
        self.assertIn("Dry run, nothing was written: would create 2,", out)

    def test_a_folder_in_the_way_is_reported(self):
        self.doc("01.md", block("a.txt", "x"))
        (self.target / "a.txt").mkdir()
        code, _, err = self.run_tool("--force")
        self.assertEqual(code, 1)
        self.assertIn("a folder of that name exists in the target", err)

    def test_a_file_where_a_folder_is_needed_is_reported(self):
        self.doc("01.md", block("dir/a.txt", "x"))
        (self.target / "dir").write_bytes(b"i am a file\n")
        code, _, err = self.run_tool("--force")
        self.assertEqual(code, 1)
        self.assertIn("dir exists in the target and is a file", err)

    def test_a_symbolic_link_cannot_lead_out_of_the_target(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        try:
            os.symlink(outside, self.target / "linked", target_is_directory=True)
        except (OSError, NotImplementedError):
            # a Windows privilege limit, not a defect
            self.skipTest("this system does not allow symbolic links")
        self.doc("01.md", block("linked/a.txt", "x"))
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("would be written outside", err)
        self.assertEqual(list(outside.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "directory junctions exist only on Windows")
    def test_a_directory_junction_cannot_lead_out_of_the_target(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        junction = self.target / "linked"
        command = ["cmd", "/c", "mklink", "/J", str(junction), str(outside)]
        if subprocess.run(command, capture_output=True, check=False).returncode:
            self.skipTest("could not create a junction")
        self.addCleanup(os.rmdir, junction)  # removes the link, never what it points to
        self.doc("01.md", block("linked/a.txt", "x"))
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("would be written outside", err)
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_target_that_does_not_exist_yet_is_created(self):
        self.doc("01.md", block("deep/a.txt", "x"))
        fresh = self.target / "new" / "repo"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = extract_blocks.main(["--docs", str(self.docs), "--target", str(fresh)])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual((fresh / "deep" / "a.txt").read_bytes(), b"x\n")

    def test_command_line(self):
        self.doc("01.md", block("a.txt", "x"))
        base = [sys.executable, str(TOOL), "--docs", str(self.docs)]

        def run(*extra: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run([*base, *extra], capture_output=True, text=True, check=False)

        done = run("--target", str(self.target))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(self.written(), ["a.txt"])
        self.assertEqual(run().returncode, 2)
        self.assertEqual(run("--target", str(self.target), "--force", "--skip-existing").returncode, 2)


class RealDocumentTests(unittest.TestCase):
    def test_the_real_documents_extract_cleanly(self):
        blocks = extract_blocks.read_blocks(REAL_DOCS)
        paths = {item.path for item in blocks}
        self.assertGreater(len(blocks), 90)
        for expected in (
            ".gitignore",
            "scripts/rename_app.py",
            "midtier/app/main.py",
            "infra/deploy.sh",
            "backend/migrations/002_auth.sql",
        ):
            self.assertIn(expected, paths)
        for item in blocks:
            self.assertTrue(item.text == "" or item.text.endswith("\n"), item.path)
            self.assertNotIn("\r", item.text, item.path)

    def test_the_real_documents_write_a_tree_and_a_second_run_changes_nothing(self):
        target = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, target, ignore_errors=True)
        total = len(extract_blocks.read_blocks(REAL_DOCS))
        first = f"Created {total}, overwrote 0, skipped 0; 0 unchanged."
        second = f"Created 0, overwrote 0, skipped 0; {total} unchanged."
        for expected in (first, second):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = extract_blocks.main(["--docs", str(REAL_DOCS), "--target", str(target)])
            self.assertEqual((code, err.getvalue()), (0, ""))
            self.assertIn(expected, out.getvalue())
        self.assertEqual(len([path for path in target.rglob("*") if path.is_file()]), total)


if __name__ == "__main__":
    unittest.main()
