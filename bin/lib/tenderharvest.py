"""Tender harvest: receipts into the journal, tickets, Orders and the Companion (design §5, P3).

Design: design/specs/2026-10-25-remote-execution.md §5 ("Harvest", "Board, Companion, Orders",
"Failure becomes a ticket"), with the P0 amendments (refs/tender/*, numeric offsets). The
receipt schema is `lib/tenderreceipt.py`. Deterministic, no model calls; runs as a guarded step
of the sweep (`sync.py`) and by hand as `bin/tender_harvest.py`.

One harvest run:

1. **Read** every `refs/tender/receipts/<target>` tip (a `Channel`: `refresh()`, `refs(prefix)`,
   `read(ref)`; `GitRefs` below, or the issuer's `lib/tenderchannel.GitChannel`). A tip already
   harvested is skipped without reading. An invalid receipt is counted and named, never guessed.
   **Signed first (review H4):** a blob is acted on only when its target is in machines.md and
   `<name>.sig` verifies in `tender-receipt` as `machine-<target>` against the pinned
   `receipt_signers_path()`. Anything else is quarantined to the ledger's `rejected` map (and
   the report, the sweep line and the Companion tile); it never reaches steps 2-5.
2. **Record** each receipt in the machine-local ledger (`<state>/tender/harvest.json`). The
   ledger is what the `tender_receipt` and `tender_recovered` outcome checks read.
3. **Journal**: one `tender` event per (target, id, verdict), ids and tokens only (no prose,
   ruling 5). Deduplicated against the journal itself, so two harvesting machines converge.
4. **Ticket** a failed receipt (`fail`/`refused`/`error`, `on_fail: ticket`): the name is
   templated `<PROJECT>_REPAIR_<ROLE>_<RECIPE>_<REASON>` and checked by `ticketname`, so a repeat of the
   same failure maps to the SAME ticket: it gets a log note (once per receipt) and its check's
   `after` moves to the new failure; a ticket closed earlier is reopened; a ticket he dropped is
   only noted, never reopened. Owner `lukas`, so it is in Orders (tickets feed Orders as tasks).
   Its check is `tender_recovered {target, recipe, after}`: a later `pass` of the same recipe
   on the same target, in `apply` mode.
5. **Close** what is provably done: the resolver (`lib/reconcile.py`) runs over the tickets whose
   check is a tender kind. Only SATISFIED closes, and only as `done`.
6. **Summarise** per machine for the Companion SYNC tile: heard-at, failing recipes, tickets.

Check kinds registered here (closed vocabulary, `lib/outcome.py`):

    {"type": "tender_receipt", "id": "tdr-...", "verdict": "pass"[, "target": "<key>"]}
        SATISFIED when the harvested receipt for `id` (on `target`, or on EVERY target the
        directive named) has exactly `verdict`; NOT_SATISFIED when it has another verdict;
        UNKNOWN when this machine has not harvested it.
    {"type": "tender_recovered", "target": "<key>", "recipe": "<name>", "after": ts}
        SATISFIED when an `apply` receipt of `recipe` on `target` passed after `after`.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

try:
    from lib import outcome, paths, tenderreceipt as tr
except ImportError:  # pragma: no cover
    import outcome  # type: ignore
    import paths  # type: ignore
    import tenderreceipt as tr  # type: ignore

LEDGER = ("tender", "harvest.json")
LOOP = "desktop-remote-access"       # the board loop Tender's design belongs to
PROJECT = "lodestar"
TICKET_OWNER = "lukas"
GIT_TIMEOUT = 90
CHECK_KINDS = ("tender_receipt", "tender_recovered")

#: reason token (before any ':') -> the twist words of the failure ticket's name
REASON_WORDS = {"verify-failed": "UNVERIFIED", "timeout": "TIMED_OUT", "crashed": "CRASHED",
                "needs-grant": "NEEDS_GRANT", "expired": "EXPIRED", "replay": "REPLAYED",
                "bad-signature": "BAD_SIGNATURE", "wrong-namespace": "WRONG_NAMESPACE",
                "off": "SWITCHED_OFF", "not-in-catalog": "NOT_IN_CATALOG"}
VERDICT_WORDS = {"fail": "FAILED", "refused": "REFUSED", "error": "CRASHED"}


# --------------------------------------------------------------------------- reading the refs

class GitRefs(object):
    """A read-only Channel over `refs/tender/receipts/*`, cached in a private bare repo.

    `ls-remote` first; fetch (forced `+` refspec, P0 §4; `--prune` so a deleted ref goes) only
    when a tip moved. Reads the tree at each tip with plumbing; history is ignored."""

    def __init__(self, cache_dir: str, url: str, run=subprocess.run):
        self.dir = cache_dir
        self.url = url
        self.run = run

    def _git(self, *args: str, check: bool = True) -> str:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=20")
        for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            env.pop(var, None)
        p = self.run(["git", "--git-dir", self.dir] + list(args), stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, timeout=GIT_TIMEOUT, env=env)
        out = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else p.stdout
        if check and p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace") if isinstance(p.stderr, bytes) else p.stderr
            raise RuntimeError("git %s: %s" % (args[0], " ".join((err or "").split())[:160]))
        return out or ""

    def refresh(self) -> bool:
        if not os.path.isdir(self.dir):
            os.makedirs(os.path.dirname(self.dir), exist_ok=True)
            self.run(["git", "init", "-q", "--bare", self.dir], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, check=True, timeout=GIT_TIMEOUT)
        try:
            remote = {}
            for line in self._git("ls-remote", self.url, tr.RECEIPTS_PREFIX + "*").splitlines():
                sha, _, ref = line.partition("\t")
                if ref:
                    remote[ref.strip()] = sha.strip()
        except (RuntimeError, subprocess.TimeoutExpired, OSError):
            return False
        if remote == self.refs(tr.RECEIPTS_PREFIX):
            return True
        try:
            self._git("fetch", "-q", "--no-tags", "--prune", self.url,
                      "+%s*:%s*" % (tr.RECEIPTS_PREFIX, tr.RECEIPTS_PREFIX))
        except (RuntimeError, subprocess.TimeoutExpired, OSError):
            return False
        return True

    def refs(self, prefix: str) -> Dict[str, str]:
        if not os.path.isdir(self.dir):
            return {}
        out = self._git("for-each-ref", "--format=%(refname) %(objectname)", prefix, check=False)
        return dict(line.split(" ", 1) for line in out.splitlines() if " " in line)

    def read(self, ref: str) -> Dict[str, bytes]:
        files = {}
        listing = self._git("ls-tree", "-z", "--full-tree", ref)
        for entry in filter(None, listing.split("\0")):
            meta, name = entry.split("\t", 1)
            kind, sha = meta.split()[1:3]
            if kind != "blob":
                continue
            p = self.run(["git", "--git-dir", self.dir, "cat-file", "blob", sha],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=GIT_TIMEOUT)
            if p.returncode == 0:
                files[name] = p.stdout if isinstance(p.stdout, bytes) else p.stdout.encode()
        return files


def default_channel():
    """The issuer's channel when it is installed, else a private receipts-only cache."""
    root = paths.root()
    p = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
                       timeout=30)
    url = p.stdout.strip()
    if not url:
        raise RuntimeError("Lodestar at %s has no origin remote" % root)
    from lib import agent_storage
    return GitRefs(agent_storage.subdir("tender", "harvest.git"), url)


