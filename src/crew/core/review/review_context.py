"""A PR's files at its head SHA: the changed ones (`head_step`, `head_listing`) and the unchanged ones its hunks reference.

`fetch_context` picks the files defining what the changed lines use from an import (a relative import resolved by
path, any other by one code search per name) and the callers of each function whose signature changed (one code
search each), fetches them in `review_head.ask`'s GraphQL batch, and writes them under `head/context/` up to the caps;
`head/context.json` records each file and why, each skipped at a cap, and each failed search or fetch, never aborting.
"""

from __future__ import annotations

import json
import posixpath
import re
import subprocess
from pathlib import Path, PurePosixPath

from crew.core.review.review_head import BATCH, FETCH_TIMEOUT, FILES, ask, classify, fetch_head, safe_relative, summary
from crew.lib.github import gh

CONTEXT = "context"  # beside `files/`: the unchanged files, never a changed one
CONTEXT_FILE = "context.json"
CONTEXT_BYTES = 192 * 1024
SEARCHES = 8  # code searches per prepare: GitHub allows ten a minute
SEARCH_HITS = 20
CALLERS = 5  # files kept per changed signature
MIN_SEARCHED = 4  # a shorter name matches too much of a repository to search
NAME = r"[A-Za-z_$][\w$]{3,}"
MODIFIERS = r"(?:(?:public|private|protected|static|async|override|abstract)\s+)"
NOT_A_METHOD = r"(?!(?:while|switch|catch|return|function)\b)"  # a control statement shaped like `name(...) {`
PARAMETERS = r"\((?:[^()]|\([^()]*\))*\)"  # closed on its line: a call whose callback body opens there (`f(() => {`) is not
SIGNATURE = re.compile(
    rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    rf"(?:function\s*\*?\s*({NAME})\s*[(<]|def\s+({NAME})\s*\(|(?:const|let)\s+({NAME})\s*=\s*(?:async\s*)?(?:<[^>=]*>\s*)?(?:\(|function\b)"
    rf"|{MODIFIERS}+({NAME})\s*(?:<[^>]*>\s*)?\(|{NOT_A_METHOD}({NAME})\s*(?:<[^>]*>\s*)?{PARAMETERS}\s*(?::[^;={{]+)?\{{\s*$)"
)
TS_IMPORT = re.compile(r"""\bimport\s+(?:type\s+)?([^;'"]*?)\s+from\s+['"]([^'"]+)['"]""", re.S)
PY_IMPORT = re.compile(r"^\s*from\s+([.\w]+)\s+import\s+\(?([^)\n]+)", re.M)
IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
KEYWORDS = {"type", "as", "from", "import", "default"}
SCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py")
RESOLVE = (".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js")


def changed_signatures(hunks: list[dict]) -> list[str]:
    """The functions whose definition line a hunk both removes and adds in another form: a changed signature."""
    removed: dict[str, set[str]] = {}
    added: dict[str, set[str]] = {}
    for hunk in hunks:
        for row in hunk.get("lines") or []:
            found = SIGNATURE.match(row["s"]) if row["t"] in "+-" else None
            name = next((group for group in found.groups() if group), "") if found else ""
            if name and not name.startswith("_"):
                (added if row["t"] == "+" else removed).setdefault(name, set()).add(row["s"].strip())
    return [name for name in removed if name in added and removed[name] != added[name]]


def imported(path: str, text: str, used: str) -> list[tuple[list[str], str]]:
    """Each import of `text` whose names `used` (the changed lines) mentions: `(names, module)`."""
    found = [(match.group(1), match.group(2)) for match in TS_IMPORT.finditer(text)]
    found += [(match.group(2), match.group(1)) for match in PY_IMPORT.finditer(text)] if path.endswith(".py") else []
    result = []
    for clause, module in found:
        names = [name for name in IDENTIFIER.findall(clause) if name not in KEYWORDS and mentions(name, used)]
        if names:
            result.append((names, module))
    return result


