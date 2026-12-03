"""Tender receipts: the schema a target writes and the issuing side harvests (design §5).

Design: design/specs/2026-10-25-remote-execution.md §5, as amended by
design/specs/2026-10-26-tender-p0-measurements.md. Stdlib only, Python 3.9, imports nothing
from Lodestar, so the bootloader (which does not exist yet) can write receipts with `make()` and
the harvest (`lib/tenderharvest.py`) reads them with `parse()` from the same definition.

**Where.** One orphan ref per target, single writer: `refs/tender/receipts/<target-key>` (NOT
`refs/heads/...`, P0 §1). The tree at the tip is the whole state, history is ignored:

    <directive-id>.json      one receipt per directive this target handled (latest attempt)
    heartbeat.json           written every run, so "not heard since X" is measurable

**A receipt** (schema 1). Required keys and their types are checked by `problems()`; extra keys
are allowed (later phases add fields) and ignored by the harvest:

    {"schema": 1, "kind": "receipt",
     "id": "tdr-20261025-1712-desktop-recover-7f3a",   directive id
     "target": "mt-000000",                             the machine that ran it (= ref name)
     "targets": ["mt-000000"],                          the directive's full target list
     "recipe": "run-rewrite-recover", "mode": "apply" | "dry-run",
     "catalog": "sha256:...", "issuer": "<signing machine key>",
     "ticket": "LODE-21" | "",                          the ticket the directive cited
     "on_fail": "ticket" | "none",                      copied from the directive
     "started_at": ts | null, "ended_at": ts,           numeric UTC offsets only (P0 §3)
     "exit": int | null,
     "verdict": "pass" | "fail" | "refused" | "error",
     "reason": "" | token,                              why, as a token (below); "" on pass
     "footprint": {"before": {...}, "after": {...}}, "snapshot": path | null,
     "summary": {...},                                   short, structured, never prose
     "log": {"sha256": "...", "path": "..."} | null}

`verdict`: **pass** = the recipe's `verify` postcondition held (dry run: the plan and its
preconditions held); **fail** = it ran and `verify` did not hold; **refused** = never ran
(expired, already seen, wrong target, bad signature, namespace not allowed, kill switch);
**error** = it crashed or hit its timeout. `reason` is a lower-case token, optionally
`<token>:<detail>` (`verify-failed`, `timeout`, `crashed`, `expired`, `replay`, `bad-signature`,
`needs-grant:<service>`, ...). It is a token, not a sentence: receipts land on github.com.

**A heartbeat**: `{"schema": 1, "kind": "heartbeat", "target", "at", "version", "slot",
"off": bool, "last_fetch": ts|null, "pending": int}` (only target/at/kind/schema required).
"""

import json
import re
from datetime import datetime
from typing import Dict, List, Optional

SCHEMA = 1
RECEIPTS_PREFIX = "refs/tender/receipts/"
HEARTBEAT = "heartbeat.json"
#: The machine's public receipt key, published beside the heartbeat (pinned by the harvester
#: on first sight; a later different key is refused, never re-pinned).
MACHINE_PUB = "machine.pub"
VERDICTS = ("pass", "fail", "refused", "error")
FAILED = ("fail", "refused", "error")
MODES = ("apply", "dry-run")
ON_FAIL = ("ticket", "none")

_ID = re.compile(r"^tdr-\d{8}-\d{4}-[a-z0-9-]{1,60}-[0-9a-f]{4}$")
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_NAME = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
#: The detail after ':' admits no dot (review M7): `needs-grant:fda` passes, a hostname such as
#: `needs-grant:host.internal.example.org` does not reach github.com.
_REASON = re.compile(r"^[a-z][a-z0-9-]{0,40}(:[A-Za-z0-9_-]{1,40})?$")
#: Fractions of exactly 3 or 6 digits only: Python 3.9's fromisoformat rejects any other
#: count with a ValueError (review M1).
_TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d{3}|\.\d{6})?)?[+-]\d\d:\d\d$")


#: Review H4: every receipt and heartbeat blob `<name>` carries `<name>.sig`, an
#: `ssh-keygen -Y sign` by the reporting machine's own key in this namespace, principal
#: `machine-<target key>`. The harvest verifies against its pinned receipt signers before it
#: records, journals, files or closes anything.
NAMESPACE = "tender-receipt"
SIG_SUFFIX = ".sig"


class Invalid(ValueError):
    """A receipt or heartbeat that does not match the schema."""