# --------------------------------------------------------------------------- the ledger

def ledger_path() -> str:
    return paths.state_file(*LEDGER)


def read_ledger() -> Dict:
    try:
        with open(ledger_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for k in ("tips", "receipts", "heartbeats", "rejected"):
        if not isinstance(data.get(k), dict):
            data[k] = {}
    return data


@contextlib.contextmanager
def _locked():
    import fcntl
    try:
        from lib import flockwait
    except ImportError:  # pragma: no cover
        import flockwait  # type: ignore
    path = ledger_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a") as lock:
        flockwait.exclusive(lock, "tender harvest", timeout=60)
        try:
            data = read_ledger()

            def save():
                tmp = path + ".tmp.%d" % os.getpid()
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, sort_keys=True, indent=1)
                os.replace(tmp, path)
            yield data, save
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _rkey(target: str, rid: str) -> str:
    return "%s:%s" % (target, rid)


_KEEP = ("id", "target", "targets", "recipe", "mode", "verdict", "reason", "ended_at",
         "on_fail", "ticket", "exit", "issuer")


# --------------------------------------------------------------------------- check kinds

def _receipts() -> Dict[str, Dict]:
    return read_ledger()["receipts"]


def _tender_receipt(spec: Dict, limit: float) -> outcome.Result:
    recs = {k: v for k, v in _receipts().items() if v.get("id") == spec["id"]}
    if not recs:
        return outcome.Result(outcome.UNKNOWN, "receipt %s not harvested on this machine"
                              % spec["id"])
    if spec.get("target"):
        want = [spec["target"]]
    else:
        want = sorted({t for r in recs.values() for t in (r.get("targets") or [r["target"]])})
    for t in want:
        r = recs.get(_rkey(t, spec["id"]))
        if r is None:
            return outcome.Result(outcome.UNKNOWN, "no receipt from %s for %s yet" % (t, spec["id"]))
        if r.get("mode") != "apply":     # a dry run proves nothing was done (LODE-23)
            return outcome.Result(outcome.NOT_SATISFIED, "%s on %s was a %s, not an apply" % (
                spec["id"], t, r.get("mode") or "?"))
        if r.get("verdict") != spec["verdict"]:
            return outcome.Result(outcome.NOT_SATISFIED, "%s on %s: %s (%s), not %s" % (
                spec["id"], t, r.get("verdict"), r.get("reason") or "-", spec["verdict"]))
    return outcome.Result(outcome.SATISFIED, "%s receipted %s on %s" % (
        spec["id"], spec["verdict"], ", ".join(want)))


