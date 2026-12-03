"""Work Lodestar deliberately does not track. Two sources, one answer.

1. **Board scopes** (`untracked-scope.json` at the board root). Lukas, 2026-10-20: RimFlow work
   "belong[s] to RimFlow only. Remove them from Lodestar tracking entirely". Loop-id globs and
   repo substrings; every loop/journal enumerator filters through here and `touch.py` refuses.

2. **Project markers** (owner, 2026-11-06). A project that must leave NO record in Lodestar
   carries a `.lodestar-untracked` file at its own root. The marker's existence IS the mark:
   nothing in Lodestar names the project, so the exclusion spec (paths, names, ticket codes,
   senders, keywords) lives with the project, not here.

🔴 **A MARKER IS LOOKED FOR WHEREVER PROJECTS LIVE, AND `dev_root` IS GONE FROM THIS MODULE**
(owner, 2026-11-18: *"I would actually like to totally retire it, not have it as an optional
convenience. We simply dont need it in the design anymore... Make it entirely flexible for path,
period."*). A second person keeps projects at several unrelated roots, so "one level under the dev
root" was never a fact about Lodestar — it was a fact about one installation. The three sources
a marker is now reached through, unioned and deduplicated by realpath:

* **declared roots** — `untracked_roots` in `sync/deployment.json`, read through
  `lib/deployment.py` (a list of DIRECTORIES that hold projects, each globbed one level down).
  🔴 Directories, never marker paths: `sync/deployment.json` is a SYNCED file, and the global
  rule is that an untracked project's name lives only in its own marker. `~/work` names nobody;
  `~/work/Secret/.lodestar-untracked` names the project in every clone of the board.
* **derived roots** — the distinct parent directories of `sync/registry.md`'s row paths. The
  untracked project is deliberately absent from the registry (markers via rows = 0 [measured
  2026-11-18]), but its PARENT is a directory 80 other rows do name, so deriving roots from row
  parents reaches it with no configuration at all. That is what keeps the owner's own layout
  working unchanged after `dev_root` left.
* **declared marker paths** — the machine-local cache (`~/dev/.lodestar/untracked.json`, never
  synced, written by `refresh`; `LODESTAR_UNTRACKED_CACHE` overrides). A marker path may name
  the project, so it stays machine-local and out of git.

`LODESTAR_UNTRACKED_ROOTS` (os.pathsep-separated) or `LODESTAR_UNTRACKED_ROOT` (one) REPLACE the
declared and derived roots rather than adding to them: that is the test sandbox's knob, and a
test that merely redirected the board must never glob the live machine's projects.

🔴 **`marker_scan()` DISTINGUISHES FOUR OUTCOMES THAT USED TO BE ONE `[]`.** "I could not look",
"I looked and this machine has no untracked projects", "a marker this machine DECLARES has
vanished" and "markers found" are four different facts, and the third is the dangerous one: it
fails open, so Lodestar starts ticketing, journalling and handing off a project it was told to
never record. Before 2026-11-18 a bare `except` collapsed OSError and ValueError on the cache
read into "no extra markers", which is that bug exactly. `marker_scan` is the instrument;
`active()`, `specs()` and every `is_untracked_*` keep their fail-open-on-config contract
unchanged, because an ordinary project must never be hidden by a broken file.

Every writer and reader that could record the project asks one of:

* `is_untracked_path(path)`  a cwd, repo, transcript, file or project dir;
* `is_untracked_name(name)`  a project/loop/registry name, an abbrev or a ticket id;
* `is_untracked_text(text)`  free text: a subject, a body, a title (keywords + senders);
* `is_untracked_sender(addr)`;
* `item_untracked(dict)`     any record: every string value in it is checked.

Contracts: a missing or unreadable marker means nothing is excluded by it (fail open on the
CONFIG, so ordinary projects are never hidden by a broken file) but the scan never raises.
Nothing here logs or returns matched text: callers count `untracked_skipped`, never quote.
"""

import fnmatch
import glob
import json
import os
import re
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

try:
    from . import mdtable, paths
except ImportError:  # pragma: no cover - direct import with bin/lib on sys.path
    import mdtable  # type: ignore
    import paths  # type: ignore

