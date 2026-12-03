"""SYSTEM tests and DEPLOYMENT tests — the split the installer's gate needs.

Ticket `LODESTAR_SPLIT_INSTALLER_TEST_GATE_SIXTYFOUR_ASSERT_ONE_PERSON`.

`bin/install_sync_agent.sh` gated the install on the WHOLE suite. On a second person's laptop 137
of 5458 tests failed — not because his machine was broken, but because those tests assert THIS
deployment's fleet — so he installed the sweep LaunchAgent by hand. **A gate only one person can
pass is a gate that gets bypassed**, which is strictly worse than no gate: nobody learns anything
from it and the install proceeds anyway.

So the suite has two classes:

* a **SYSTEM test** is true on any deployment. It is the installer's gate.
* a **DEPLOYMENT test** asserts THIS deployment — a machine key, a role, a registry row, this
  fleet's statusline blocks, this owner's addresses. It is still run (by the owner, and in CI
  here), but on a foreign deployment it **SKIPS WITH ITS REASON NAMED** and the installer does
  not gate on it.

🔴 **A SKIP MUST NAME WHAT IT COULD NOT LOOK AT.** The fleet rule of 2026-11-17: "could not
look", "looked and found none", "measured zero" and "failed" are four different answers, and
collapsing any into another is the most expensive bug class this estate has. So every decorator
here produces a reason naming **the config value that was missing** — the role, the machine key,
the registry id — never a bare "skipped on a foreign deployment". A reader of a skipped run must
be able to tell which fact of this deployment the test wanted.

🔴 **AND A SKIP MUST NEVER BE A VACUOUS PASS.** The worst outcome available here is a test that
stops asserting anything in order to get out of the gate. Nothing in this module weakens an
assertion: a deployment test either runs with every assertion intact (on this deployment, where
the value is present) or does not run at all and says so. There is deliberately no "lenient
mode", no "assert if present", no try/except around a refusal.

**How a test is classified — by what it READS, measured, not by taste.** Measured 2026-11-18 by
building a real foreign clone (`bin/foreign_deployment.py`: `git archive HEAD` with the four
authored files replaced by an invented person's) and running the whole suite in it: 103 tests
failed, clustering into exactly these causes, 91 of them deployment coupling.

    this_fleet_role(role)           machines.md must have a machine in that ROLE
                                    (`0 machines with role 'desktop'` — 22 marks)
    this_fleet_keys(*keys)          those machine KEYS are named in the test or its data
    this_machine_is_registered()    the machine PHYSICALLY running the suite has a row
    this_machine_has_a_global_section()  claude/global/machines/<key>.md exists
    this_deployment_interpreter(n)  interpreters[n] is installed where the config says
    this_fleet_statusline()         claude/global/ blocks whose `applies:` names this fleet
                                    (`unknown applies: … -> mt-000000` — 58 marks, the biggest)
    this_registry_id(*ids)          sync/registry.md carries those project rows
    this_private_boundary()         the boundary and priority/routing.md describe ONE person
    this_deployment_literal_baseline()   the literal baseline is of THIS tree's own debt
    this_deployment_siblings(*names)     this deployment's own checkouts, used as an instrument

Each is a `unittest.skipUnless` whose predicate asks the real file. **On this deployment every
predicate is true and NOTHING SKIPS** — the owner's run is unchanged, which is why the suite's
own counts are the check that this module did not quietly delete coverage. Measured in a real
second person's clone, 2026-11-18: **102 marked tests, all 102 SKIPPED, 0 failed, 0 passed
vacuously**, and the system subset ran 5771 of 5873.
"""

from __future__ import annotations

import os
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: Written once so every reason has the same shape: what was wanted, where it lives, and the
#: fact that this is "could not look", never "looked and found none".
REASON = ("deployment test: needs %s, which this deployment's %s does not provide. Not a "
          "failure and not a pass — the fact it asserts is absent here, so it was not looked "
          "at. `bin/install_sync_agent.sh` does not gate on this class; `run_tests.py "
          "--system` excludes it.")


#: 🔴 THE MARKER, AND WHY ONE DECORATOR MUST DO BOTH JOBS. A `skipUnless` alone cannot build the
#: system subset: on THIS deployment its predicate is true, so the test runs, and
#: `run_tests.py --system` would gate the installer on a test that asserts this fleet — the exact
#: defect, just moved. So every decorator below ALSO sets this attribute, unconditionally and on
#: every deployment. The subset is then "every test without this attribute", which is a
#: statement about the test rather than about the machine reading it, and the owner's own
#: `--system` run excludes the same tests a second person's does.
MARKER = "_lodestar_deployment_test"