def _tender_recovered(spec: Dict, limit: float) -> outcome.Result:
    after = tr.parse_ts(spec["after"])
    heard = False
    for r in _receipts().values():
        if r.get("target") != spec["target"] or r.get("recipe") != spec["recipe"]:
            continue
        heard = True
        try:
            when = tr.parse_ts(r.get("ended_at"))
        except tr.Invalid:
            continue
        if r.get("verdict") == "pass" and r.get("mode") == "apply" and when > after:
            return outcome.Result(outcome.SATISFIED, "%s passed on %s at %s (%s)" % (
                spec["recipe"], spec["target"], r["ended_at"], r["id"]))
    if not heard and not read_ledger().get("at"):
        return outcome.Result(outcome.UNKNOWN, "no Tender harvest has run on this machine")
    return outcome.Result(outcome.NOT_SATISFIED, "no passing %s on %s since %s" % (
        spec["recipe"], spec["target"], spec["after"]))


def _is_verdict(v) -> bool:
    return v in tr.VERDICTS


def _is_recipe(v) -> bool:
    return isinstance(v, str) and bool(re.match(r"^[a-z][a-z0-9-]{0,40}$", v))


def _is_ts(v) -> bool:
    return tr.is_ts(v)


outcome.register_check("tender_receipt", {"id": tr.valid_id, "verdict": _is_verdict},
                       _tender_receipt, optional={"target": tr.valid_key}, local=True)
outcome.register_check("tender_recovered", {"target": tr.valid_key, "recipe": _is_recipe,
                                            "after": _is_ts}, _tender_recovered, local=True)


# --------------------------------------------------------------------------- names and text

def _words(text: str) -> List[str]:
    return [w for w in re.split(r"[^A-Z0-9]+", (text or "").upper()) if w]


def reason_words(receipt: Dict) -> List[str]:
    token = (receipt.get("reason") or "").split(":", 1)[0]
    if token in REASON_WORDS:
        return REASON_WORDS[token].split("_")
    return _words(token)[:2] or [VERDICT_WORDS.get(receipt.get("verdict"), "FAILED")]


