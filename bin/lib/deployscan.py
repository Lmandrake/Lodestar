"""Where this deployment's identity is still written into code, and which modules nothing runs.

Two measurements, one module, because they answer the same question: **what stops a second
person installing Lodestar?** (ticket LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN,
owner's rulings 2026-11-17). A second person installs on a very similar Mac with different
accounts, so the delta is identity and paths, never platform.

**`literals()`** walks the executable surface -- `bin/**` (`.py`, `.sh`), `sync/*.plist`,
`sync/systemd/*`, `run_tests.py` -- and reports every occurrence of a value that belongs to
ONE deployment: a home path, a machine key, a machine name, the owner's addresses, his GitHub
handle, the M365 tenant/client ids, and his private project names. Each hit carries its file,
line, class, the matched text and its **position**: `code` for a literal on a line that RUNS,
`prose` for one inside a comment or a docstring.

🔴 **A LITERAL IN A COMMENT AND A LITERAL IN CODE ARE DIFFERENT FACTS, AND ONE NUMBER HID THAT.**
Measured 2026-11-17 and again 2026-11-18: 462 of 732 occurrences sit in prose, which ruling 7 of
2026-11-17 explicitly permits (*"[The second person] is a fully trusted individual, so no privacy
concerns towards git comments or other data is needed here"*). Only the `code` figure says what
blocks a second person's install. Reporting one total did two measurable harms: a real
regression of one executable literal moved the headline by 0.3% and nobody would notice, and a
seat trying to satisfy the ratchet *edited a comment* -- because commenting a literal out and
fixing it were the same number.

So the two are counted separately, and `prose` is **visible, never exempt**: a new comment
naming a person is still worth seeing, it is just not work owed. An earlier attempt at this
dropped `dev_root`'s prose hits on the floor instead of labelling them, which made the one class
where prose dominates look clean while 347 mentions went unrecorded. Positions are now labelled
for every class and discarded for none.

**`dead_modules()`** reports every module under `bin/` and `bin/lib/` for which NO evidence of
use exists. Four kinds of evidence count, and all four are checked, because three of them were
each the thing an earlier pass got wrong:

    importer     another module (or a test) imports it
    invoker      another module names `<mod>.py`, i.e. runs it as a subprocess
    scheduled    a plist, systemd unit, installer or hook names `<mod>.py`
    prescribed   docs/, claude/global/, CLAUDE.md, README.md or USING.md tells a human to run it

A module with none of the four is a candidate, never a verdict: the owner's ruling 3 of
2026-11-17 is that deliberately-unfinished work is **ported with an honest note, not deleted**
(*"We can port Tender in its current state with a note that it's not yet finished."*). So a
candidate is cleared by a row in `sync/unfinished.md`, which is where that note lives.

Both functions are deterministic, stdlib-only and read-only. Neither decides anything: the
tests that call them hold the baseline, and a person holds the deletions.
"""

from __future__ import annotations

import ast
import io
import json
import os
import re
import tokenize
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:
    from lib import deployment, mdtable
except ImportError:  # pragma: no cover - direct execution from bin/
    import deployment  # type: ignore
    import mdtable  # type: ignore

#: Classes of deployment-identity literal. Ordered most to least mechanical.
CLASSES = ("home_path", "dev_root", "machine_id", "machine_name", "owner_address",
           "github_handle", "m365_id", "project_name")

#: A home directory belonging to a named person. `/Users/Shared` is macOS's own, not a person.
HOME_PATH = re.compile(r"/Users/(?!Shared\b)[A-Za-z0-9._-]+"
                       r"|\b[A-Za-z]:\\+Users\\+[A-Za-z0-9._ -]+")
#: A work-Mac key, `mt-NNNN`. Same shape the publish scanner uses, so the two agree.
MACHINE_ID = re.compile(r"(?<![A-Za-z0-9])mt-\d{4,}(?!\d)", re.I)
#: An M365 tenant or client id: a bare GUID in code is one deployment's registration.
M365_ID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)