def is_deployment_test(test) -> bool:
    """Whether `test` (a `TestCase` instance) is marked a deployment test.

    Checks the bound method first and the class second, so decorating either works.
    """
    method = getattr(test, getattr(test, "_testMethodName", ""), None)
    return bool(getattr(method, MARKER, False)
                or getattr(type(test), MARKER, False))


def _mark(decorator, reason: str):
    """Wrap a `skipUnless` so it also stamps `MARKER` and records the reason it would give."""
    def apply(obj):
        out = decorator(obj)
        try:
            setattr(out, MARKER, True)
            setattr(out, MARKER + "_reason", reason)
        except (AttributeError, TypeError):  # pragma: no cover - a C-level object
            pass
        return out
    return apply


def _machines_path() -> str:
    return os.environ.get("LODESTAR_MACHINES") or os.path.join(_root(), "machines.md")


def _root() -> str:
    return os.environ.get("LODESTAR_ROOT") or REPO_ROOT


def _roles() -> dict:
    """`machines.md`'s key -> role table, or `{}` when it cannot be read.

    🔴 `{}` here means "could not look", and every caller treats it as such: a predicate that
    returns False on an unreadable file makes the test SKIP (naming the file), never pass. The
    one thing it must not do is raise at import time, which would take the whole module out.
    """
    try:
        from lib import machine
        return machine.roles(_machines_path())
    except Exception:
        return {}


def _registry_ids() -> set:
    try:
        from lib import registry
        return {e.repo_id for e in registry.entries(os.path.join(_root(), "sync", "registry.md"))}
    except Exception:
        return set()


def this_fleet_role(role: str):
    """Skip unless some machine in `machines.md` holds `role`.

    The single biggest cause measured in the foreign clone: `tests/__init__.py`'s `real_key()`
    and `real_home_key()` raise `machines.md has 0 machines with role 'desktop'` on a fleet that
    has no such machine — which a one-machine deployment legitimately does not.
    """
    reason = REASON % ("a machine in role %r" % role, "machines.md")
    present = role in set(_roles().values())
    return _mark(unittest.skipUnless(present, reason), reason)


def this_fleet_keys(*keys: str):
    """Skip unless every one of `keys` is a machine key in this `machines.md`.

    For a test that names a key outright (`mt-000000`, `a-machine-name`) in an assertion or a fixture.
    """
    known = set(_roles())
    missing = [k for k in keys if k not in known]
    reason = REASON % ("machine key(s) %s" % ", ".join(missing or keys), "machines.md")
    return _mark(unittest.skipUnless(not missing, reason), reason)


def this_machine_is_registered():
    """Skip unless the machine RUNNING the suite has a row in this `machines.md`.

    Measured cause: `test_real_key_matches_waypoint_on_this_machine` compares `machine.key()`
    with Waypoint's answer. In a foreign clone the key is real (it is this box) but the clone's
    `machines.md` describes someone else's fleet, so the comparison is between two unrelated
    deployments. On his own install the row is there and the test runs.

    🔴 **THE KEY MUST BE THE MACHINE'S OWN, NOT AN OVERRIDE.** Measured 2026-11-18: the first
    version asked `machine.key() in roles()`, which `LODESTAR_MACHINE` satisfies — and the
    foreign-clone harness sets `LODESTAR_MACHINE=onebox`, a key that IS in his `machines.md`.
    So the predicate said "registered", the test ran, and it failed in his clone comparing
    `onebox` against Waypoint's real answer for this box. A predicate that an environment
    variable can satisfy is not asking about the deployment at all. This asks Waypoint (or the
    hostname, the same source Waypoint uses) directly, ignoring the override.
    """
    reason = REASON % ("a machines.md row for the machine physically running the suite",
                       "machines.md")
    try:
        from lib import machine
        # Deliberately NOT `machine.key()`: that honours LODESTAR_MACHINE. See the docstring.
        real = (machine._ask_waypoint() or "").strip().lower()
        if not real:
            import socket
            real = socket.gethostname().split(".")[0].strip().lower()
        present = bool(real) and real in set(_roles())
    except Exception:
        present = False
    return _mark(unittest.skipUnless(present, reason), reason)


def this_machine_has_a_global_section():
    """Skip unless `claude/global/machines/<this key>.md` exists in this checkout.

    Measured cause: `claudeconf.machine_section()` REFUSES when the running machine has no
    section — correctly, and the refusal says why ("the Desktop section says this box has no
    battery and no lid, which is wrong on a laptop"). A second person writes his own section
    during his install; until then this test has nothing to compare.
    """
    try:
        from lib import machine
        key = machine.key()
    except Exception:
        key = None
    rel = os.path.join("claude", "global", "machines", "%s.md" % (key or "unknown"))
    present = bool(key) and os.path.exists(os.path.join(_root(), rel))
    reason = REASON % ("a machine section for %r" % (key or "this machine"), rel)
    return _mark(unittest.skipUnless(present, reason), reason)