def principal(target: str) -> str:
    """The allowed_signers principal of `target`'s machine key: one key, one machine, so a key
    pinned for A can never vouch for B."""
    return "machine-%s" % target


def signature_problem(files: Dict[str, bytes], name: str, target: str, signers_path: str,
                      signer) -> Optional[str]:
    """Why blob `name` on `target`'s receipts ref is not signed by `target`'s pinned machine
    key in NAMESPACE, or None when it is. `signer` is a tendersign.Signer (passed in: this
    module imports nothing from Lodestar). The namespace is this module's policy, never read
    from the blob."""
    sig = files.get(name + SIG_SUFFIX)
    if not sig:
        return "no signature (%s%s missing)" % (name, SIG_SUFFIX)
    if not signers_path or not _exists(signers_path):
        return "no pinned receipt signers at %s" % (signers_path or "(unset)")
    if not signer.verify(files[name], sig, signers_path, principal(target), NAMESPACE):
        return "bad signature: not %s's pinned key in %s" % (target, NAMESPACE)
    return None


def _exists(path: str) -> bool:
    import os
    return os.path.isfile(path)


def receipts_ref(target: str) -> str:
    return RECEIPTS_PREFIX + target


def valid_id(text) -> bool:
    return isinstance(text, str) and bool(_ID.match(text))


def valid_key(text) -> bool:
    return isinstance(text, str) and bool(_KEY.match(text))


def parse_ts(text) -> datetime:
    """An aware datetime from a numeric-offset ISO timestamp. `Z`, `+HHMM` and naive times
    are refused (P0 §3: the Laptop's Python 3.9 `fromisoformat` rejects `Z`)."""
    if not isinstance(text, str) or not _TS.match(text):
        raise Invalid("timestamp %r is not ISO-8601 with a numeric +HH:MM offset" % (text,))
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:  # M1: e.g. an out-of-range field; Invalid, never ValueError
        raise Invalid("timestamp %r: %s" % (text, exc))


def is_ts(text) -> bool:
    try:
        parse_ts(text)
        return True
    except (Invalid, ValueError):  # M1: never let a malformed time escape as ValueError
        return False


def problems(d) -> List[str]:
    """Why `d` is not a schema-1 receipt; [] when it is."""
    if not isinstance(d, dict):
        return ["receipt is not a JSON object"]
    out = []
    if d.get("schema") != SCHEMA:
        out.append("schema %r is not %d" % (d.get("schema"), SCHEMA))
    if d.get("kind", "receipt") != "receipt":
        out.append("kind %r is not receipt" % d.get("kind"))
    if not valid_id(d.get("id")):
        out.append("bad id %r" % d.get("id"))
    if not valid_key(d.get("target")):
        out.append("bad target %r" % d.get("target"))
    targets = d.get("targets", [d.get("target")])
    if not (isinstance(targets, list) and targets and all(valid_key(t) for t in targets)):
        out.append("bad targets %r" % (targets,))
    elif d.get("target") not in targets:
        out.append("target %r is not among targets" % d.get("target"))
    if not (isinstance(d.get("recipe"), str) and _NAME.match(d["recipe"])):
        out.append("bad recipe %r" % d.get("recipe"))
    if d.get("mode") not in MODES:
        out.append("mode %r not in %s" % (d.get("mode"), "/".join(MODES)))
    if d.get("verdict") not in VERDICTS:
        out.append("verdict %r not in %s" % (d.get("verdict"), "/".join(VERDICTS)))
    reason = d.get("reason", "")
    if not isinstance(reason, str) or (reason and not _REASON.match(reason)):
        out.append("reason %r is not a token" % (reason,))
    elif d.get("verdict") in FAILED and not reason:
        out.append("a %s receipt needs a reason" % d.get("verdict"))
    if not is_ts(d.get("ended_at")):
        out.append("ended_at %r is not a numeric-offset timestamp" % d.get("ended_at"))
    if d.get("started_at") is not None and not is_ts(d.get("started_at")):
        out.append("started_at %r is not a numeric-offset timestamp" % d.get("started_at"))
    if d.get("exit") is not None and not (isinstance(d["exit"], int)
                                         and not isinstance(d["exit"], bool)):
        out.append("exit %r is not an integer" % (d.get("exit"),))
    if d.get("on_fail", "ticket") not in ON_FAIL:
        out.append("on_fail %r not in %s" % (d.get("on_fail"), "/".join(ON_FAIL)))
    ticket = d.get("ticket", "")
    if not isinstance(ticket, str) or (ticket and not re.match(r"^[A-Z0-9_-]{3,60}$", ticket)):
        out.append("bad ticket %r" % (ticket,))
    return out + hash_problems(d)


