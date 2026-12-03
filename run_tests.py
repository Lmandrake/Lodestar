#!/usr/bin/env python3
"""Run Lodestar's test suite.

Single entry point so `bin/` lands on sys.path in exactly one place. Stdlib only,
Python 3.9-compatible — same constraints as bin/ itself, since launchd invokes
/usr/bin/python3 (3.9 on a stock macOS).

Usage:
    ./run_tests.py            # everything
    ./run_tests.py frontmatter journal   # only matching test modules
    ./run_tests.py --system   # SYSTEM tests only: the installer's gate
    ./run_tests.py --deployment   # only the tests that assert THIS deployment

🔴 **WHY `--system` EXISTS.** `bin/install_sync_agent.sh` used to gate the install on the whole
suite, so on a second person's laptop 137 of 5458 tests failed — because they assert THIS
deployment's fleet, not because his machine was broken — and he installed the sweep LaunchAgent
by hand. A gate only the owner can pass is a gate that gets bypassed. `--system` is the subset
that is true on any deployment, and that is what the installer gates on now.

The split is `tests/deployment_tests.py`: a test marked by one of its decorators is a DEPLOYMENT
test, excluded here and skipped-with-its-reason on a foreign deployment. Nothing is weakened to
get into the subset — `tests/test_system_subset.py` is the guard, and it checks the subset
against a real foreign clone (`bin/foreign_deployment.py`) rather than trusting the marks.
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(REPO_ROOT, "bin"))
# The machine-local state store (bin/lib/statestore.py) is never the live one under test: any
# test that forgets to pass its own path writes to a throwaway file, not ~/dev/.lodestar/.
if not os.environ.get("LODESTAR_STATE_DB"):
    import tempfile
    os.environ["LODESTAR_STATE_DB"] = os.path.join(tempfile.mkdtemp(prefix="lodestar-db-"), "test.db")
# Same for the machine-wide sweep/Tender lock (bin/lib/sweeplock.py): never the live one.
if not os.environ.get("LODESTAR_SWEEP_LOCK"):
    import tempfile
    os.environ["LODESTAR_SWEEP_LOCK"] = os.path.join(
        tempfile.mkdtemp(prefix="lodestar-sweeplock-"), "sweep.lock")


# The GUI guard (tests/conftest.py) is a pytest hook; unittest never calls it, so under this
# runner `test_nogui_guard` really launched browsers at https://example.com (owner, 2026-10-20).
if os.environ.get("LODESTAR_ALLOW_GUI") != "1":
    sys.path.insert(0, REPO_ROOT)
    from tests import conftest as _conftest
    _conftest.pytest_configure(None)


def _filter(suite, keep):
    """A flat suite of every test in `suite` for which `keep(test)` is true."""
    out = unittest.TestSuite()
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            out.addTests(_filter(item, keep))
        elif keep(item):
            out.addTest(item)
    return out


def main(argv):
    argv = list(argv)
    want = None
    for flag, which in (("--system", "system"), ("--deployment", "deployment")):
        if flag in argv:
            argv.remove(flag)
            if want:
                print("--system and --deployment are opposites; pick one", file=sys.stderr)
                return 2
            want = which

    loader = unittest.TestLoader()
    if argv:
        names = ["tests.test_%s" % a if not a.startswith("test_") else "tests.%s" % a
                 for a in argv]
        suite = unittest.TestSuite()
        for name in names:
            try:
                suite.addTests(loader.loadTestsFromName(name))
            except unittest.SkipTest as skip:
                # discover() turns a module-level SkipTest into a skip; named loads let it escape.
                print("skipped %s: %s" % (name, skip))
    else:
        suite = loader.discover(os.path.join(REPO_ROOT, "tests"), top_level_dir=REPO_ROOT)

    if want:
        from tests import deployment_tests
        before = suite.countTestCases()
        wanted = (want == "deployment")
        suite = _filter(suite, lambda t: deployment_tests.is_deployment_test(t) == wanted)
        kept = suite.countTestCases()
        print("%s subset: %d of %d tests (%d are %s tests)"
              % (want, kept, before, before - kept,
                 "deployment" if want == "system" else "system"))
        # 🔴 AN EMPTY SUBSET IS NOT A PASS. `unittest` reports zero tests as OK, so a marker
        # bug or a bad filter would hand the installer a green gate that checked nothing —
        # which is the "vacuous pass" this whole split exists to avoid. Exit 2 (could not
        # look), never 0.
        if kept == 0:
            print("\nUNMEASURED: the %s subset is EMPTY. %d tests were discovered and every "
                  "one of them was filtered out, so nothing was checked. A green run here "
                  "would mean nothing. Fix the markers in tests/deployment_tests.py."
                  % (want, before), file=sys.stderr)
            return 2

    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