def ticket_name(receipt: Dict, role: str) -> str:
    """`<PROJECT>_REPAIR_<ROLE>_<RECIPE>_<REASON>`, shortened to the ticket-name rules by
    dropping recipe words from the end, then reason words.

    `PROJECT_VERB_INTENTION_TWIST` (lib/ticketname.py): slot 1 is Tender's project, slot 2 the
    verb REPAIR, then the machine and recipe it set out to repair, then the failure as the twist.
    ⚠️ The project and the verb moved to the front on 2026-11-05, so a name minted before that
    (`DESKTOP_RUN_REPAIR_UNVERIFIED`) no longer matches the one minted now — measured that day,
    no tender repair ticket existed in any home and no ledger receipt had filed one, so nothing
    re-filed. Still deterministic: the same (role, recipe, reason) always yields the same name,
    which is the dedupe key."""
    from lib import ticketname
    project = ticketname.slot_for(PROJECT) or ticketname.THROWAWAY_SLOTS[0]
    head = [project, "REPAIR"] + (_words(role)[:1] or ["MACHINE"])
    recipe = _words(receipt.get("recipe"))
    reason = reason_words(receipt)
    while True:
        name = "_".join(head + recipe + reason)
        if not ticketname.problems(name):
            return name
        if len(recipe) > 1:
            recipe = recipe[:-1]
        elif len(reason) > 1:
            reason = reason[:1]
        else:
            return "_".join(head + ["TENDER", "FAILED"])


def _mark(receipt: Dict) -> str:
    return "receipt `%s`" % _rkey(receipt["target"], receipt["id"])


def _line(receipt: Dict, role: str) -> str:
    return "- %s: %s %s on %s (%s), %s at %s%s" % (
        _mark(receipt), receipt["recipe"], receipt["mode"], role, receipt["target"],
        receipt["verdict"] + (" `%s`" % receipt["reason"] if receipt.get("reason") else ""),
        receipt["ended_at"], (", directive cited %s" % receipt["ticket"])
        if receipt.get("ticket") else "")


def recovered_check(receipt: Dict) -> Dict:
    return {"type": "tender_recovered", "target": receipt["target"],
            "recipe": receipt["recipe"], "after": receipt["ended_at"]}


# --------------------------------------------------------------------------- side effects

def _journalled(receipt: Dict) -> bool:
    """True when the journal already holds this (target, id, verdict): harvest on any machine
    converges on one event, whichever harvested first."""
    try:
        day = tr.parse_ts(receipt["ended_at"]).date()
    except tr.Invalid:
        day = None
    root = paths.journal_dir()
    try:
        days = sorted(os.listdir(root))
    except OSError:
        return False
    if day:
        floor = (day - timedelta(days=2)).isoformat()
        days = [d for d in days if d >= floor]
    for d in days:
        folder = os.path.join(root, d)
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    ev = json.load(fh)
            except (OSError, ValueError):
                continue
            if (ev.get("event") == "tender" and ev.get("tender_id") == receipt["id"]
                    and ev.get("target") == receipt["target"]
                    and ev.get("verdict") == receipt["verdict"]):
                return True
    return False


def journal_event(receipt: Dict, ticket: str = "") -> Optional[str]:
    if _journalled(receipt):
        return None
    from lib import journal
    extra = {"tender_id": receipt["id"], "target": receipt["target"],
             "recipe": receipt["recipe"], "mode": receipt["mode"],
             "verdict": receipt["verdict"], "reason": receipt.get("reason") or "",
             "ended_at": receipt["ended_at"]}
    if ticket:
        extra["ticket"] = ticket
    return journal.append(LOOP, "tender", extra=extra)