_KEYED = re.compile(r"^hmac-sha256:[0-9a-f]{32}$")


def hash_problems(d: Dict) -> List[str]:
    """GPT target review §5 MEDIUM: a hash of command params or output is published only
    KEYED (`hmac-sha256:`, per-machine key: a guessable secret cannot be enumerated from it),
    and an output digest says how much it covers (`bytes` produced, `kept`, `truncated`), so a
    digest over a capped prefix is never read as a digest of the whole output."""
    out = []
    log, summary = d.get("log"), d.get("summary")
    for where, block in (("log", log), ("summary", summary)):
        if isinstance(block, dict):
            for k in block:
                if k == "sha256" or str(k).endswith("_sha256"):
                    out.append("%s.%s is an unkeyed hash; publish a keyed digest" % (where, k))
    if isinstance(log, dict) and "digest" in log and not (
            isinstance(log["digest"], str) and _KEYED.match(log["digest"])):
        out.append("log.digest %r is not hmac-sha256:<32 hex>" % (log.get("digest"),))
    if isinstance(summary, dict):
        cd = summary.get("command_digest")
        if cd is not None and not (isinstance(cd, str) and _KEYED.match(cd)):
            out.append("summary.command_digest %r is not hmac-sha256:<32 hex>" % (cd,))
        outputs = summary.get("output")
        if outputs is not None:
            if not isinstance(outputs, dict):
                out.append("summary.output is not an object")
                outputs = {}
            for name, rep in outputs.items():
                ok = isinstance(rep, dict) and all(
                    isinstance(rep.get(f), int) and not isinstance(rep.get(f), bool)
                    and rep[f] >= 0 for f in ("bytes", "kept")) and \
                    isinstance(rep.get("truncated"), bool) and \
                    isinstance(rep.get("digest"), str) and bool(_KEYED.match(rep["digest"]))
                if not ok:
                    out.append("summary.output.%s needs bytes, kept, truncated and a keyed"
                               " digest" % name)
                elif rep["kept"] > rep["bytes"] or rep["truncated"] != (rep["bytes"] >
                                                                        rep["kept"]):
                    out.append("summary.output.%s: truncated must be bytes > kept" % name)
    return out


def heartbeat_problems(d) -> List[str]:
    if not isinstance(d, dict):
        return ["heartbeat is not a JSON object"]
    out = []
    if d.get("schema") != SCHEMA or d.get("kind") != "heartbeat":
        out.append("not a schema-%d heartbeat" % SCHEMA)
    if not valid_key(d.get("target")):
        out.append("bad target %r" % d.get("target"))
    if not is_ts(d.get("at")):
        out.append("at %r is not a numeric-offset timestamp" % d.get("at"))
    return out


def parse(data: bytes, kind: str = "receipt") -> Dict:
    """A validated receipt (or heartbeat) from the bytes on the ref. Invalid names every problem."""
    try:
        d = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise Invalid("not JSON: %s" % str(exc)[:80])
    probs = heartbeat_problems(d) if kind == "heartbeat" else problems(d)
    if probs:
        raise Invalid("; ".join(probs))
    return d


def make(directive: Dict, target: str, verdict: str, ended_at: str, reason: str = "",
         started_at: Optional[str] = None, exit: Optional[int] = None, **extra) -> Dict:
    """A receipt for `directive` on `target` (the bootloader's writer). Raises Invalid."""
    d = {"schema": SCHEMA, "kind": "receipt", "id": directive.get("id"), "target": target,
         "targets": list(directive.get("targets") or [target]),
         "recipe": directive.get("recipe"), "mode": directive.get("mode", "apply"),
         "catalog": directive.get("catalog", ""),
         "ticket": (directive.get("approval") or {}).get("ticket", "") or "",
         "on_fail": directive.get("on_fail", "ticket"), "started_at": started_at,
         "ended_at": ended_at, "exit": exit, "verdict": verdict, "reason": reason}
    d.update(extra)
    probs = problems(d)
    if probs:
        raise Invalid("; ".join(probs))
    return d


def encode(d: Dict) -> bytes:
    """Canonical bytes for the ref: sorted keys, UTF-8, one trailing newline."""
    return (json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            + "\n").encode("utf-8")
