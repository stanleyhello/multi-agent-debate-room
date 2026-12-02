"""Write the files that the documents of docs/gcp-standard/ define into a repository.

Each code block that follows a marker line is one file. The marker is a line of its own, starting in the
first column:

    **File: `midtier/app/main.py`**

    ```python
    ...the content...
    ```

A block that several files share (only the empty package markers do) names all of them in one marker:

    **Files (identical content): `a/__init__.py`, `b/__init__.py`**

Code blocks without a marker are examples. They are ignored, and so is anything inside them, even a
marker-like line.

    python docs/gcp-standard/tools/extract_blocks.py --target . --dry-run
    python docs/gcp-standard/tools/extract_blocks.py --target .

Files are written as UTF-8 with LF line endings. Nothing is written if any problem is found. A file that
exists with other content is a problem unless you choose: --skip-existing keeps it, --force replaces it.
A file that already has the same content (ignoring CRLF) is left alone.

Exit status: 0 done; 1 something in the target is in the way, or a file could not be written; 2 a document
or an argument is wrong. Standard library only.
"""

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MARKER = re.compile(r"^\*\*(?:File: (`[^`]+`)|Files \(identical content\): (`[^`]+`(?:, `[^`]+`)*))\*\*\s*$")
LOOSE_MARKER = re.compile(r"^\s*\*\*Files?\s*[(:]")
PATH_IN_MARKER = re.compile(r"`([^`]+)`")
MARKED_FENCE = re.compile(r"^(`{3,})[^`]*$")
OPENING_FENCE = re.compile(r"^\s*(`{3,})[^`]*$")
CLOSING_FENCE = re.compile(r"^\s*(`{3,})\s*$")
UNSAFE_CHARACTERS = re.compile(r'[\x00-\x1f\\:*?"<>|]')

DONE = {"create": "created", "overwrite": "overwritten", "unchanged": "unchanged", "skip": "skipped"}
WOULD = {
    "create": "would create",
    "overwrite": "would overwrite",
    "unchanged": "unchanged",
    "skip": "would skip",
}


class ExtractError(Exception):
    """Something that stops the run. status is the exit status."""

    def __init__(self, message: str, status: int = 2) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Block:
    path: str
    text: str
    source: str  # document name and line of the marker


@dataclass(frozen=True)
class Step:
    path: str
    dest: Path
    text: str
    action: str  # create, overwrite, unchanged, skip or conflict


def closing_fence(lines: list[str], start: int, length: int) -> int | None:
    """The line that closes the fence opened at `start` (only backticks, at least as many), or None."""
    for index in range(start + 1, len(lines)):
        closer = CLOSING_FENCE.match(lines[index])
        if closer and len(closer.group(1)) >= length:
            return index
    return None


def parse(text: str, name: str) -> list[Block]:
    """The file blocks of one document."""
    lines = text.split("\n")
    blocks: list[Block] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        marker = MARKER.match(line)
        if marker:
            paths = PATH_IN_MARKER.findall(marker.group(1) or marker.group(2))
            first = index + 1
            while first < len(lines) and not lines[first].strip():
                first += 1
            fence = MARKED_FENCE.match(lines[first]) if first < len(lines) else None
            if fence is None:
                raise ExtractError(f"{name}:{index + 1}: the file marker is not followed by a code fence")
            last = closing_fence(lines, first, len(fence.group(1)))
            if last is None:
                raise ExtractError(f"{name}:{first + 1}: the code fence is never closed")
            content = "".join(f"{row}\n" for row in lines[first + 1 : last])
            blocks.extend(Block(path, content, f"{name}:{index + 1}") for path in paths)
            index = last + 1
            continue
        opener = OPENING_FENCE.match(line)
        if opener:
            last = closing_fence(lines, index, len(opener.group(1)))
            if last is None:
                raise ExtractError(f"{name}:{index + 1}: the code fence is never closed")
            index = last + 1
            continue
        if LOOSE_MARKER.match(line):
            raise ExtractError(
                f"{name}:{index + 1}: this line starts like a file marker but is not one. A marker is a line "
                "of its own, in the first column, exactly **File: `path`** or "
                "**Files (identical content): `a`, `b`**; reword the line if it is prose"
            )
        index += 1
    return blocks


def check_path(path: str, source: str) -> None:
    parts = path.split("/")
    if UNSAFE_CHARACTERS.search(path):
        reason = "contains a backslash, a colon or another character that a path here may not have"
    elif path.startswith("/"):
        reason = "is absolute"
    elif any(part in ("", ".", "..") for part in parts):
        reason = "has an empty, '.' or '..' segment"
    elif any(part.casefold() == ".git" for part in parts):
        reason = "is inside .git"
    else:
        return
    raise ExtractError(f"{source}: the path {path!r} {reason}")