FILENAME = "untracked-scope.json"
MARKER = ".lodestar-untracked"
_FILES: Dict[str, Any] = {}
CACHE_NAME = "untracked.json"
#: The `sync/deployment.json` key: DIRECTORIES that hold projects, each globbed one level down.
CONFIG_KEY = "untracked_roots"
#: Sandbox overrides. Either REPLACES the declared and derived roots (never adds to them).
ROOTS_ENV = "LODESTAR_UNTRACKED_ROOTS"
ROOT_ENV = "LODESTAR_UNTRACKED_ROOT"

#: `marker_scan().status`. Three values for four answers: a vanished marker is a populated
#: `missing` list on an otherwise-OK scan, because one broken marker must not demote the
#: measurement of the markers that ARE readable.
UNMEASURED = "unmeasured"   # the instrument could not look. NEVER an answer about projects.
EMPTY = "empty"             # looked, and this machine declares no untracked project.
OK = "ok"                   # at least one marker was found and parsed.

#: `derived_roots` memo, keyed on the registry's (path, mtime, size). Cleared by reset().
_DERIVED: Dict[str, Any] = {}

_CACHE: Dict[str, Any] = {}


# --------------------------------------------------------------------------- board scopes

def _scopes(root: Optional[str] = None) -> List[Dict[str, Any]]:
    path = os.path.join(root or paths.root(), FILENAME)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        return []
    scopes = doc.get("scopes") if isinstance(doc, dict) else None
    return [s for s in scopes or [] if isinstance(s, dict)]


