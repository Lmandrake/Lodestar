"""The resolver: enforce before surfacing, over every registered store (2026-10-22).

One pass = for every store in the outcome registry (`lib/outcome.py`), every LIVE item whose
`check` is a real spec (not a gap) is evaluated (cached per spec); the verdict is recorded;
a SATISFIED verdict on a closable item closes it as DONE through the store's own verb, guarded
by the version token read before the check ran (a store that changed meanwhile is skipped,
never forced). Run it before any reminder is composed: session start, `handoff.py --wake`,
the Bearing cycle, Orders.

After the stores, every registered PASS runs (`register_pass`): the standing-decisions engine
(`lib/standing.py`) is the first, applying only rules Lukas approved with his words; every
other rule is a dry run that is reported, never acted on.

What it never does: drop, cancel, lapse, or end a standing watch by inference. Only
SATISFIED closes, and only for a closure-grade check (`store.may_close`: a fact-grade kind such
as path_exists or git_contains, or a reply-check on a non-reply obligation, is reported as
"satisfied but not closable", never closed); a cached SATISFIED is re-measured before closing,
and every close carries `outcome.CHECKER_VERSION` in its `by` (LODE-23); NOT_SATISFIED and UNKNOWN are recorded; a store that cannot be read is
reported as unavailable, never as "nothing open". This module knows no store by name: it walks
`outcome.stores()`, so a new store is reconciled the moment it is registered.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

try:
    from lib import outcome
except ImportError:  # pragma: no cover
    import outcome  # type: ignore


@dataclass
class Report:
    closed: List[str] = field(default_factory=list)
    stale: List[str] = field(default_factory=list)
    unknown: List[str] = field(default_factory=list)
    not_satisfied: int = 0
    satisfied_unclosable: List[str] = field(default_factory=list)
    checked: int = 0
    cached: int = 0
    gaps: int = 0
    unchecked: int = 0
    deferred: int = 0
    unavailable: Dict[str, str] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    passes: List[str] = field(default_factory=list)
    decided: int = 0

    def lines(self, verbose: bool = False) -> List[str]:
        out = list(self.closed)
        out += ["skipped (changed while checking): %s" % s for s in self.stale]
        out += ["satisfied but not closable here: %s" % s for s in self.satisfied_unclosable]
        if verbose:
            out += ["verification unavailable: %s" % u for u in self.unknown]
            out += ["store unavailable: %s (%s)" % kv for kv in sorted(self.unavailable.items())]
            out.append("checked %d (%d cached): %d closed, %d not satisfied, %d unknown; "
                       "%d gap(s), %d without any check%s" % (
                           self.checked, self.cached, len(self.closed), self.not_satisfied,
                           len(self.unknown), self.gaps, self.unchecked,
                           "; %d deferred (budget)" % self.deferred if self.deferred else ""))
        out += self.passes
        out += self.errors
        return out


#: Passes run after the stores: (name, fn(report, dry_run, names) -> None). A pass that raises
#: is reported as an error; it never stops the resolver.
_PASSES: List = []


def register_pass(name: str, fn) -> None:
    if all(n != name for n, _ in _PASSES):
        _PASSES.append((name, fn))


def _standing_pass(rep: "Report", dry_run: bool, names) -> None:
    if names is not None and "reckoning" not in names:
        return
    try:
        from lib import standing, privatestore
    except ImportError:  # pragma: no cover
        import standing  # type: ignore
        import privatestore  # type: ignore
    try:
        srep = standing.run(dry_run=dry_run)
    except privatestore.Unavailable as e:
        rep.unavailable["standing"] = str(e)[:80]
        return
    rep.decided += len(srep.applied)
    rep.passes += srep.lines()


register_pass("standing", _standing_pass)


def _by() -> str:
    try:
        from lib import machine
        return "%s/reconcile" % machine.key()
    except Exception:  # noqa: BLE001
        return "reconcile"


def run(names: Optional[Iterable[str]] = None, budget_s: Optional[float] = None,
        use_cache: bool = True, dry_run: bool = False, by: Optional[str] = None,
        now: Optional[datetime] = None, store_objs: Optional[Iterable] = None,
        run_passes: bool = True) -> Report:
    """One resolver pass over the named stores (default: every registered store), or over
    explicit `store_objs` (a caller holding a configured adapter, e.g. a test ledger root)."""
    rep = Report()
    names = list(names) if names is not None else None
    by = "%s [%s]" % (by or _by(), outcome.CHECKER_VERSION)
    now = now or datetime.now(timezone.utc)
    deadline = time.monotonic() + budget_s if budget_s else None
    for store in (list(store_objs) if store_objs is not None else outcome.stores(names)):
        try:
            items = list(store.items())
        except Exception as e:  # noqa: BLE001 - one store failing never stops the others
            rep.unavailable[store.name] = "%s: %s" % (type(e).__name__, str(e)[:80])
            continue
        for it in items:
            if not it.live:
                continue
            if it.check is None:
                rep.unchecked += 0 if store.intrinsic else 1
                continue
            if outcome.is_gap(it.check):
                rep.gaps += 1
                continue
            if deadline is not None and time.monotonic() >= deadline:
                rep.deferred += 1
                continue
            res = outcome.evaluate(it.check, use_cache=use_cache, now=now,
                                   allow_cmd=store.trusted_cmd_ok,
                                   limit=max(1.0, deadline - time.monotonic())
                                   if deadline is not None else None)
            rep.checked += 1
            rep.cached += int(res.cached)
            if res.state == outcome.SATISFIED:
                grade_ok, why = store.may_close(it)
                if not grade_ok:
                    # a fact, not completion (LODE-23): reported for a human, never closed
                    rep.satisfied_unclosable.append("%s (%s)" % (it.label, why))
                    if not dry_run:
                        _record(store, it, res, now, rep)
                    continue
                if res.cached:
                    # evidence freshness: a cached yes is re-measured before anything closes
                    res = outcome.evaluate(it.check, use_cache=False, now=now,
                                           allow_cmd=store.trusted_cmd_ok)
                    if res.state == outcome.NOT_SATISFIED:
                        rep.not_satisfied += 1
                    elif res.state != outcome.SATISFIED:
                        rep.unknown.append("%s: re-check before close: %s" % (
                            it.label, res.reason[:80]))
                    if res.state != outcome.SATISFIED:
                        if not dry_run:
                            _record(store, it, res, now, rep)
                        continue
                if dry_run:
                    rep.closed.append("would close %s: %s" % (it.label, res.reason))
                    continue
                if not it.closable:
                    rep.satisfied_unclosable.append("%s (%s)" % (it.label, it.state))
                    _record(store, it, res, now, rep)
                    continue
                try:
                    rep.closed.append(store.close(it, res, by))
                except outcome.Stale:
                    rep.stale.append(it.label)
                    _record(store, it, res, now, rep)
                except Exception as e:  # noqa: BLE001
                    rep.errors.append("close %s failed: %s" % (it.label, type(e).__name__))
                    _record(store, it, res, now, rep)
                else:
                    _record(store, it, res, now, rep, after_close=True)
                continue
            if res.state == outcome.NOT_SATISFIED:
                rep.not_satisfied += 1
            else:
                rep.unknown.append("%s: %s" % (it.label, res.reason[:80]))
            if not dry_run:
                _record(store, it, res, now, rep)
        if not dry_run:
            try:
                rep.errors += store.flush()
            except Exception as e:  # noqa: BLE001
                rep.errors.append("%s flush failed: %s" % (store.name, type(e).__name__))
    if store_objs is None and run_passes:
        for pname, fn in _PASSES:
            try:
                fn(rep, dry_run, names)
            except Exception as e:  # noqa: BLE001
                rep.errors.append("pass %s failed: %s" % (pname, type(e).__name__))
    return rep


def _record(store, it, res, now, rep, after_close: bool = False) -> None:
    try:
        store.record(it, res, now)
    except Exception as e:  # noqa: BLE001
        rep.errors.append("record %s failed: %s" % (it.label, type(e).__name__))