def check_blocks(blocks: list[Block]) -> None:
    """Every path is safe and defined once, and no path is both a file and a folder."""
    seen: dict[str, Block] = {}
    for block in blocks:
        check_path(block.path, block.source)
        key = block.path.casefold()  # two names that differ only in case are one file on Windows and macOS
        if key in seen:
            raise ExtractError(f"{block.path} is defined twice: {seen[key].source} and {block.source}")
        seen[key] = block
    for key, block in seen.items():
        parts = key.split("/")
        for end in range(1, len(parts)):
            folder = "/".join(parts[:end])
            if folder in seen:
                parent = seen[folder]
                raise ExtractError(
                    f"{parent.path} ({parent.source}) is a file, but "
                    f"{block.path} ({block.source}) needs it as a folder"
                )


def read_blocks(docs: Path) -> list[Block]:
    """Every file block of every *.md in `docs`, checked."""
    if not docs.is_dir():
        raise ExtractError(f"{docs} is not a directory")
    blocks: list[Block] = []
    for document in sorted(docs.glob("*.md")):
        try:
            text = document.read_text(encoding="utf-8-sig")  # universal newlines: CRLF and CR become LF
        except (OSError, UnicodeDecodeError) as error:
            raise ExtractError(f"{document.name}: cannot read it: {error}") from error
        blocks.extend(parse(text, document.name))
    if not blocks:
        raise ExtractError(f"no file blocks found in {docs}")
    check_blocks(blocks)
    return blocks


def decide(dest: Path, root: Path, block: Block, overwrite: bool, keep: bool) -> str:
    for parent in dest.parents:
        if parent == root:
            break
        if parent.exists() and not parent.is_dir():
            name = parent.relative_to(root).as_posix()
            raise ExtractError(f"{block.path}: {name} exists in the target and is a file", 1)
    if dest.is_dir():
        raise ExtractError(f"{block.path}: a folder of that name exists in the target", 1)
    if not dest.exists():
        return "create"
    if dest.read_bytes().replace(b"\r\n", b"\n") == block.text.encode("utf-8"):
        return "unchanged"
    return "overwrite" if overwrite else "skip" if keep else "conflict"


def plan(blocks: list[Block], root: Path, overwrite: bool, keep: bool) -> list[Step]:
    steps = []
    for block in sorted(blocks, key=lambda item: item.path.casefold()):
        dest = root.joinpath(*block.path.split("/"))
        if not dest.resolve().is_relative_to(root):  # a symbolic link in the target must not lead out of it
            raise ExtractError(f"{block.path} ({block.source}) would be written outside {root}", 1)
        steps.append(Step(block.path, dest, block.text, decide(dest, root, block, overwrite, keep)))
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--docs",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="the folder with the documents (default: the folder above tools/)",
    )
    parser.add_argument(
        "--target", type=Path, required=True, help="the repository to write into (created if missing)"
    )
    parser.add_argument("--dry-run", action="store_true", help="list what would be written and write nothing")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--skip-existing", action="store_true", help="keep files that exist with other content")
    mode.add_argument("--force", action="store_true", help="overwrite files that exist with other content")
    args = parser.parse_args(argv)
    root = args.target.resolve()
    if root.exists() and not root.is_dir():
        parser.error(f"{args.target} is not a directory")

    try:
        steps = plan(read_blocks(args.docs.resolve()), root, args.force, args.skip_existing)
        conflicts = [step.path for step in steps if step.action == "conflict"]
        if conflicts:
            for path in conflicts:
                print(f"exists with other content: {path}", file=sys.stderr)
            print(
                "Nothing was written. Run again with --skip-existing to keep these files and write only the "
                "missing ones, or with --force to replace them.",
                file=sys.stderr,
            )
            return 1
        labels = WOULD if args.dry_run else DONE
        for step in steps:
            print(f"{labels[step.action]:<15} {step.path}")
            if step.action in ("create", "overwrite") and not args.dry_run:
                step.dest.parent.mkdir(parents=True, exist_ok=True)
                step.dest.write_bytes(step.text.encode("utf-8"))
    except ExtractError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.status
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    counts = Counter(step.action for step in steps)
    if args.dry_run:
        print(
            f"Dry run, nothing was written: would create {counts['create']}, "
            f"overwrite {counts['overwrite']}, skip {counts['skip']}; {counts['unchanged']} unchanged."
        )
    else:
        print(
            f"Created {counts['create']}, overwrote {counts['overwrite']}, skipped {counts['skip']}; "
            f"{counts['unchanged']} unchanged."
        )
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        # a path with an unusual character must not crash the report
        stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