def scope_for(loop_id: str = "", repo: str = "", root: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The scope that excludes this loop id or repo, or None if Lodestar tracks it."""
    lid = (loop_id or "").lower()
    rep = (repo or "").lower()
    for scope in _scopes(root):
        if lid and any(fnmatch.fnmatchcase(lid, g.lower()) for g in scope.get("loop_id_globs") or []):
            return scope
        if rep and any(s.lower() in rep for s in scope.get("repo_substrings") or [] if s):
            return scope
    if (lid and is_untracked_name(lid)) or (repo and (is_untracked_path(repo) or is_untracked_name(repo)
                                                    or is_untracked_text(repo))):
        return {"name": "untracked project", "ruled": "marker"}
    return None


def is_untracked(loop_id: str = "", repo: str = "", root: Optional[str] = None) -> bool:
    return scope_for(loop_id, repo, root) is not None


def event_untracked(event: Dict[str, Any], root: Optional[str] = None) -> bool:
    return is_untracked(str(event.get("loop") or ""), str(event.get("repo") or ""), root)


# --------------------------------------------------------------------------- project markers

def cache_path() -> str:
    return os.environ.get("LODESTAR_UNTRACKED_CACHE") or paths.state_file(CACHE_NAME)


def _env_roots() -> Optional[List[str]]:
    """The sandbox override, or None when there is none.

    REPLACES the declared and derived roots rather than adding to them: a test that redirects
    the board must not glob the live machine's projects, which is what any union would do.
    """
    many = os.environ.get(ROOTS_ENV)
    if many is not None and many.strip():
        return [os.path.expanduser(part) for part in many.split(os.pathsep) if part.strip()]
    one = os.environ.get(ROOT_ENV)
    if one is not None and one.strip():
        return [os.path.expanduser(one.strip())]
    return None


def declared_roots() -> Tuple[List[str], str]:
    """`(roots, cause)` -- `untracked_roots` from `sync/deployment.json`, read through
    `lib/deployment.py`, or `([], why)` when there is no usable value.

    The cause is RETURNED rather than raised: `specs()` is reached from `registry.entries()`
    and may never raise (an unreadable marker still has to hide its own directory). The caller
    that can report -- `marker_scan` -- is the one that says the config could not be read.
    """
    try:
        from . import deployment  # noqa: PLC0415 - lazy: deployment imports paths
    except ImportError:  # pragma: no cover - direct execution from bin/
        try:
            import deployment  # type: ignore
        except ImportError as error:  # pragma: no cover
            return [], "lib/deployment.py is not importable: %s" % error
    try:
        roots = deployment.string_list(CONFIG_KEY)
    except deployment.ConfigError as error:
        return [], str(error)
    return [os.path.abspath(os.path.expanduser(r)) for r in roots], ""


def derived_roots(registry_path: Optional[str] = None) -> Tuple[List[str], str]:
    """`(roots, cause)` -- the distinct PARENT directories of `sync/registry.md`'s row paths.

    🔴 This is what replaced the `<dev_root>/*/<marker>` glob, and why retiring `dev_root`
    changes nothing for the owner. An untracked project is deliberately NOT a registry row --
    markers via rows = 0 [measured 2026-11-18] -- but its parent directory is one that 80 other
    rows name, so one level under each row's parent still reaches it. No configuration needed.

    Read with `mdtable` directly rather than `registry.entries()`, which filters untracked rows
    through this module and would recurse.

    🔴 Memoised on the registry's own `(path, mtime, size)`, like `deployment.load`, and for the
    same measured reason the marker glob is: `_marker_files()` builds its cache key from this,
    so an unmemoised parse of an 85-row table runs on every one of ~1,100 calls -- 0.73 ms each,
    which put 1.5 s back into a plain `ticket list` with the marker memo working perfectly.
    Keyed on mtime, so an edited registry re-derives rather than going stale.
    """
    where = registry_path or paths.registry_file()
    try:
        stat = os.stat(where)
        key = (where, stat.st_mtime_ns, stat.st_size)
    except OSError as error:
        return [], "registry %s is unreadable: %s" % (where, error)
    if _DERIVED.get("key") == key:
        return list(_DERIVED["roots"]), str(_DERIVED["cause"])
    try:
        with open(where, encoding="utf-8") as handle:
            rows = mdtable.parse(handle.read())
    except OSError as error:
        return [], "registry %s is unreadable: %s" % (where, error)
    except ValueError as error:  # pragma: no cover - mdtable does not raise, but never guess
        return [], "registry %s did not parse: %s" % (where, error)
    found = []
    for row in rows:
        raw = (row.get("path") or "").strip().strip("`")
        if not raw:
            continue
        parent = os.path.dirname(os.path.abspath(os.path.expanduser(raw)).rstrip("/"))
        if parent and parent != "/" and parent not in found:
            found.append(parent)
    cause = ("" if found else
             "registry %s names no row path, so no project root could be derived" % where)
    _DERIVED.update(key=key, roots=list(found), cause=cause)
    return found, cause


def scan_roots(registry_path: Optional[str] = None) -> Tuple[List[str], List[str]]:
    """`(roots, causes)` -- every directory the marker scan globs one level under.

    `causes` names each source that could not be read, so a caller can tell "nowhere to look"
    from "looked everywhere and found nothing". Deduplicated by realpath, order kept.
    """
    override = _env_roots()
    if override is not None:
        return _dedupe(override), []
    causes = []
    declared, why = declared_roots()
    if why:
        causes.append(why)
    derived, why = derived_roots(registry_path)
    if why:
        causes.append(why)
    return _dedupe(list(declared) + list(derived)), causes


def _dedupe(paths_in: Iterable[str]) -> List[str]:
    out, seen = [], set()
    for p in paths_in:
        if not p:
            continue
        real = os.path.realpath(os.path.expanduser(str(p)))
        if real in seen:
            continue
        seen.add(real)
        out.append(p)
    return out


def _declared_markers() -> Tuple[List[str], str]:
    """`(marker paths, cause)` from the machine-local cache.

    🔴 OSError and ValueError used to be swallowed by one `except` into "no extra markers",
    which is the collapse of a FAILURE into an EMPTY SET: an unreadable cache then looked
    exactly like a machine with nothing to hide. The cause now comes back with the list.
    """
    where = cache_path()
    try:
        with open(where, encoding="utf-8") as handle:
            doc = json.load(handle)
    except OSError as error:
        return [], "marker cache %s could not be read: %s" % (where, error)
    except ValueError as error:
        return [], "marker cache %s is not valid JSON: %s" % (where, error)
    if not isinstance(doc, dict):
        return [], "marker cache %s is not a JSON object" % where
    if "markers" not in doc:
        return [], ("marker cache %s carries no `markers` key, so its shape is unrecognised "
                    "-- not a measured empty set" % where)
    listed = doc.get("markers")
    if not isinstance(listed, (list, tuple)):
        return [], "marker cache %s: `markers` is not a list" % where
    return [os.path.expanduser(str(p)) for p in listed if str(p).strip()], ""


class MarkerScan(NamedTuple):
    """What the marker scan could and could not see. Four answers, never collapsed.

    `status`    UNMEASURED | EMPTY | OK
    `detail`    a sentence naming the CAUSE whenever the news is not plain OK
    `markers`   marker files that exist and are readable
    `missing`   marker paths the cache DECLARES that are not there -- a FAILURE, named, and the
                dangerous one: a vanished marker fails OPEN, so Lodestar would start recording
                a project the owner ruled it must never record
    `declared`  how many marker paths were declared or globbed in total. The
                instrument-can-see number, without which no `[]` means anything.
    `roots`     every place that was looked at (the globbed roots, and the cache path)
    """

    status: str
    detail: str
    markers: List[str]
    missing: List[str]
    declared: int
    roots: List[str]


def marker_scan(registry_path: Optional[str] = None) -> MarkerScan:
    """Look for markers and SAY which of the four answers this is.

    Never raises: a caller reading this is usually deciding whether to report a problem, and a
    traceback out of a reporting path is worse than a named UNMEASURED.
    """
    roots, root_causes = scan_roots(registry_path)
    globbed: List[str] = []
    for root in roots:
        try:
            globbed += glob.glob(os.path.join(root, "*", MARKER))
        except OSError as error:  # pragma: no cover - glob swallows most of these
            root_causes.append("root %s could not be globbed: %s" % (root, error))
    declared, cache_cause = _declared_markers()
    looked = _dedupe(list(roots) + [cache_path()])

    present, missing, seen = [], [], set()
    for path in _dedupe(list(globbed) + list(declared)):
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        (present if os.path.isfile(path) else missing).append(path)
    total = len(present) + len(missing)

    if missing:
        # 🔴 OK, with or without a present marker beside it. A vanished marker is a FAILURE in
        # `missing`, never a status: demoting the whole scan would lose the markers that ARE
        # readable, and calling it EMPTY or UNMEASURED is the collapse this function exists to
        # prevent -- "a project's marker is gone" would read as "there is no such project".
        detail = "declared marker(s) not present: %s" % ", ".join(sorted(missing))
        if cache_cause:
            detail += ". " + cache_cause
        return MarkerScan(OK, detail, sorted(present), sorted(missing), total, looked)
    if present:
        return MarkerScan(OK, "", sorted(present), [], total, looked)
    # Nothing found. Which of "could not look" and "looked and found none" is this?
    if cache_cause and not roots:
        return MarkerScan(UNMEASURED, "no project root could be scanned (%s) and %s"
                          % ("; ".join(root_causes) or "no roots configured", cache_cause),
                          [], [], 0, looked)
    if cache_cause:
        return MarkerScan(UNMEASURED, cache_cause, [], [], 0, looked)
    if not roots:
        return MarkerScan(UNMEASURED, "no project root could be scanned: %s"
                          % ("; ".join(root_causes) or "no roots configured"), [], [], 0, looked)
    return MarkerScan(EMPTY, "looked under %d root(s) and read %s: this machine declares no "
                      "untracked project" % (len(roots), cache_path()), [], [], 0, looked)


def _marker_files() -> List[str]:
    """Marker files, from every source. Memoised per process (cleared by reset()): specs() is
    called once per name/path/text test, and an uncached glob here cost ~14 ms x 1100 calls on a
    drvfs `~/dev`, 18 s for a plain `ticket show`.

    🔴 The key covers EVERY source, so a changed root, a changed config or a changed cache path
    re-scans. A key narrower than the inputs is a config change that silently does not take.
    """
    key = (tuple(scan_roots()[0]), cache_path())
    if _FILES.get("key") == key:
        return list(_FILES["files"])
    files = _marker_files_scan()
    _FILES.update(key=key, files=files)
    return list(files)


def _marker_files_scan() -> List[str]:
    """Every readable marker file. Fail-open by contract: a cause is dropped here on purpose,
    because `specs()` may never raise. A caller that needs the cause calls `marker_scan()`."""
    return list(marker_scan().markers)


def _norm(path: str) -> str:
    p = os.path.expanduser(str(path or "")).rstrip("/")
    return os.path.realpath(p) if p.startswith("/") else p


def _load_marker(path: str) -> Dict[str, Any]:
    root = os.path.dirname(path)
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if not isinstance(doc, dict):
            doc = {}
    except (OSError, ValueError):
        doc = {}  # unreadable spec: the project's own directory is still excluded
    def strs(key):
        return [str(x) for x in doc.get(key) or [] if str(x).strip()]
    prefixes = {_norm(root), root.rstrip("/")}
    prefixes.update(_norm(p) for p in strs("paths"))
    names = {n.lower() for n in strs("names")} | {os.path.basename(root).lower()}
    return {"prefixes": sorted(p for p in prefixes if p),
            "names": names,
            "codes": {c.upper() for c in strs("codes")},
            "senders": [s.lower() for s in strs("senders")],
            "keywords": [k.lower() for k in strs("keywords")],
            # distinctive stems matched anywhere, even inside a longer token (`stem_x`, `stemdev`)
            "stems": [k.lower() for k in strs("stems") if len(k) >= 5]}


def specs() -> List[Dict[str, Any]]:
    """Every marker's parsed spec. Cached per process by the marker files' (path, mtime)."""
    files = _marker_files()
    sig = []
    for f in files:
        try:
            sig.append((f, os.path.getmtime(f)))
        except OSError:
            pass
    key = repr(sig)
    if _CACHE.get("sig") != key:
        loaded = [_load_marker(f) for f, _ in sig]
        pats = []
        for s in loaded:
            words = s["keywords"] + sorted(s["names"])
            alts = "|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True) if w)
            pats.append(re.compile(r"(?<![a-z0-9])(" + alts + r")(?![a-z0-9])", re.I) if alts else None)
            codes = "|".join(re.escape(c) for c in sorted(s["codes"]))
            s["code_re"] = re.compile(r"(?<![A-Za-z0-9])(" + codes + r")-\d+\b") if codes else None
        for s, p in zip(loaded, pats):
            s["word_re"] = p
        alts = []
        for s in loaded:
            alts += [r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(w)
                     for w in s["keywords"] + sorted(s["names"]) if w]
            alts += [r"(?-i:(?<![A-Za-z0-9])%s-\d+\b)" % re.escape(c) for c in sorted(s["codes"])]
            alts += [re.escape(x) for x in s["senders"] if x]
            alts += [re.escape(x) for x in s.get("stems") or [] if x]
            alts += [re.escape(x) for x in s["prefixes"] if x.startswith("/")]
        alts = sorted(set(alts), key=len, reverse=True)
        _CACHE.update(sig=key, specs=loaded,
                      any_re=re.compile("|".join(alts), re.I) if alts else None,
                      codes={c for s in loaded for c in s["codes"]},
                      names={n for s in loaded for n in s["names"]})
    return _CACHE["specs"]


def reset() -> None:
    _CACHE.clear()
    _FILES.clear()
    _DERIVED.clear()


def active() -> bool:
    return bool(specs())


def is_untracked_path(path: str) -> bool:
    if not path:
        return False
    raw = os.path.expanduser(str(path))
    cands = {raw.rstrip("/"), _norm(raw)}
    for s in specs():
        for pre in s["prefixes"]:
            for c in cands:
                if c == pre or c.startswith(pre + "/") or c.startswith(pre + " "):
                    return True
        # Claude Code's mangled project dir (-Users-x-dev-Name) and Waypoint-style mentions
        base = os.path.basename(raw.rstrip("/")).lower()
        for pre in s["prefixes"]:
            mangled = re.sub(r"[^A-Za-z0-9]", "-", pre).lower()
            if base == mangled or base.startswith(mangled + "-"):
                return True
    return False


def is_untracked_name(name: str) -> bool:
    n = str(name or "").strip().lower()
    if not n:
        return False
    for s in specs():
        if n in s["names"] or str(name).strip() in s["codes"]:  # codes: exact case only
            return True
        if s.get("code_re") and s["code_re"].fullmatch(str(name).strip()):
            return True
    return False


def is_untracked_sender(addr: str) -> bool:
    a = str(addr or "").lower()
    if not a:
        return False
    return any(snd and snd in a for s in specs() for snd in s["senders"])


def is_untracked_text(text: str) -> bool:
    t = str(text or "")
    if not t or not specs():
        return False
    rx = _CACHE.get("any_re")
    return bool(rx is not None and rx.search(t))


def _strings(obj: Any, depth: int = 0) -> Iterable[str]:
    if depth > 8:
        return
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v, depth + 1)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            yield from _strings(v, depth + 1)


def item_untracked(item: Any) -> bool:
    """True when any string anywhere in a record names an untracked project."""
    if not specs():
        return False
    if isinstance(item, str):
        return is_untracked_text(item) or is_untracked_name(item)
    try:
        blob = json.dumps(item, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return any(is_untracked_text(s) or is_untracked_name(s) for s in _strings(item))
    if is_untracked_text(blob):
        return True
    low = blob.lower()
    if any('"%s"' % c in blob for c in _CACHE.get("codes") or ()):  # exact case only
        return True
    return any('"%s"' % n in low for n in _CACHE.get("names") or ())


def drop(items: Iterable[Any]) -> List[Any]:
    """`items` without the untracked ones (order kept)."""
    return [i for i in items if not item_untracked(i)]


def refresh(extra_markers: Iterable[str] = ()) -> int:
    """Write the machine-local cache of marker paths (for a marker at a root nothing names).
    Returns how many markers are known. Never synced: it lives in the state dir, because a
    marker PATH names the project and `sync/deployment.json` travels to every clone."""
    files = set()
    for root in scan_roots()[0]:
        files.update(glob.glob(os.path.join(root, "*", MARKER)))
    files.update(os.path.expanduser(p) for p in extra_markers if os.path.isfile(os.path.expanduser(p)))
    try:
        os.makedirs(os.path.dirname(cache_path()), exist_ok=True)
        tmp = cache_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"markers": sorted(files)}, fh, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, cache_path())
    except OSError:
        pass
    reset()
    return len(files)


REDACTED = "(untracked)"
_RECORD_MAX = 20000  # a value this small that names the project is ONE record about it


def _is_record(v: Any) -> bool:
    if not isinstance(v, (dict, list)):
        return False
    try:
        return len(json.dumps(v, default=str)) < _RECORD_MAX
    except (TypeError, ValueError):
        return False


def _is_map(d: Dict) -> bool:
    """A dict keyed by ids (a ledger, a cache): many entries, every value a dict."""
    return len(d) >= 3 and all(isinstance(v, dict) for v in d.values())


def scrub(obj: Any, depth: int = 0) -> Any:
    """A copy of a JSON-shaped value with nothing left that names an untracked project:

    * a list element that is a record (small dict/list) naming it, or a string naming it: dropped;
    * a map entry (a dict of dicts, e.g. a ledger) whose key or record names it: dropped;
    * any other dict key naming it: dropped; any other string value naming it: REDACTED.

    The root is never dropped, so a derived view keeps its shape. A no-op with no marker."""
    if depth == 0 and not specs():
        return obj
    if depth > 16:
        return obj
    if isinstance(obj, (list, dict)) and not item_untracked(obj):
        return obj  # a clean subtree: nothing below it to drop
    if isinstance(obj, list):
        out = []
        for v in obj:
            if isinstance(v, str) and (is_untracked_text(v) or is_untracked_name(v)):
                continue
            if _is_record(v) and item_untracked(v):
                continue
            out.append(scrub(v, depth + 1))
        return out
    if isinstance(obj, dict):
        is_map = _is_map(obj)
        out = {}
        for k, v in obj.items():
            if is_untracked_name(str(k)) or is_untracked_text(str(k)):
                continue
            if is_map and _is_record(v) and item_untracked(v):
                continue
            if isinstance(v, str) and (is_untracked_text(v) or is_untracked_name(v)):
                out[k] = REDACTED
                continue
            out[k] = scrub(v, depth + 1)
        return out
    return obj


def item_untracked_json_text(text: str) -> bool:
    """Cheap pre-check for JSON text: a quoted bare project code (`"p": "CODE"`) that plain-text
    matching skips (a bare code is too short to be a safe word in prose)."""
    for s in specs():
        for c in s["codes"]:
            if '"%s"' % c in text:
                return True
    return False