def this_deployment_interpreter(name: str):
    """Skip unless `interpreters[name]` in this deployment's config is really executable.

    🔴 **A SKIP HERE IS A REAL ABSENCE, NOT A SHRUG.** `deployment.require_interpreter` refuses
    by name — which is right: a guessed interpreter runs a job under the wrong Python. A second
    person's config names HIS pinned interpreter, and until he installs it the fact this test
    asserts is genuinely absent on his machine. `bin/install_preflight.py` is what tells him to
    install it; this test's job is to pin the value once it is there, and it must not be the
    thing that blocks his install gate.
    """
    try:
        from lib import deployment
        path = deployment.interpreter(name)
        present = bool(path) and os.access(os.path.expanduser(path), os.X_OK)
    except Exception:
        present, path = False, None
    reason = REASON % ("interpreter %r installed at %s" % (name, path or "an unreadable path"),
                       "sync/deployment.json")
    return _mark(unittest.skipUnless(present, reason), reason)


def this_fleet_statusline():
    """Skip unless this checkout's `claude/global/` blocks apply to machines this fleet has.

    55 of the 103 measured failures are this one cause: a block carries `applies: mt-000000,
    a-machine-name`, and `lib.claudestatusline` REFUSES an unknown token — correctly, since a block
    aimed at a machine that does not exist would silently never render. On a foreign fleet every
    token is unknown, so the whole module is about a fleet that is not there.
    """
    reason = _statusline_reason()
    stated = reason or REASON % ("statusline blocks aimed at this fleet's machines",
                                 "machines.md")
    return _mark(unittest.skipUnless(reason is None, stated), stated)


def _statusline_reason():
    """`None` when the blocks resolve here, else the reason naming the unknown tokens."""
    try:
        from lib import claudestatusline as cs
        bad = cs.unknown_tokens(cs.load_blocks(), _machines_path())
    except Exception as error:
        return REASON % ("readable statusline blocks (%s)" % error, "claude/global/")
    if not bad:
        return None
    tokens = sorted({t for toks in bad.values() for t in toks})
    return REASON % ("statusline blocks aimed at machine(s) %s" % ", ".join(tokens),
                     "machines.md")


def this_registry_id(*ids: str):
    """Skip unless `sync/registry.md` carries every one of `ids`.

    For a test pinning a real project row (`Ideogram`, `cocaffeinate`): a second person's
    registry holds HIS projects, and asserting mine against his is asserting this deployment.
    """
    known = _registry_ids()
    missing = [i for i in ids if i not in known]
    reason = REASON % ("registry row(s) for %s" % ", ".join(missing or ids),
                       "sync/registry.md")
    return _mark(unittest.skipUnless(not missing, reason), reason)


def this_private_boundary():
    """Skip unless `priority/routing.md` and `sync/private-store.json` describe ONE person.

    🔴 **WHY THE PREDICATE IS AN AGREEMENT CHECK AND NOT "DOES THE FILE EXIST".** The boundary
    file always exists — a second person authors his own. What makes these tests this
    deployment's is that they assert how the filing rules in `priority/routing.md` interact with
    the boundary's own class and addresses, and **`routing.md` is NOT one of the four files a
    second person authors**. So his clone carries the owner's routing rules beside his own
    boundary, the two disagree, and the measured failures follow:

        'dana.rivers@his-employer.invalid' not found in ('the-owner@…')   (bearing_quality)
        'Hestia' != 'private-store'                                            (routing_resolve)
        'pending:withheld' != 'filed'                                          (bearing_leakplug)

    None of those is a bug in his install; each is one deployment's rules being asserted against
    another's boundary. The check therefore asks whether the boundary's own owner addresses are
    the ones `routing.md` was written around — which names both files and writes no literal from
    either deployment (`tests/test_deployment_literals.py` would catch that).
    """
    reason = _boundary_reason()
    stated = reason or REASON % ("a private boundary matching priority/routing.md",
                                 "sync/private-store.json")
    return _mark(unittest.skipUnless(reason is None, stated), stated)