def file_failure(receipt: Dict, role: str, root: Optional[str] = None,
                 push: bool = True) -> Tuple[str, str]:
    """File or update the repair ticket for a failed receipt. Returns (ticket id, action) where
    action is new / noted / reopened / unchanged / dropped-noted / pending (claimed elsewhere,
    not pulled yet: retried next harvest)."""
    from lib import tickets as tk
    name = ticket_name(receipt, role)
    line = _line(receipt, role)
    check = outcome.encode(recovered_check(receipt))
    try:
        t, _ = tk.find(name, root)
    except tk.Refused:
        t = None
    if t is None:
        body = ("Tender receipt failure, filed by the harvest (lib/tenderharvest.py). Closes "
                "itself when `%s` next passes on %s (outcome check `tender_recovered`).\n\n%s\n"
                % (receipt["recipe"], role, line))
        title = "Tender: %s failed on %s (%s)" % (
            receipt["recipe"], role, receipt.get("reason") or receipt["verdict"])
        try:
            tid, _, _ = tk.create(PROJECT, title, "repair", body, owner=TICKET_OWNER,
                                  source="agent", root=root, push=push, name=name, check=check)
        except tk.Refused as exc:
            if "already claimed" in str(exc) or "already exists" in str(exc):
                return name, "pending"
            raise
        return tid, "new"
    if _mark(receipt) in t.get("_body", ""):
        return name, "unchanged"
    status = t.get("status")
    if status == "dropped":          # his word ended it: note the repeat, never reopen
        tk.update(name, "note tender failure again", root, push, body_append=line)
        return name, "dropped-noted"
    tk.update(name, "note tender failure again", root, push, body_append=line, check=check)
    if status == "done":
        tk.move(name, "open", why="tender failure again: %s" % _rkey(receipt["target"],
                                                                     receipt["id"]),
                root=root, push=push)
        return name, "reopened"
    return name, "noted"


class _TenderTickets(object):
    """The tickets store narrowed to items whose check is a tender kind."""

    def __new__(cls, root=None, push=True):
        from lib import outcome_stores

        class Narrow(outcome_stores.TicketsStore):
            def items(self, include_closed=False):
                for it in super().items(include_closed):
                    if (it.check or {}).get("type") in CHECK_KINDS:
                        yield it
        return Narrow(root=root, push=push)


def close_satisfied(root: Optional[str] = None, push: bool = True, dry_run: bool = False):
    """The resolver over tender-checked tickets: only SATISFIED closes, only as done."""
    from lib import reconcile
    return reconcile.run(store_objs=[_TenderTickets(root, push)], use_cache=False,
                         dry_run=dry_run)


# --------------------------------------------------------------------------- the harvest

def receipt_signers_path() -> str:
    """The pinned machine keys receipts verify against (H4): an allowed_signers file, one
    `machine-<key> namespaces="tender-receipt" <pubkey>` line per target, pinned at that
    target's bootstrap like the target pins the issuer keys. TENDER_RECEIPT_SIGNERS overrides."""
    env = os.environ.get("TENDER_RECEIPT_SIGNERS")
    if env:
        return env
    from lib import agent_storage
    return os.path.join(agent_storage.root(), "tender", "receipt_signers")


def pin_on_first_sight(signers: str, target: str, files: Dict[str, bytes], signer) -> bool:
    """TOFU (design/specs/2026-10-27-tender-low-maintenance-security.md #7, D3): a target with
    no pinned receipt key whose ref carries `machine.pub` and a heartbeat that key signed gets
    that key pinned, one line appended. A target already pinned is never re-pinned: a different
    key then fails `signature_problem` and is quarantined. True when a line was added."""
    import tempfile
    princ = tr.principal(target)
    try:
        with open(signers, encoding="utf-8") as fh:
            if any(ln.split(None, 1)[:1] == [princ] for ln in fh):
                return False
    except FileNotFoundError:
        pass
    parts = (files.get(tr.MACHINE_PUB) or b"").decode("utf-8", "replace").split()
    if len(parts) < 2 or not re.match(r"^(ssh|ecdsa|sk)-\S+$", parts[0]) or not re.match(
            r"^[A-Za-z0-9+/=]+$", parts[1]) or tr.HEARTBEAT not in files:
        return False
    line = '%s namespaces="%s" %s %s\n' % (princ, tr.NAMESPACE, parts[0], parts[1])
    with tempfile.TemporaryDirectory(prefix="tender-tofu-") as tmp:
        probe = os.path.join(tmp, "signers")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write(line)
        if tr.signature_problem(files, tr.HEARTBEAT, target, probe, signer):
            return False
    os.makedirs(os.path.dirname(os.path.abspath(signers)), exist_ok=True)
    with open(signers, "a", encoding="utf-8") as fh:
        fh.write(line)
    return True


def _signer():
    try:
        from lib import tendersign
    except ImportError:  # pragma: no cover
        import tendersign  # type: ignore
    return tendersign.default()