#: 🔴 No machine key, project name, address or path is written in THIS file either. A guard that
#: hardcodes the values it hunts is one more site of the defect, and it would be exempt from
#: itself. Every value comes from `machines.md`, `priority/routing.md`,
#: `sync/private-store.json`, `sync/deployment.json` or `sync/deployment-literals.json`'s
#: `private_projects` key -- and an unreadable source yields NOTHING rather than a guessed
#: fallback, which `BaselineFileTest` then catches as a blind instrument.

#: The two positions a literal can hold. `code` is a line that RUNS and is therefore the figure
#: the ratchet gates on; `prose` is a comment or a docstring, which ruling 7 of 2026-11-17
#: permits and which is reported rather than blocked.
POSITIONS = ("code", "prose")

#: 🔴 NO CLASS IS PROSE-EXEMPT ANY MORE, AND THAT IS THE POINT. Until 2026-11-18 `dev_root`'s
#: prose hits were DISCARDED here rather than labelled, so the one class where prose outnumbers
#: code two to one (measured: 187 code against 347 prose) reported only part of what the
#: scanner saw -- and a newly-added comment naming this deployment's tree root was invisible to
#: the only thing looking. Every class is now labelled `code` or `prose` and nothing is dropped,
#: which is what lets the ratchet gate on code while a person can still read the prose figure.
#:
#: 🔑 A class listed here would be counted ONLY in code positions, its prose silently unseen.
#: Prefer the `prose` count: an exemption is a measurement you cannot get back.
#: `tests/test_deployment_literals.py` asserts this set stays EMPTY.
PROSE_EXEMPT_CLASSES: frozenset = frozenset()

#: Trees whose files are scanned. Prose is deliberately absent: `docs/` and `design/` RECORD
#: this deployment and may name it (ruling 7, 2026-11-17: nothing is owed a privacy scrub).
#: What must not name it is anything that RUNS.
SCAN_ROOTS = ("bin", "sync")
SCAN_EXTS = (".py", ".sh", ".plist", ".service", ".timer")
SCAN_FILES = ("run_tests.py",)
#: Directories never scanned: caches, and `sync/lifecycle-receipts/` whose per-machine
#: filenames ARE machine keys by design (a receipt is named for the machine that wrote it).
SKIP_DIRS = frozenset(("__pycache__", ".git", "lifecycle-receipts"))

#: Prose that PRESCRIBES a command to a human or an agent.
PRESCRIBE_ROOTS = ("docs", "claude/global")
PRESCRIBE_FILES = ("CLAUDE.md", "README.md", "USING.md")
#: Files that schedule or install.
SCHEDULE_ROOTS = ("sync", "bin/hooks")

UNFINISHED_TABLE = "sync/unfinished.md"
LITERAL_BASELINE = "sync/deployment-literals.json"
DEPLOYMENT_CONFIG = "sync/deployment.json"
#: 🔴 DATA FILES THAT NAME MODULE PATHS AS PART OF THEIR JOB, and therefore may never be read as
#: evidence that something RUNS a module. Each earned its place by producing a passing test over
#: a lie:
#:
#:   `sync/unfinished.md`           names every module it excuses, so a row read as a scheduled
#:                                  caller -- the table proved its own modules live, the exact
#:                                  inverse of what it says (measured 2026-11-17).
#:   `sync/deployment-literals.json` names every file holding a literal, same shape.
#:   `sync/deployment.json`         its comments name the modules a value is FOR, which is what
#:                                  a config comment is for -- and that read as a caller too
#:                                  (measured 2026-11-17, the same trap one layer up, found by
#:                                  the "a row may not hide a live module" assertion).
#:
#: 🔑 The generalisable rule: a file whose PURPOSE is to talk about code cannot be evidence
#: about code. When adding a schedule root or a data file under one, ask whether the file
#: describes modules; if it does, it belongs here. A guard must not grade its own paperwork.
OWN_BOOKKEEPING = frozenset((UNFINISHED_TABLE, LITERAL_BASELINE, DEPLOYMENT_CONFIG))