def _boundary_reason():
    """`None` when the boundary and the routing rules were authored for the same person.

    🔑 Reads the CHECKOUT's `sync/private-store.json`, deliberately NOT the one
    `LODESTAR_PRIVATE_CONFIG` points at. The suite redirects that variable to
    `tests/fixtures/private-store.json` for every test (`tests/__init__.py`), and honouring the
    redirect here would ask "what boundary is in force in this process" — a question about the
    fixture. The question this predicate exists to answer is "whose deployment is this
    checkout", which only the committed file can answer.
    """
    store = os.path.join(_root(), "sync", "private-store.json")
    routing = os.path.join(_root(), "priority", "routing.md")
    for path, what in ((store, "its own private boundary"),
                       (routing, "its filing rules")):
        if not os.path.exists(path):
            return REASON % (what, os.path.relpath(path, _root()))
    try:
        from lib import boundary
        addresses = boundary.load(store).get("owner_addresses") or []
        with open(routing, encoding="utf-8") as handle:
            rules = handle.read()
    except Exception as error:
        return REASON % ("a readable private boundary (%s)" % error,
                         "sync/private-store.json")
    if not addresses:
        # 🔴 "Looked and found none" — an empty address list cannot agree or disagree with
        # anything, so the comparison below would pass vacuously for every deployment.
        return REASON % ("owner addresses to compare against priority/routing.md",
                         "sync/private-store.json")
    if not any(address in rules for address in addresses):
        return REASON % ("a private boundary whose owner addresses appear in "
                         "priority/routing.md (they do not, so these two files describe "
                         "different people)", "sync/private-store.json")
    return None


def this_deployment_literal_baseline():
    """Skip unless `sync/deployment-literals.json` is a baseline OF THIS TREE's own debt.

    The ratchet measures how much of THIS deployment's identity is still a literal in `bin/**`
    (`LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`). Its baseline names this
    deployment's own values and its own projects, so in a second person's clone every entry
    reads as stale and every remaining literal reads as new — measured: `'Dialexis' not found in
    {'Lodestar'}`, plus three ratchet failures. That is the instrument pointed at the wrong tree,
    not debt he introduced.

    🔑 `ScannerTest` in the same module is deliberately NOT marked: it exercises the scanner over
    synthetic input and is true on any tree, so it stays in the installer's gate where it
    belongs.
    """
    reason = REASON % ("a literal baseline taken against this tree, and the registry rows its "
                       "private_projects names", "sync/deployment-literals.json")
    try:
        from lib import deployscan
        extra = deployscan.extra_private_projects(_root())
        known = _registry_names()
        present = bool(known) and all(name in known for name in extra)
    except Exception:
        present = False
    return _mark(unittest.skipUnless(present, reason), reason)


def _registry_names() -> set:
    try:
        from lib import mdtable
        with open(os.path.join(_root(), "sync", "registry.md"), encoding="utf-8") as handle:
            return {(row.get("name") or "").strip() for row in mdtable.parse(handle.read())}
    except Exception:
        return set()


def this_deployment_siblings(*names: str):
    """Skip unless this deployment's configured sibling checkouts for `names` are really there.

    Measured cause (`test_second_identity.HostRootSiblingsAreRefusedEndToEnd`): the leak
    inversion needs THIS deployment's own sibling repos on disk, because it builds the
    deliberately-broken input by pointing a second person's config at them. In a foreign clone
    the config names HIS repos, which are not there, so the instrument has nothing to test
    against and reported `0 != 2` — a blind instrument, not a finding.

    Note the asymmetry with `deployment.has_sibling_repo`: absence of a sibling repo is normally
    a thing to REPORT BY NAME and clone (ruling 5, 2026-11-17), not to skip over. It is only a
    skip here because the repo is the test's *instrument*, not its subject.
    """
    missing = []
    try:
        from lib import deployment
        for name in names:
            try:
                path = deployment.sibling_repo(name)
            except Exception:
                missing.append(name)
                continue
            if not path or not os.path.isdir(path):
                missing.append(name)
    except Exception as error:
        missing = ["%s (%s)" % (", ".join(names), error)]
    reason = REASON % ("this deployment's own checkout(s) of %s, which this test uses as its "
                       "instrument" % ", ".join(missing or names), "sync/deployment.json")
    return _mark(unittest.skipUnless(not missing, reason), reason)


# --- No call-time `require_*` forms, deliberately ------------------------------------------
#
# An earlier draft carried `require_fleet_role()` / `require_statusline()` and friends, to be
# raised from inside a helper that a decorator cannot reach. Nothing needed them: all 102 marks
# landed on a class or a method. They are not kept "in case", for a reason specific to this
# module — 🔴 **a call-time form cannot mark.** By the time one runs the test is already
# executing, so `--system` has had no chance to exclude it, and on THIS deployment it would
# pass there, putting it back in the installer's gate. A helper that genuinely cannot be
# decorated should make its caller carry the decorator, not raise `SkipTest` from the inside.