def _reject(led: Dict, rep: Dict, target: str, name: str, data: bytes, why: str,
            now: datetime, dry_run: bool) -> None:
    """Quarantine: a visible 'rejected' record (ledger, report, Companion count), never a
    receipt, a journal event, a ticket or a close."""
    import hashlib
    rep["rejected"].append("%s/%s: %s" % (target, name, why))
    if not dry_run:
        led["rejected"][_rkey(target, name)] = {
            "target": target, "name": name, "why": why,
            "sha256": hashlib.sha256(data).hexdigest(), "at": now.isoformat(timespec="seconds")}


def _roles() -> Dict[str, str]:
    from lib import machine
    try:
        return machine.roles()
    except Exception:  # noqa: BLE001 - a missing machines.md only costs the friendly name
        return {}


def harvest(channel=None, refresh: bool = True, dry_run: bool = False,
            root: Optional[str] = None, push: bool = True, now: Optional[datetime] = None
            ) -> Dict:
    """One harvest pass. Returns a report dict (counts, problems, tickets, closed)."""
    now = now or datetime.now().astimezone()
    rep = {"refs": 0, "new": 0, "invalid": [], "rejected": [], "journal": 0, "tickets": [],
           "closed": [], "errors": [], "reachable": True}
    channel = channel if channel is not None else default_channel()
    if refresh:
        rep["reachable"] = bool(channel.refresh())
    roles = _roles()
    tips = channel.refs(tr.RECEIPTS_PREFIX)
    rep["refs"] = len(tips)
    signers = receipt_signers_path()
    signer = _signer()
    with _locked() as (led, save):
        fresh: List[Dict] = []
        for ref, sha in sorted(tips.items()):
            target = ref[len(tr.RECEIPTS_PREFIX):]
            if led["tips"].get(ref) == sha:
                continue
            files = channel.read(ref)
            if target.lower() in roles and not dry_run:
                pin_on_first_sight(signers, target, files, signer)
            for name, data in sorted(files.items()):
                if name.endswith(tr.SIG_SUFFIX) or not name.endswith(".json"):
                    continue
                # H4: signed first. Nothing below runs for a blob its machine did not sign.
                why = None
                if target.lower() not in roles:
                    why = "target %s is not in machines.md" % target
                if why is None:
                    why = tr.signature_problem(files, name, target, signers, signer)
                if why is not None:
                    _reject(led, rep, target, name, data, why, now, dry_run)
                    continue
                led["rejected"].pop(_rkey(target, name), None)
                if name == tr.HEARTBEAT:
                    try:
                        led["heartbeats"][target] = tr.parse(data, "heartbeat")
                    except tr.Invalid as exc:
                        rep["invalid"].append("%s/%s: %s" % (target, name, exc))
                    continue
                try:
                    r = tr.parse(data)
                except tr.Invalid as exc:
                    rep["invalid"].append("%s/%s: %s" % (target, name, exc))
                    continue
                if r["target"] != target or name != r["id"] + ".json":
                    rep["invalid"].append("%s/%s: names target %s, id %s" % (
                        target, name, r["target"], r["id"]))
                    continue
                key = _rkey(target, r["id"])
                prev = led["receipts"].get(key) or {}
                kept = {k: r.get(k) for k in _KEEP}
                if {k: prev.get(k) for k in _KEEP} == kept and prev.get("done"):
                    continue
                kept["done"] = False
                kept["ticket_filed"] = prev.get("ticket_filed", "")
                led["receipts"][key] = kept
                fresh.append(kept)
            if not dry_run:
                led["tips"][ref] = sha
        rep["new"] = len(fresh)
        for r in sorted(fresh, key=lambda x: (x.get("ended_at") or "", x["id"])):
            role = roles.get(r["target"].lower(), r["target"])
            ticket = ""
            try:
                if r["verdict"] in tr.FAILED and r.get("on_fail", "ticket") == "ticket":
                    if dry_run:
                        rep["tickets"].append("would file %s" % ticket_name(r, role))
                    else:
                        ticket, action = file_failure(r, role, root, push)
                        rep["tickets"].append("%s %s" % (action, ticket))
                        if action == "pending":
                            continue           # retried next harvest: done stays False
                        r["ticket_filed"] = ticket
                if not dry_run and journal_event(r, ticket):
                    rep["journal"] += 1
                if not dry_run:
                    r["done"] = True
            except Exception as exc:  # noqa: BLE001 - one receipt never stops the others
                rep["errors"].append("%s: %s: %s" % (_rkey(r["target"], r["id"]),
                                                     type(exc).__name__, str(exc)[:120]))
        if not dry_run:
            for k in [k for k, v in led["receipts"].items() if not v.get("done")]:
                led["tips"].pop(tr.receipts_ref(led["receipts"][k]["target"]), None)
            led["at"] = now.isoformat(timespec="seconds")
            led["summary"] = summarise(led, roles)
            save()
    try:
        cr = close_satisfied(root, push, dry_run)
        rep["closed"] = list(cr.closed)
        rep["errors"] += list(cr.errors)
    except Exception as exc:  # noqa: BLE001
        rep["errors"].append("resolver: %s: %s" % (type(exc).__name__, str(exc)[:120]))
    return rep