def resolved(path: str, module: str) -> list[str]:
    """The paths a relative import of `path` may name, most likely first; [] for a package import."""
    here = posixpath.dirname(path)
    if path.endswith(".py"):
        dots = len(module) - len(module.lstrip("."))
        if not dots:
            return []
        base = posixpath.join(here, *[".."] * (dots - 1), *module.lstrip(".").split("."))
        return [posixpath.normpath(base) + ".py", posixpath.normpath(base) + "/__init__.py"]
    if not module.startswith("."):
        return []
    base = posixpath.normpath(posixpath.join(here, module))
    return [base] if base.endswith(SCRIPT_SUFFIXES) else [base + suffix for suffix in RESOLVE]


def search(repo: str, name: str) -> list[str]:
    """The paths GitHub's code search finds `name` in, in `repo`'s default branch; RuntimeError with gh's message."""
    result = gh("api", "-X", "GET", "search/code", "-f", f"q={name} repo:{repo}", "-f", f"per_page={SEARCH_HITS}", cwd=None, timeout=FETCH_TIMEOUT)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"gh exit {result.returncode}")
    try:
        return [str(item["path"]) for item in json.loads(result.stdout).get("items") or []]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(f"code search returned no paths ({error})") from error


def defines(name: str, text: str) -> bool:
    return bool(re.search(rf"\b(?:function|class|def|const|let|var|interface|type|enum)\s+{re.escape(name)}\b", text))


def mentions(name: str, text: str) -> bool:
    return bool(re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text))


def candidates(repo: str, head: Path, hunks: list[dict], changed: list[str], notes: list[str]) -> dict[str, tuple[str, str, str]]:
    """`{path: (why, name, test)}` in priority order: relative imports, callers of a changed signature, definers of a
    package import; `test` is what a searched file must show (`mentions` or `defines`)."""
    wanted: dict[str, tuple[str, str, str]] = {}
    searched: list[tuple[str, str]] = []  # (name, test)
    for path in changed:
        source = head / FILES / path
        used = "\n".join(row["s"] for hunk in hunks if hunk.get("file") == path for row in hunk.get("lines") or [] if row["t"] in "+-")
        if not used or not source.is_file():
            continue
        for names, module in imported(path, source.read_text(encoding="utf-8"), used):
            guesses = resolved(path, module)
            for guess in guesses:
                wanted.setdefault(guess, (f"defines {', '.join(names)}, imported by {path}", "", ""))
            searched += [] if guesses or module.startswith(".") else [(name, "defines") for name in names if len(name) >= MIN_SEARCHED]
    searched = [(name, "mentions") for name in changed_signatures(hunks)] + searched
    for name, test in list(dict.fromkeys(searched))[:SEARCHES]:
        try:
            found = search(repo, name)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            notes.append(f"code search for {name} failed: {error}")
            continue
        if len(found) >= SEARCH_HITS:
            notes.append(f"code search for {name} kept its first {SEARCH_HITS} hits: other files may use it")
        hits = [hit for hit in found if hit not in changed]
        why = f"calls {name}, whose signature changed" if test == "mentions" else f"defines {name}"
        for hit in hits:
            wanted.setdefault(hit, (why, name, test))
    for skipped, _ in list(dict.fromkeys(searched))[SEARCHES:]:
        notes.append(f"not searched past {SEARCHES} names: {skipped}")
    return {path: entry for path, entry in wanted.items() if path not in changed}