# --------------------------------------------------------------------------- literals


class Hit(object):
    """One occurrence of a deployment-identity literal, and whether its line RUNS.

    `position` is `code` or `prose`. For a `.py` file it is token-accurate: docstrings come from
    `ast` (a bare string expression statement) and comments from `tokenize`, so a literal
    sharing a line with a docstring is still `code`. For `.sh`, `.plist`, `.service` and
    `.timer` there is no tokenizer, and the method is a WEAKER `#`-prefix rule stated plainly in
    `prose_spans` -- a `#` inside a shell string misreads as code, which over-counts code rather
    than excusing it. Say which method a figure came from before leaning on it.
    """

    __slots__ = ("path", "line", "cls", "match", "position")

    def __init__(self, path: str, line: int, cls: str, match: str,
                 position: str = "code") -> None:
        self.path = path
        self.line = line
        self.cls = cls
        self.match = match
        self.position = position

    def key(self) -> Tuple[str, str, str]:
        """What a baseline entry matches on: file, class, matched text -- never the line number,
        which moves whenever anything above it is edited, and never the position, which is
        counted per site so that moving a literal into a comment is a CHANGE the guard reports
        rather than one it absorbs."""
        return (self.path, self.cls, self.match)

    def __repr__(self) -> str:  # pragma: no cover - diagnostics
        return "%s:%d %s %r [%s]" % (self.path, self.line, self.cls, self.match, self.position)


def machine_keys(repo: Optional[str] = None) -> List[str]:
    """Every machine key this deployment has registered, from `machines.md`.

    An unreadable registry yields `[]`, never a guessed list: a scanner that invents the values
    it hunts can go green against a tree it cannot actually see.
    """
    path = os.path.join(repo or repo_root(), "machines.md")
    try:
        with open(path, encoding="utf-8") as handle:
            rows = mdtable.parse(handle.read())
    except OSError:
        return []
    keys = []
    for row in rows:
        value = (row.get("key") or "").strip().strip("`").strip()
        if value:
            keys.append(value.lower())
    return keys


def project_names(repo: Optional[str] = None) -> List[str]:
    """This deployment's private project names: Bearing's routing rows, the registry rows named
    by the baseline's `private_projects`, and the private store's own repo name.

    All from data. The names in code are the defect this reports, so a list of them HERE would
    be one more site of it -- and the guard's own exemption from itself. A new routing row widens
    the scan the day it lands; a project with no routing row is named in
    `sync/deployment-literals.json`'s `private_projects` key, which `tests/test_deployment_literals.py`
    asserts still resolves to a registry row (so a renamed or retired project fails loudly rather
    than silently leaving the scan).
    """
    root = repo or repo_root()
    names: List[str] = []
    try:
        with open(os.path.join(root, "priority", "routing.md"), encoding="utf-8") as handle:
            for row in mdtable.parse(handle.read()):
                value = (row.get("project") or "").strip()
                if value:
                    names.append(value)
    except OSError:
        pass
    names.extend(extra_private_projects(root))
    store = private_store(root).get("root")
    if store:
        names.append(os.path.basename(os.path.normpath(str(store))))
    # A short token is an ordinary word somewhere; a hyphenated row name is a routing row's
    # label rather than a repo (`Some-Label`).
    return sorted({n for n in names if len(n) > 3 and "-" not in n})


def extra_private_projects(repo: Optional[str] = None) -> List[str]:
    """Project names with no routing row, declared in the baseline file rather than in code."""
    path = os.path.join(repo or repo_root(), LITERAL_BASELINE)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    value = data.get("private_projects") or []
    if isinstance(value, str):
        value = [value]
    return [str(v).strip() for v in value if str(v).strip()]