def summarise(led: Dict, roles: Optional[Dict[str, str]] = None) -> Dict[str, Dict]:
    """Per target: role, heard_at (latest heartbeat or receipt), and the recipes whose LATEST
    receipt failed, with the ticket each failure filed. What the Companion SYNC tile reads."""
    roles = roles or {}
    out: Dict[str, Dict] = {}
    latest: Dict[Tuple[str, str], Dict] = {}
    for r in led.get("receipts", {}).values():
        t = r.get("target") or "?"
        m = out.setdefault(t, {"role": roles.get(t.lower(), t), "heard_at": "", "failing": []})
        if (r.get("ended_at") or "") > m["heard_at"]:
            m["heard_at"] = r["ended_at"]
        k = (t, r.get("recipe") or "")
        if (r.get("ended_at") or "") >= (latest.get(k, {}).get("ended_at") or ""):
            latest[k] = r
    for t, hb in led.get("heartbeats", {}).items():
        m = out.setdefault(t, {"role": roles.get(t.lower(), t), "heard_at": "", "failing": []})
        if (hb.get("at") or "") > m["heard_at"]:
            m["heard_at"] = hb["at"]
        if "pending" in hb:
            m["pending"] = hb.get("pending")
        if hb.get("off"):
            m["off"] = True
    for rj in led.get("rejected", {}).values():
        t = rj.get("target") or "?"
        m = out.setdefault(t, {"role": roles.get(t.lower(), t), "heard_at": "", "failing": []})
        m["rejected"] = m.get("rejected", 0) + 1
    for (t, recipe), r in sorted(latest.items()):
        if r.get("verdict") in tr.FAILED:
            out[t]["failing"].append({"recipe": recipe, "id": r["id"], "verdict": r["verdict"],
                                      "reason": r.get("reason") or "",
                                      "ticket": r.get("ticket_filed") or ""})
    return out


def summary() -> Dict[str, Dict]:
    """The last harvest's per-machine summary ({} when no harvest has run here)."""
    return read_ledger().get("summary") or {}


def sweep_step(dry_run: bool = False) -> Optional[str]:
    """The sweep's call: one harvest, one log line. Never raises."""
    try:
        rep = harvest(dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        return "tender harvest: failed, ignored: %s: %s" % (type(exc).__name__, str(exc)[:120])
    if not (rep["new"] or rep["invalid"] or rep["rejected"] or rep["errors"] or rep["closed"]):
        return None if rep["reachable"] else "tender harvest: receipts remote unreachable"
    return "tender harvest: %d new receipt(s), %d journalled, tickets [%s], closed %d%s%s" % (
        rep["new"], rep["journal"], ", ".join(rep["tickets"]), len(rep["closed"]),
        (", %d invalid" % len(rep["invalid"]) if rep["invalid"] else "") +
        (", %d REJECTED (unsigned or badly signed)" % len(rep["rejected"])
         if rep["rejected"] else ""),
        ", errors: %s" % "; ".join(rep["errors"])[:200] if rep["errors"] else "")