def fetch_context(repo: str, head_repo: str, sha: str, hunks: list[dict], changed: list[str], head: Path) -> dict:
    """Write the unchanged files the hunks reference under `head/context/` up to `CONTEXT_BYTES`, and return the record
    (also `head/context.json`)."""
    notes: list[str] = []
    wanted = candidates(repo, head, hunks, changed, notes)
    record: dict = {"head": sha, "files": {}, "skipped": {}, "notes": notes}
    paths = [path for path in wanted if not path.startswith("/") and ".." not in PurePosixPath(path).parts]
    spent, kept = 0, dict.fromkeys(wanted.values(), 0)
    past: dict[str, list[str]] = {}  # per changed signature, its callers past `CALLERS`
    gone: dict[str, list[str]] = {}  # per changed signature, its searched callers the head does not hold
    for start in range(0, len(paths), BATCH):
        chunk = paths[start : start + BATCH]
        try:
            answer = ask(head_repo, sha, chunk)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            notes.append(f"{len(chunk)} unchanged files not fetched: {error}")
            continue
        for index, path in enumerate(chunk):
            blob, (why, name, test) = answer.get(f"f{index}"), wanted[path]
            text = str(blob["text"]) if isinstance(blob, dict) and classify(blob) == "ok" else ""
            if not text and test == "mentions":
                gone.setdefault(name, []).append(f"{path} ({classify(blob)})")
            if not text or (test == "mentions" and not mentions(name, text)) or (test == "defines" and not defines(name, text)):
                continue
            if test == "mentions" and kept[wanted[path]] >= CALLERS:
                past.setdefault(name, []).append(path)
                continue
            size = len(text.encode())
            if spent + size > CONTEXT_BYTES:
                record["skipped"][path] = why
                continue
            target = head / CONTEXT / safe_relative(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            spent, kept[wanted[path]] = spent + size, kept[wanted[path]] + 1
            record["files"][path] = {"why": why, "bytes": size}
    notes += [f"callers of {name} past the first {CALLERS} not fetched: {', '.join(callers)}" for name, callers in past.items()]
    notes += [f"callers of {name} code search found but not fetched at the head: {', '.join(callers)}" for name, callers in gone.items()]
    (head / CONTEXT_FILE).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def head_step(head: Path, repo: str, found: dict, hunks: list[dict], paths: list[str]) -> list[str]:
    """PR mode: the changed files at the head under `head/files/`, then the unchanged ones the hunks reference under
    `head/context/`; the summary part of each."""
    fetched = fetch_head(found["head_repo"], found["sha"], paths, head)
    return ["head: " + summary(fetched), context_summary(fetch_context(repo, found["head_repo"], found["sha"], hunks, paths, head))]


def head_listing(chosen: Path) -> list[str]:
    """PR mode: each head file as `<path> (<n> lines)`, then each unchanged one prepare fetched with why, what excerpts
    may span."""
    files, record = chosen / "head" / FILES, chosen / "head" / CONTEXT_FILE
    listed = [f"{path.relative_to(files).as_posix()} ({len(path.read_bytes().splitlines())} lines)" for path in sorted(files.rglob("*")) if path.is_file()]
    fetched = json.loads(record.read_text(encoding="utf-8"))["files"] if record.is_file() else {}
    for path, entry in fetched.items():
        lines = len((chosen / "head" / CONTEXT / path).read_bytes().splitlines())
        listed.append(f"{path} ({lines} lines, unchanged: {entry['why']})")
    return listed


def context_summary(record: dict) -> str:
    """`context: <n> unchanged files`, then ` (<k> skipped at the <cap>-byte cap)` when any was, then `; <note>` per note."""
    skipped = f" ({len(record['skipped'])} skipped at the {CONTEXT_BYTES}-byte cap)" if record["skipped"] else ""
    return f"context: {len(record['files'])} unchanged files{skipped}" + "".join(f"; {note}" for note in record["notes"])


def context_lines(review_dir: Path) -> str:
    """What every PR package says of the unchanged files: each fetched one and why, each skipped at the cap, each
    failed search; "" outside PR mode."""
    path = review_dir / "head" / CONTEXT_FILE
    if not path.is_file():
        return ""
    record = json.loads(path.read_text(encoding="utf-8"))
    where = review_dir / "head" / CONTEXT
    lines = [f"- `{name}` ({entry['why']}): `{where / name}`" for name, entry in record["files"].items()]
    lines += [f"- skipped at the {CONTEXT_BYTES}-byte cap: `{name}` ({why})" for name, why in record["skipped"].items()]
    lines += [f"- {note}" for note in record["notes"]]
    return "\n".join(lines or ["- none: the hunks reference no unchanged file prepare could find"]) + "\n"


def head_file(review_dir: Path, path: str) -> Path | None:
    """`path` as prepare fetched it at the PR head: a changed file, else an unchanged one under `head/context/`."""
    for root in (review_dir / "head" / FILES, review_dir / "head" / CONTEXT):
        target = root / path
        if target.resolve().is_relative_to(root.resolve()) and target.is_file():
            return target
    return None
