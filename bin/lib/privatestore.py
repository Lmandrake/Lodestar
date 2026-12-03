"""Where private text goes instead of Lodestar's public history (ruling 5, 2026-10-13: "Stop
it"). Lodestar keeps ids, counts and pointers; the text lives in the private store, a separate
checkout on the private git host (`lib.boundary`: root and host come from configuration), which
the hourly sweep carries between the machines that may hold it.

* **Beacon evidence.** A verified quote and the judge's note are appended to
  `bearing/evidence/<date>/<machine>.jsonl` there; `priority/items.md` gets only
  `[<tag>:jev_…] — <state>`. `expand` turns a segment back into text for a reader that runs on
  a machine holding the store (the judge prompt), and leaves it as an id anywhere else.
* **Airlock captures.** `mirror` copies a capture file into `lodestar-airlock/` there; the
  Lodestar copy is gitignored, so it never reaches the public remote.

Every write is refused unless every push URL of the checkout is on the private host
(`reckoning.private_only`), so a misconfigured remote fails closed instead of leaking.

🔴 **AND A DEPLOYMENT THAT DOES NOT KNOW ITS PRIVATE STORE SAYS SO, LOUDLY** (owner, 2026-11-18,
ticket `LODESTAR_DEMAND_PRIVATE_STORE_LOUDLY_OFFER_TO_MAKE_IT`: *"make LODESTAR complain loudly
if it doesn't yet know the private data repo and offer to create it patterened on ours (or be
pointed to it)"*). `status()` below answers that question in **four distinct outcomes**, because
collapsing any of them into another is the most expensive bug class this estate has:

    NO_CONFIG   could not look. No `sync/private-store.json`, or one that cannot be read, or one
                whose `host` key is absent -- the one key with no safe default. Names the key.
    NOT_CLONED  a FAILURE, named. The config names a store and this machine does not hold it (or
                holds one that could push somewhere other than the private host).
    EMPTY       an EMPTY SET, and LEGITIMATE. The checkout is here and safe and holds no records
                yet -- exactly a fresh install, five minutes old. Never reported as broken.
    HEALTHY     the store is here and holds records.

🔑 **An install with no store must never read as a healthy install with nothing to do**, which is
why `EMPTY` and `HEALTHY` are separate verdicts and why the complaint is loud for the first three.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import date
from typing import Dict, List, NamedTuple, Optional, Tuple

try:
    from lib import boundary, machine, reckoning
except ImportError:  # pragma: no cover
    import boundary  # type: ignore
    import machine  # type: ignore
    import reckoning  # type: ignore

ROOT_ENV = boundary.ROOT_ENV


def ref_open() -> str:
    """The opening of an evidence reference in a board file: `[<tag>:`."""
    return "[%s:" % boundary.ref_tag()


def ref_re() -> "re.Pattern":
    return re.compile(r"\[%s:(jev_[0-9a-f]{12})\]" % re.escape(boundary.ref_tag()))


class Unavailable(Exception):
    pass


class NoCheckout(Unavailable):
    """No private store on this machine at all: nothing private happens here."""


class Rejected(Unavailable):
    """A checkout exists but could push elsewhere or escapes itself: fail closed, never fall
    back to a Lodestar path."""


def root(path: Optional[str] = None) -> str:
    path = os.path.expanduser(path or boundary.root_setting())
    # The fingerprinted PASS cache (reckoning's safety cache: keyed on every git/ssh config
    # file's stat and GIT_* env, 600 s TTL) first: this was ~4 git spawns per call and ~116 per
    # Bearing cycle, at ~257 ms each under the 2026-10-22 exec tax, and its 20 s timeouts
    # sank whole cycles. A miss runs the live check and remembers only a pass.
    cached = reckoning._cached_top(path) if os.path.isdir(path) else None
    if cached is not None and reckoning._contained(path, cached):
        return path
    top = reckoning.repo_top(path) if os.path.isdir(path) else None
    if top is None:
        raise NoCheckout("no private store checkout at %s" % path)
    if not reckoning.private_only(top):
        raise Rejected("%s may push somewhere other than %s" % (top, reckoning.private_host() or "the private host"))
    reckoning._remember(top)
    if not reckoning._contained(path, top):
        raise Rejected("%s does not stay inside %s" % (path, top))
    return path


# --------------------------------------------------------------- does this deployment know it?

NO_CONFIG = "NO_CONFIG"     # could not look: name the missing key
NOT_CLONED = "NOT_CLONED"   # a failure, named: the config names a store that is not here
EMPTY = "EMPTY"             # an empty set, legitimate: the store is here and holds no records
HEALTHY = "HEALTHY"         # the store is here and holds records

#: 🔴 THE DIRECTORY SHAPE, AND NOTHING THAT IS IN IT. Every directory Lodestar's own code writes
#: into the private store, each beside the module that writes it, so a new store is patterned on
#: what the code needs rather than on one person's tree. Creating these creates no content: the
#: owner's store also holds his own folders (research, career, travel, hiring, …) and **none of
#: those are Lodestar's business to copy**, which is why they are not here.
SCAFFOLD: Tuple[Tuple[str, str], ...] = (
    ("bearing/evidence", "beacon evidence quotes (privatestore.put_evidence)"),
    ("lodestar-airlock", "captures mirrored out of Lodestar (privatestore.mirror)"),
    ("obligations/events", "the Reckoning's obligation ledger (lib/reckoning.py)"),
    ("obligations/review", "obligation review records (lib/reckoning.py)"),
    ("lodestar", "this board's own private files: hold-queue, do-rules, spend, hosts"),
    ("lodestar/spend", "per-machine spend records (lib/spend.py PEER_SUBDIR)"),
    ("lodestar/hosts", "per-machine host addresses (lib/hostaddr.py SUBDIR)"),
    ("projects", "the per-repo prose overlay (lib/prosehome.py OVERLAY_DIR)"),
    ("projects/Lodestar/loops", "this board's prose bodies (lib/proseguard.py)"),
    ("projects/Lodestar/journal-notes", "journal note text (lib/proseguard.py)"),
    ("projects/Lodestar/standing", "standing decisions (lib/standing.py LEDGER_DIR)"),
    ("projects/Lodestar/tree-data", "the orchard tree's data (lib/tree)"),
    ("publish", "publication working material (lib/publish/common.py)"),
)

#: The 11-key config skeleton, with every value a placeholder a person must replace. 🔴 Its KEYS
#: come from `boundary.DEFAULTS`, so a key added there appears here instead of being forgotten,
#: and NOT ONE VALUE below is read from this deployment's own config -- a skeleton carrying the
#: first person's host, root, addresses or org words would hand his boundary to someone else.
SKELETON_VALUES: Dict[str, object] = {
    "host": "git.your-private-host.example",
    #: 🔑 NOT under a written-down tree root. `tests/test_deployment_literals.py` refused the
    #: first version of this line, naming the first person's managed-projects directory, and was
    #: right: a placeholder spelling out his tree layout is still that layout at a code site, and
    #: the next reader cannot tell a pretend one from a real one. `--create` and `--point` both
    #: overwrite this value with the real path anyway.
    "root": "~/your-private-store",
    "class": "yourorg",
    "ref_tag": "yourorg",
    "pointer_prefix": "Prose for this lives in the private store: ",
    "address_domains": ["your-private-host.example"],
    "owner_addresses": ["you@your-private-host.example"],
    "public_email": "you@example.com",
    "org_words": ["yourorg"],
    "legacy_root_env": [],
}

#: Directories under the store root that are Lodestar's own records: their emptiness is what
#: tells EMPTY from HEALTHY. A store holding only a README is still EMPTY of records.
RECORD_DIRS: Tuple[str, ...] = ("bearing", "obligations", "lodestar", "projects", "publish",
                                "lodestar-airlock")


class Status(NamedTuple):
    verdict: str          # NO_CONFIG | NOT_CLONED | EMPTY | HEALTHY
    detail: str           # what was found, in words, naming the key or path at fault
    config_path: str      # the file that was consulted (whether or not it exists)
    root: Optional[str]   # the configured root, expanded; None when nothing names one
    records: Optional[int]  # record directories that hold something; None when we could not look

    @property
    def known(self) -> bool:
        """Does this deployment know where its private store is, and can it reach it?"""
        return self.verdict in (EMPTY, HEALTHY)


def config_skeleton() -> Dict[str, object]:
    """The 11-key skeleton, keys from `boundary.DEFAULTS`, values all placeholders."""
    out: Dict[str, object] = {
        "_comment": "This deployment's private boundary (bin/lib/boundary.py). Replace EVERY "
                    "value below with your own; nothing here is read from anyone else's.",
    }
    for key in boundary.DEFAULTS:
        out[key] = SKELETON_VALUES.get(key, boundary.DEFAULTS[key])
    return out


#: Files a store's own SHAPE carries, which are not records. Measured 2026-11-18: counting any
#: non-empty directory made a freshly scaffolded store read HEALTHY, because `scaffold` writes a
#: `.gitkeep` into each one so git can carry an empty shape — so the shape itself was being read
#: as content, and a five-minute-old install looked like a working one.
NOT_A_RECORD = frozenset({".gitkeep", "README.md", ".DS_Store"})


def _count_records(base: str) -> int:
    """How many of Lodestar's own record directories under `base` hold an actual record.

    Walks each one rather than checking `scandir`: a record lives several levels down
    (`obligations/events/<day>/<machine>.jsonl`), so a directory holding only empty
    subdirectories and `.gitkeep` files holds no records.
    """
    held = 0
    for rel in RECORD_DIRS:
        path = os.path.join(base, rel)
        if not os.path.isdir(path):
            continue
        try:
            for _dirpath, _dirs, names in os.walk(path):
                if any(name not in NOT_A_RECORD for name in names):
                    held += 1
                    break
        except OSError:
            continue
    return held


def status() -> Status:
    """Which of the four answers this machine has about its private store.

    🔴 Four outcomes, never three: "no config" (could not look), "not cloned" (a failure),
    "cloned and empty" (an empty set, legitimate on a fresh install) and "healthy" are different
    facts, and an install with no store must not read as a healthy one with nothing to do.
    """
    path = boundary.config_path()
    try:
        cfg = boundary.load()
    except boundary.ConfigError as error:
        return Status(NO_CONFIG, "the private-store config cannot be read: %s" % error,
                      path, None, None)
    if not os.path.exists(path):
        return Status(NO_CONFIG,
                      "no private-store config at all: %s does not exist, so the `host` key "
                      "that says which git host counts as private is unset and nothing private "
                      "can be filed anywhere" % path,
                      path, None, None)
    if not cfg.get("host"):
        return Status(NO_CONFIG,
                      "%s exists but names no `host`: that key has no safe default, so no host "
                      "counts as private and every private write fails closed" % path,
                      path, None, None)
    configured = os.path.expanduser(boundary.root_setting())
    try:
        base = root(None)
    except NoCheckout as error:
        return Status(NOT_CLONED,
                      "the config names a private store this machine does not hold: %s" % error,
                      path, configured, None)
    except Rejected as error:
        return Status(NOT_CLONED,
                      "a checkout is at %s but Lodestar refuses it: %s" % (configured, error),
                      path, configured, None)
    except Unavailable as error:   # a future subclass must still be an answer, not a crash
        return Status(NOT_CLONED, "the private store is unavailable: %s" % error,
                      path, configured, None)
    held = _count_records(base)
    if held:
        return Status(HEALTHY, "private store at %s, %d of %d record directories in use"
                      % (base, held, len(RECORD_DIRS)), path, base, held)
    return Status(EMPTY,
                  "private store at %s is present, safe and holds no records yet -- legitimate "
                  "on a fresh install, and NOT a failure" % base,
                  path, base, 0)


def complaint(st: Optional[Status] = None, highlight: bool = True) -> str:
    """The loud lines for a deployment that does not know its store, or "" when it does.

    Returned in the shape beacons use (`lib.priority.highlight`, the house yellow) because that
    is the one surface a session cannot miss; EMPTY and HEALTHY both return "" -- a store that is
    here and empty is a fresh install, and nagging about it would teach people to ignore this.
    """
    st = st or status()
    if st.known:
        return ""
    head = ("🔴 LODESTAR DOES NOT KNOW ITS PRIVATE DATA REPO" if st.verdict == NO_CONFIG else
            "🔴 LODESTAR CANNOT REACH ITS PRIVATE DATA REPO")
    lines = ["%s — %s" % (head, st.detail),
             "    Nothing private can be filed until this is fixed: the prose guard, the "
             "Reckoning, beacon evidence and every ticket overlay resolve through it.",
             "    Two ways out, and `bin/private_store_check.py` does either:",
             "      (a) make one patterned on this repo's own shape — "
             "`bin/private_store_check.py --create <dir>` writes the directory shape and a "
             "config skeleton you fill in (shape only, never anyone else's contents)",
             "      (b) point Lodestar at one you already have — "
             "`bin/private_store_check.py --point <path>` (add `--remote <url>` to clone it "
             "first). A PRIVATE repo on any host is fine, github.com included."]
    try:
        from lib import priority
        return "\n".join(priority.highlight(line, enabled=None if highlight else False)
                         for line in lines)
    except Exception:  # noqa: BLE001 - the complaint must survive a missing import path
        return "\n".join(lines)


def scaffold(target: str, write_config: Optional[str] = None) -> Dict[str, object]:
    """Route (a): create a new private store patterned on this one's SHAPE, never its contents.

    Makes `target` and every `SCAFFOLD` directory under it, each with a `.gitkeep` so git carries
    the empty shape, plus a README naming what the directory is for. When `write_config` is given
    (a path), the 11-key skeleton is written there too — placeholders only, so the person fills
    it in and nothing of anyone else's boundary travels.

    Returns what it did. It does NOT `git init`, add a remote, or push: which host and which repo
    are the person's decisions, and a tool that invented a remote could push private text to a
    public one. The caller's report says so.
    """
    target = os.path.abspath(os.path.expanduser(target))
    made: List[str] = []
    for rel, _why in SCAFFOLD:
        path = os.path.join(target, rel)
        existed = os.path.isdir(path)
        os.makedirs(path, exist_ok=True)
        keep = os.path.join(path, ".gitkeep")
        if not os.path.exists(keep):
            with open(keep, "w", encoding="utf-8") as fh:
                fh.write("")
        if not existed:
            made.append(rel)
    readme = os.path.join(target, "README.md")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as fh:
            fh.write("# Private store\n\nLodestar keeps ids, counts and pointers in its own "
                     "public history; the text lives here. Every directory below is one "
                     "Lodestar's code writes into.\n\n")
            for rel, why in SCAFFOLD:
                fh.write("- `%s/` — %s\n" % (rel, why))
            fh.write("\nThis repository must be PRIVATE, and every push URL of its checkout must "
                     "be on the one host named as `host` in `sync/private-store.json`; Lodestar "
                     "refuses to write here otherwise (`lib/reckoning.private_only`). A private "
                     "repo on any host is fine.\n")
    wrote_config = None
    if write_config:
        wrote_config = os.path.abspath(os.path.expanduser(write_config))
        skel = config_skeleton()
        skel["root"] = target if not target.startswith(os.path.expanduser("~")) else \
            "~" + target[len(os.path.expanduser("~")):]
        os.makedirs(os.path.dirname(wrote_config) or ".", exist_ok=True)
        with open(wrote_config, "w", encoding="utf-8") as fh:
            json.dump(skel, fh, indent=2)
            fh.write("\n")
    return {"root": target, "created": made, "directories": [rel for rel, _ in SCAFFOLD],
            "config": wrote_config}


def point_config(target: str, config_path: Optional[str] = None,
                 host: Optional[str] = None) -> Dict[str, object]:
    """Route (b): write a config pointing at a store the person already has.

    `host` defaults to the host every push URL of `target` already uses, read from the checkout
    itself — so being pointed at an existing private repo needs no second answer. Every other key
    stays a placeholder: this names WHERE the store is, and never guesses whose addresses, org
    words or data class belong in someone else's boundary.
    """
    target = os.path.abspath(os.path.expanduser(target))
    config_path = os.path.abspath(os.path.expanduser(config_path or boundary.config_path()))
    if not os.path.isdir(target):
        raise NoCheckout("nothing at %s to point at" % target)
    top = reckoning.repo_top(target)
    if top is None:
        raise NoCheckout("%s is not a git checkout; Lodestar's boundary is a repo's push URLs, "
                         "so a plain directory cannot be the store" % target)
    hosts = sorted({_url_host(u) for u in reckoning.push_urls(top)} - {""})
    if host is None:
        if len(hosts) != 1:
            raise Rejected("cannot read one private host from %s: its remotes name %s. Pass the "
                           "host explicitly." % (top, ", ".join(hosts) or "no URL at all"))
        host = hosts[0]
    skel = config_skeleton()
    skel["host"] = host
    skel["root"] = target if not target.startswith(os.path.expanduser("~")) else \
        "~" + target[len(os.path.expanduser("~")):]
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(skel, fh, indent=2)
        fh.write("\n")
    return {"config": config_path, "root": skel["root"], "host": host, "checkout": top,
            "placeholders": [k for k in boundary.DEFAULTS if k not in ("host", "root")]}


def _url_host(url: str) -> str:
    """The host of a git URL, or "" when it has none we can read."""
    url = (url or "").strip()
    if not url or "::" in url:
        return ""
    if "://" in url:
        rest = url.split("://", 1)[1]
        host = rest.split("/", 1)[0]
    elif ":" in url and not url.startswith("/"):
        host = url.split(":", 1)[0]
    else:
        return ""
    return host.rsplit("@", 1)[-1].split(":", 1)[0].lower()


def _safe_dir(base: str, directory: str) -> None:
    os.makedirs(directory, exist_ok=True)
    if not reckoning._contained(directory, reckoning.repo_top(base) or base):
        raise Rejected("%s leaves the private checkout (symlink or nested repo)" % directory)


def _norm(text: str) -> str:
    return " ".join((text or "").split())  # whitespace only: case can carry meaning


def evidence_id(beacon_id: str, quote: str, label: str = "match") -> str:
    """Deterministic on (beacon, judgment, quote): the same quote judged the same way twice is
    one piece of evidence, while a changed judgment (new -> cancelled) is a new one."""
    return "jev_" + hashlib.sha256(("%s\x1f%s\x1f%s" % (beacon_id, label, _norm(quote)))
                                   .encode("utf-8")).hexdigest()[:12]


def ref(evid: str) -> str:
    return "%s%s]" % (ref_open(), evid)


def put_evidence(beacon_id: str, quote: str, note: str, event_id: str = "",
                 pointer: str = "", source: str = "", store: Optional[str] = None,
                 machine_key: Optional[str] = None, day: Optional[str] = None) -> str:
    """Record one piece of evidence in the private store; returns its id. Idempotent on the id."""
    base = root(store)
    evid = evidence_id(beacon_id, quote, state_label(note))
    if evid in load_evidence(base):
        return evid
    day = day or date.today().isoformat()
    path = os.path.join(base, "bearing", "evidence", day,
                        "%s.jsonl" % (machine_key or machine.key()))
    _safe_dir(base, os.path.dirname(path))
    record = {"id": evid, "beacon_id": beacon_id, "date": day, "quote": quote, "note": note,
              "event_id": event_id, "pointer": pointer, "source": source}
    with reckoning._locked(path + ".lock"):
        reckoning._repair_torn(path)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    return evid


def load_evidence(store: Optional[str] = None) -> Dict[str, Dict]:
    try:
        base = os.path.expanduser(store) if store else root(None)
    except Unavailable:
        return {}
    folder = os.path.join(base, "bearing", "evidence")
    out: Dict[str, Dict] = {}
    if not os.path.isdir(folder):
        return out
    for dirpath, dirs, names in sorted(os.walk(folder)):
        dirs.sort()
        for name in sorted(names):
            if not name.endswith(".jsonl"):
                continue
            with open(os.path.join(dirpath, name), encoding="utf-8") as fh:
                lines = fh.read().split("\n")
            for line in lines[:-1]:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                out.setdefault(rec.get("id", ""), rec)
    return out


def expand(segment: str, store: Optional[str] = None,
           cache: Optional[Dict[str, Dict]] = None) -> str:
    """`<date>: [<tag>:jev_x] — state` -> `<date>: "quote" — note`, where the store is readable."""
    if not ref_re().search(segment or ""):
        return segment
    known = cache if cache is not None else load_evidence(store)

    def sub(match):
        rec = known.get(match.group(1))
        if not rec:
            return match.group(0)
        return '"%s"%s' % (rec.get("quote", ""), " — %s" % rec["note"] if rec.get("note") else "")

    text = ref_re().sub(sub, segment)
    # The state label after the reference is redundant once the note is back.
    return re.sub(r'(" — [^—]+) — (new obligation|corrected|cancelled|match)$', r"\1", text)


def mirror(src: str, rel: str, store: Optional[str] = None) -> Optional[str]:
    """Copy a Lodestar-local (gitignored) private-text file into `lodestar-airlock/<rel>` in the
    store. Best-effort: returns the destination, or None when there is no store here."""
    norm = os.path.normpath(rel or "")
    if not rel or os.path.isabs(rel) or norm == ".." or norm.startswith(".." + os.sep):
        return None
    try:
        base = root(store)
        dest = os.path.join(base, "lodestar-airlock", norm)
        _safe_dir(base, os.path.dirname(dest))
    except Unavailable:
        return None
    shutil.copy2(src, dest)
    return dest


def migrate_note(beacon_id: str, note: str, store: Optional[str] = None,
                 keep_opening: bool = True) -> str:
    """Move every quoted evidence segment of a note to the store; return the new note. A
    segment with no quote (a hand-typed opening note) is left as written; a quoted one moves
    wherever it sits. `keep_opening` is accepted for old callers and no longer changes that."""
    from lib import priority
    segments = priority.evidence(note)
    if not segments:
        return note
    out = []
    for seg in segments:
        # A quoted segment moves wherever it sits, even as the opening note: position does
        # not make a quote safe. An unquoted opening note (typed by hand) stays.
        m = re.match(r'^(\d{4}-\d{2}-\d{2}): "(.*?)"(.*)$', seg, re.S)
        if not m or ref_re().search(seg):
            out.append(seg)
            continue
        day, quote = m.group(1), m.group(2)
        why = m.group(3).strip()
        why = why[1:].strip() if why.startswith("—") else why
        evid = put_evidence(beacon_id, quote, why, store=store, day=day)
        out.append("%s: %s — %s" % (day, ref(evid), state_label(why)))
    return "; ".join(out)


def state_label(note: str) -> str:
    low = (note or "").lower()
    for label in ("new obligation", "corrected", "cancelled"):
        if low.startswith(label):
            return label
    return "match"