def private_store(repo: Optional[str] = None) -> Dict[str, object]:
    """The repo's OWN committed boundary config.

    Deliberately not `boundary.load()`: that honours `LODESTAR_PRIVATE_CONFIG`, and the test
    suite points it at a fixture. The guard's question is about the tree in front of it, so it
    must read the tree's own file -- otherwise the scan goes quietly blind under the very suite
    that runs it. (Measured 2026-11-17: it did.)
    """
    path = os.path.join(repo or repo_root(), "sync", "private-store.json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def repo_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def scan_files(repo: Optional[str] = None) -> List[str]:
    """Every file on the executable surface, repo-relative and sorted."""
    root = repo or repo_root()
    out: List[str] = []
    for sub in SCAN_ROOTS:
        base = os.path.join(root, sub)
        for dirpath, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(names):
                if name.endswith(SCAN_EXTS):
                    full = os.path.join(dirpath, name)
                    out.append(os.path.relpath(full, root).replace(os.sep, "/"))
    for name in SCAN_FILES:
        if os.path.exists(os.path.join(root, name)):
            out.append(name)
    return sorted(set(out))


def _word_pattern(words: Sequence[str]) -> Optional["re.Pattern"]:
    words = [w for w in words if w]
    if not words:
        return None
    joined = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(r"(?<![A-Za-z0-9_])(?:%s)(?![A-Za-z0-9_])" % joined, re.I)


def tree_roots(repo: Optional[str] = None) -> List[str]:
    """This deployment's tree roots as the owner spells them (`~/dev`, `~/checkout`), DERIVED
    from the paths `sync/deployment.json` already spells rather than from a root key.

    🔴 The VALUE is never written here. A tree root is the single most-copied fact about this
    installation, so a scanner carrying its own copy would be the defect's largest site, exempt
    from the only thing that looks for it. An unreadable config yields `[]`, which
    `BaselineFileTest` catches as a blind instrument rather than a clean tree.

    🔴 **`dev_root` WAS RETIRED ON 2026-11-18** (owner's ruling: *"Make it entirely flexible for
    path, period."*), so there is no key naming the managed-projects tree any more. The eight
    `sibling_repos` are still spelled against the tree this person keeps projects in, so each
    one's PARENT is a project tree root this deployment really uses -- derived from values that
    have their own reason to exist, which cannot drift out of date the way a declared root
    could. `checkout_root` is still a declared key and is read directly.

    🔑 **`interpreters` is NOT a source here, though it holds the same spellings.** Its `pinned`
    entry lives under the AGENT-STORAGE root, which is a per-machine fact in `machines.md`'s
    `Storage` column and not a project tree at all -- deriving from it added that root to this
    class and reported nine files (plists, shell, four modules) as tree-root debt they are not.
    The scanner's `home_path` class already covers a home-directory literal there.
    """
    path = os.path.join(repo or repo_root(), DEPLOYMENT_CONFIG)
    out: List[str] = []
    try:
        doc = deployment.load(path)
    except Exception:  # ConfigError, or an unreadable/absent file
        return []
    value = doc.get("checkout_root")
    if isinstance(value, str) and value.strip():
        out.append(value.strip().rstrip("/"))
    group = doc.get("sibling_repos")
    if isinstance(group, dict):
        for spelled in group.values():
            if not isinstance(spelled, str) or not spelled.strip():
                continue
            # A sibling repo's parent: a repo two or more segments deep yields its first two
            # segments. `~` itself is not a tree root; a one-segment parent is this person's
            # home and is the `home_path` class.
            parts = spelled.strip().rstrip("/").split("/")
            if len(parts) > 2:
                out.append("/".join(parts[:2]))
    return sorted(set(out))


def _root_pattern(roots: Sequence[str]) -> Optional["re.Pattern"]:
    """A root matches only as a whole path segment: `~/dev` and `~/dev/Mail` are hits,
    `~/development` is not."""
    roots = [r for r in roots if r]
    if not roots:
        return None
    joined = "|".join(re.escape(r) for r in sorted(roots, key=len, reverse=True))
    return re.compile(r"(?:%s)(?![A-Za-z0-9_.-])" % joined)


def _joined_root_pattern(roots: Sequence[str]) -> Optional["re.Pattern"]:
    """Matches programmatic home+segment joins (`os.path.join(HOME, '<seg>', ...)`,
    `os.path.join(os.path.expanduser('~'), '<seg>', ...)`, multi-line continuation
    `HOME, '<seg>'`, and `Path.home() / '<seg>'`) for every `~/<seg>` root declared by
    `tree_roots`. Segments come from the deployment config, never hardcoded here."""
    segs: List[str] = []
    for r in roots:
        r = (r or "").strip().rstrip("/")
        if r.startswith("~/"):
            seg = r[2:]
            if seg and "/" not in seg:
                segs.append(seg)
    if not segs:
        return None
    joined = "|".join(re.escape(s) for s in sorted(set(segs), key=len, reverse=True))
    home_expr = (
        r"(?:(?:\b[A-Za-z_][A-Za-z0-9_]*\.)?\b(?:HOME|home)\b"
        r"|(?:os\.path\.)?expanduser\(\s*['\"]~['\"]\s*\))"
    )
    return re.compile(
        r"(?:(?:os\.path\.)?join\(\s*)?%s\s*,\s*['\"](?:%s)['\"]"
        r"|Path\.home\(\)\s*/\s*['\"](?:%s)['\"]"
        % (home_expr, joined, joined)
    )


def prose_spans(text: str, rel: str) -> Dict[int, List[Tuple[int, int]]]:
    """line number -> the column ranges on it that are a docstring or a comment.

    This is what gives every `Hit` its `code`/`prose` position. A `.py` file is read with `ast`
    (docstrings: a bare string expression statement) and `tokenize` (comments), so the answer is
    token-accurate.

    ⚠️ **For every other extension the method is WEAKER and a figure must be read as such.**
    `.sh`, `.plist`, `.service` and `.timer` have no tokenizer and no docstrings, so the rule is
    purely "the line's first non-space character is `#`". A `#` inside a shell string or a
    here-doc is NOT understood and reads as code -- safe, in that it over-counts code and never
    under-counts it -- and a multi-line XML `<!-- -->` comment reads as code too. Of the 20
    non-`.py` sites measured 2026-11-18 all 20 were code, so the weakness costs nothing today;
    it would matter the day someone comments out a plist block.

    🔴 A file that will not parse yields `{}` -- NO prose spans, so every match counts. Failing
    the other way would silently excuse a whole file on a syntax error.
    """
    out: Dict[int, List[Tuple[int, int]]] = {}

    def mark(line1: int, col1: int, line2: int, col2: int) -> None:
        if line1 == line2:
            out.setdefault(line1, []).append((col1, col2))
            return
        out.setdefault(line1, []).append((col1, 1 << 30))
        for line in range(line1 + 1, line2):
            out.setdefault(line, []).append((0, 1 << 30))
        out.setdefault(line2, []).append((0, col2))

    if not rel.endswith(".py"):
        for number, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                out[number] = [(0, 1 << 30)]
        return out
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - a broken file excuses nothing
        return {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            value = node.value
            mark(value.lineno, value.col_offset,
                 value.end_lineno or value.lineno, value.end_col_offset or (1 << 30))
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                mark(tok.start[0], tok.start[1], tok.end[0], tok.end[1])
    except (tokenize.TokenError, IndentationError, SyntaxError):  # pragma: no cover
        pass
    return out


def _in_prose(spans: Dict[int, List[Tuple[int, int]]], line: int, start: int, end: int) -> bool:
    for low, high in spans.get(line, ()):
        if start >= low and end <= high:
            return True
    return False


def owner_addresses(repo: Optional[str] = None) -> List[str]:
    """This deployment's owner addresses, from the repo's own boundary config (`private_store`)."""
    value = private_store(repo).get("owner_addresses") or []
    if isinstance(value, str):
        value = [value]
    return [str(v).strip().lower() for v in value if str(v).strip()]


def patterns(repo: Optional[str] = None) -> List[Tuple[str, "re.Pattern"]]:
    """(class, regex) for every literal class, built from this deployment's own data."""
    root = repo or repo_root()
    keys = [k for k in machine_keys(root) if not MACHINE_ID.match(k)]
    addresses = owner_addresses(root)
    out: List[Tuple[str, "re.Pattern"]] = [
        ("home_path", HOME_PATH),
        ("machine_id", MACHINE_ID),
        ("m365_id", M365_ID),
    ]
    for cls, words in (("machine_name", keys),
                       ("owner_address", addresses),
                       ("project_name", project_names(root))):
        pattern = _word_pattern(words)
        if pattern is not None:
            out.append((cls, pattern))
    tree = tree_roots(root)
    roots = _root_pattern(tree)
    if roots is not None:
        out.append(("dev_root", roots))
    joined_roots = _joined_root_pattern(tree)
    if joined_roots is not None:
        out.append(("dev_root", joined_roots))
    handle = _github_handle()
    if handle:
        out.append(("github_handle", _word_pattern([handle])))
    return out


def _github_handle() -> Optional[str]:
    """The owner's GitHub handle, from the noreply identity the publish code already holds."""
    try:
        from lib.publish.common import NOREPLY  # type: ignore
    except ImportError:  # pragma: no cover
        try:
            from publish.common import NOREPLY  # type: ignore
        except ImportError:
            return None
    local = str(NOREPLY).split("@")[0]
    return local.split("+")[-1] or None


def literals(repo: Optional[str] = None) -> List[Hit]:
    """Every deployment-identity literal on the executable surface, each labelled `code` or
    `prose`.

    Nothing is dropped: a prose hit is returned with `position == "prose"` so a caller may count
    it, report it, or gate on code alone. A class in `PROSE_EXEMPT_CLASSES` is the one exception
    and that set is empty by design.
    """
    root = repo or repo_root()
    pats = patterns(root)
    hits: List[Hit] = []
    for rel in scan_files(root):
        try:
            with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as handle:
                body = handle.read()
        except OSError:  # pragma: no cover
            continue
        lines = body.splitlines()
        spans = prose_spans(body, rel)
        for number, text in enumerate(lines, 1):
            for cls, pattern in pats:
                for match in pattern.finditer(text):
                    in_prose = _in_prose(spans, number, match.start(), match.end())
                    if in_prose and cls in PROSE_EXEMPT_CLASSES:
                        continue
                    hits.append(Hit(rel, number, cls, match.group(0),
                                    "prose" if in_prose else "code"))
    return hits


def code_hits(hits: Iterable[Hit]) -> List[Hit]:
    """Only the literals on lines that RUN -- what blocks a second person's install."""
    return [h for h in hits if h.position == "code"]


def prose_hits(hits: Iterable[Hit]) -> List[Hit]:
    """Only the literals in a comment or docstring -- visible, but not work owed."""
    return [h for h in hits if h.position == "prose"]


def counts(hits: Iterable[Hit]) -> Dict[str, int]:
    """class -> total occurrences, BOTH positions mixed. Kept for "where does this class appear
    at all"; use `split_counts` for the figure a report leads with."""
    out = {cls: 0 for cls in CLASSES}
    for hit in hits:
        out[hit.cls] = out.get(hit.cls, 0) + 1
    return out


def split_counts(hits: Iterable[Hit]) -> Dict[str, Dict[str, int]]:
    """class -> {"code": n, "prose": n}. The `code` column is the one a report leads with."""
    out = {cls: {"code": 0, "prose": 0} for cls in CLASSES}
    for hit in hits:
        bucket = out.setdefault(hit.cls, {"code": 0, "prose": 0})
        bucket[hit.position] = bucket.get(hit.position, 0) + 1
    return out


def site_counts(hits: Iterable[Hit]) -> Dict[Tuple[str, str, str], Dict[str, int]]:
    """site key -> {"code": n, "prose": n}.

    Per-site counts rather than one position per site, because 75 of 301 sites measured
    2026-11-18 hold BOTH: the same tree root appears in a module's docstring AND on an
    executable line of that module. A single `position` field per site would have had to pick
    one of the two and misreport the other.
    """
    out: Dict[Tuple[str, str, str], Dict[str, int]] = {}
    for hit in hits:
        bucket = out.setdefault(hit.key(), {"code": 0, "prose": 0})
        bucket[hit.position] = bucket.get(hit.position, 0) + 1
    return out


# --------------------------------------------------------------------------- dead modules


def modules(repo: Optional[str] = None) -> List[str]:
    """Every module under `bin/` and `bin/lib/`, repo-relative."""
    root = repo or repo_root()
    out = []
    for sub in ("bin", os.path.join("bin", "lib")):
        base = os.path.join(root, sub)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(".py") and name != "__init__.py":
                out.append(os.path.join(sub, name).replace(os.sep, "/"))
    return out


def _stem(rel: str) -> str:
    return os.path.basename(rel)[:-3]


def _python_files(root: str, *subs: str) -> List[str]:
    out = []
    for sub in subs:
        base = os.path.join(root, sub)
        for dirpath, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in names:
                if name.endswith(".py"):
                    out.append(os.path.relpath(os.path.join(dirpath, name), root))
    return sorted(out)


def importers(repo: Optional[str] = None) -> Dict[str, Set[str]]:
    """stem -> the files that import it. Resolves `from lib import x`, `from lib.x import y`,
    `from . import x`, `import lib.x` and a bare `import x` of a sibling in `bin/`."""
    root = repo or repo_root()
    known = {_stem(m) for m in modules(root)}
    out: Dict[str, Set[str]] = {}
    for rel in _python_files(root, "bin", "tests"):
        try:
            with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as handle:
                tree = ast.parse(handle.read())
        except (OSError, SyntaxError):  # pragma: no cover
            continue
        for node in ast.walk(tree):
            names: List[str] = []
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "lib" or not module.strip("."):
                    names = [alias.name for alias in node.names]
                elif module.startswith("lib."):
                    names = [module.split(".")[1]]
                elif module.startswith("."):
                    names = [module.lstrip(".").split(".")[0]]
                else:
                    names = [module.split(".")[0]]
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    names.append(parts[1] if parts[0] == "lib" and len(parts) > 1 else parts[0])
            for name in names:
                if name in known and os.path.basename(rel) != name + ".py":
                    out.setdefault(name, set()).add(rel.replace(os.sep, "/"))
    return out


def _mentions(root: str, files: Sequence[str], stem: str, exclude: str) -> Optional[str]:
    pattern = re.compile(r"\b%s\.py\b" % re.escape(stem))
    for rel in files:
        if rel == exclude:
            continue
        full = os.path.join(root, rel)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, encoding="utf-8", errors="replace") as handle:
                if pattern.search(handle.read()):
                    return rel
        except OSError:  # pragma: no cover
            continue
    return None


def _tree_files(root: str, subs: Sequence[str], extra: Sequence[str] = (),
                ext: Optional[Tuple[str, ...]] = None) -> List[str]:
    out = []
    for sub in subs:
        base = os.path.join(root, sub)
        for dirpath, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in names:
                if ext is None or name.endswith(ext):
                    out.append(os.path.relpath(os.path.join(dirpath, name), root))
    out.extend(e for e in extra if os.path.exists(os.path.join(root, e)))
    return sorted(set(p.replace(os.sep, "/") for p in out))


def unfinished(repo: Optional[str] = None) -> Dict[str, str]:
    """module path -> the note saying why it ships unfinished (`sync/unfinished.md`)."""
    path = os.path.join(repo or repo_root(), UNFINISHED_TABLE)
    try:
        with open(path, encoding="utf-8") as handle:
            rows = mdtable.parse(handle.read())
    except OSError:
        return {}
    out: Dict[str, str] = {}
    for row in rows:
        module = (row.get("module") or "").strip().strip("`").strip()
        note = (row.get("note") or "").strip()
        if module:
            out[module.replace(os.sep, "/")] = note
    return out


def evidence(repo: Optional[str] = None) -> Dict[str, Dict[str, Optional[str]]]:
    """module path -> {kind: where}, for each of the four kinds of use."""
    root = repo or repo_root()
    imports = importers(root)
    invokers = _python_files(root, "bin")
    installers = [os.path.join("bin", p)
                  for p in sorted(os.listdir(os.path.join(root, "bin")))
                  if p.endswith(".sh")]
    #: This module's own bookkeeping files live under a SCHEDULE_ROOT and name module paths:
    #: `sync/unfinished.md` names every module it excuses, and `sync/deployment-literals.json`
    #: names every file holding a literal. Without this exclusion a row in either would read as
    #: a scheduled caller — the table would prove the module live, which is the opposite of what
    #: it says, and the guard would grade its own paperwork.
    scheduled = [p for p in _tree_files(root, SCHEDULE_ROOTS, extra=installers)
                 if p not in OWN_BOOKKEEPING]
    prescribed = [p for p in _tree_files(root, PRESCRIBE_ROOTS, extra=PRESCRIBE_FILES)
                  if p.endswith(".md")]
    notes = unfinished(root)
    out: Dict[str, Dict[str, Optional[str]]] = {}
    for rel in modules(root):
        stem = _stem(rel)
        found = sorted(imports.get(stem, ()))
        out[rel] = {
            "importer": found[0] if found else None,
            "invoker": _mentions(root, invokers, stem, rel),
            "scheduled": _mentions(root, scheduled, stem, rel),
            "prescribed": _mentions(root, prescribed, stem, rel),
            "unfinished": notes.get(rel),
        }
    return out


def dead_modules(repo: Optional[str] = None) -> List[str]:
    """Modules with no importer, no invoker, no scheduled caller, no prescription in prose and
    no row in `sync/unfinished.md`."""
    return sorted(rel for rel, found in evidence(repo).items()
                  if not any(found.values()))


def main(argv: Optional[Sequence[str]] = None) -> int:  # pragma: no cover - CLI
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dead", action="store_true", help="only the dead-module report")
    args = parser.parse_args(argv)
    hits = [] if args.dead else literals()
    code = code_hits(hits)
    prose = prose_hits(hits)
    dead = dead_modules()
    if args.json:
        print(json.dumps({"counts": counts(hits), "split": split_counts(hits),
                          "total": len(hits), "code": len(code), "prose": len(prose),
                          "files": sorted({h.path for h in hits}),
                          "dead_modules": dead}, indent=2, sort_keys=True))
        return 0
    #: 🔴 CODE FIRST AND LABELLED. The code column is what blocks a second person's install; the
    #: prose column is permitted by ruling 7 and shown so a new one cannot land unseen.
    print("%-16s %6s %6s" % ("class", "code", "prose"))
    for cls, split in sorted(split_counts(hits).items()):
        print("%-16s %6d %6d" % (cls, split["code"], split["prose"]))
    print("%-16s %6d %6d" % ("TOTAL", len(code), len(prose)))
    print("")
    print("code literal(s)  %4d in %d file(s)  <- the figure the ratchet gates on"
          % (len(code), len({h.path for h in code})))
    print("prose literal(s) %4d in %d file(s)  <- permitted (ruling 7, 2026-11-17), reported"
          % (len(prose), len({h.path for h in prose})))
    print("dead modules     %4d" % len(dead))
    for rel in dead:
        print("    " + rel)
    return 0


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    raise SystemExit(main(sys.argv[1:]))
