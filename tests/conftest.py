"""Suite-wide guard: no test may drive the GUI of the Mac it runs on.

Measured 2026-10-15: a full `pytest tests` run pulled window focus away (and opened two
viewer apps) while Lukas was working, because code under test reached `open`, `osascript` or
`webbrowser.open` for real. This guard makes every such launch fail LOUDLY, in-process and in
child processes alike, and fails the test that tried it, even when the code swallows the error.

- In-process: `subprocess.Popen` (so run/call/check_output too), `os.system`, `os.popen` and
  `webbrowser.open*` refuse a launch of `open` or `osascript`.
- Child processes: a shim dir first on PATH holds same-named shims that log and exit 97, and
  BROWSER points at it, so a script run as a subprocess cannot reach the real ones by name.
  (A child that names `/usr/bin/open` absolutely is not caught; stub its runner instead.)

A test that needs to check such a call must stub the module's runner/opener itself.
"""
import os
import re
import shlex
import subprocess
import tempfile
import webbrowser

import sys

try:  # optional: run_tests.py (stdlib unittest) needs only pytest_configure below
    import pytest
except ImportError:  # pragma: no cover
    pytest = None

# Some test modules import `lib`/bin scripts without inserting bin/ themselves and only worked
# when an earlier module had; put it on the path once so every file runs on its own.
_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
if _BIN not in sys.path:
    sys.path.insert(0, _BIN)

# `bin/handoff.py` has been a forwarder since 2026-11-10: the tool itself moved to
# MandrakeWorkflows (owner's ruling, D35). `import handoff` must reach the REAL module, not the
# forwarder — tests set `handoff.ROOT` and call internals, which a forwarder does not have.
#
# 🔴 sys.path ORDER CANNOT CARRY THIS. Dozens of test modules do their own
# `sys.path.insert(0, .../bin)` at import time, so whichever ran most recently is first, and
# `bin/handoff.py` wins whenever one of them did. Measured 2026-11-10: putting the tool dir at
# position 0 here passed when test_handoff.py ran alone and failed ~62 tests in the full suite.
# So load the real module BY PATH and seat it in sys.modules; a later `import handoff` anywhere
# then gets this object regardless of path order.
_HANDOFF_TOOL = os.path.join(os.path.expanduser("~"), "dev", "MandrakeWorkflows",
                             "tools", "handoff", "handoff.py")
if os.path.isfile(_HANDOFF_TOOL) and "handoff" not in sys.modules:
    os.environ.setdefault("LODESTAR_BIN", _BIN)   # the moved tool uses THIS checkout's libs
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("handoff", _HANDOFF_TOOL)
    _mod = _ilu.module_from_spec(_spec)
    sys.modules["handoff"] = _mod                 # seat it before exec: the module may import
    _spec.loader.exec_module(_mod)                # itself indirectly, and a half-built entry is
                                                  # still better than a second copy

def _isolate_env_path(env_key, auto_marker, prefix, filename=None):
    """Ensure `env_key` points to a throwaway path, and give each pytest-xdist worker its own
    temp path rather than colliding on the controller process's auto-created file."""
    worker = os.environ.get("PYTEST_XDIST_WORKER") or ""
    cur = (os.environ.get(env_key) or "").strip()
    auto_owner = os.environ.get(auto_marker)
    need_fresh = (not cur) or (worker and auto_owner is not None and auto_owner != worker)
    if need_fresh:
        tag = ("%s%s-" % (prefix, worker)) if worker else prefix
        d = tempfile.mkdtemp(prefix=tag)
        os.environ[env_key] = os.path.join(d, filename) if filename else d
        os.environ[auto_marker] = worker
    return os.environ[env_key]


def _assert_not_live_state_path(path_value, env_key="LODESTAR_STATE_DB"):
    """Refuse to run tests against the machine's live `~/dev/.lodestar/` state directory."""
    live_dir = os.path.realpath(os.path.join(os.path.expanduser("~"), "dev", ".lodestar"))
    real = os.path.realpath(os.path.expanduser(path_value))
    if real == live_dir or real.startswith(live_dir + os.sep):
        raise RuntimeError(
            "REFUSED: %s points into live state dir %s (%s); tests must never write live state"
            % (env_key, live_dir, path_value)
        )


#: Launchers that raise windows or drive the UI. axprobe `--press`/AXRaise and the M365 reconnect
#: script both touch the screen (bin/lib/sense.py), so they are refused too.
# LODE-20: handoff.py --wake/--check read the drafts ledger and a personal mailbox; no test reads
# real mail or the machine's live state (tests/test_handoff_drafts.py injects fixtures).
os.environ["LODESTAR_HANDOFF_DRAFTS"] = "off"

# The machine-local state store (bin/lib/statestore.py): must NEVER point at live
# ~/dev/.lodestar/lodestar.db under direct `pytest` or `pytest -n N` (each xdist worker gets
# its own temp SQLite DB). Ticket LODESTAR_PARALLELISE_TEST_SUITE_SAME_ASSERTIONS_FASTER.
_assert_not_live_state_path(
    _isolate_env_path("LODESTAR_STATE_DB", "_LODESTAR_TEST_AUTO_DB", "lodestar-db-", "test.db"),
    "LODESTAR_STATE_DB",
)

# The machine-wide sweep/Tender lock (bin/lib/sweeplock.py): a test that forgets to isolate it
# must never queue behind, or block, the live hourly sweep on ~/dev/.lodestar/sweep.lock.
_assert_not_live_state_path(
    _isolate_env_path(
        "LODESTAR_SWEEP_LOCK", "_LODESTAR_TEST_AUTO_LOCK", "lodestar-sweeplock-", "sweep.lock"
    ),
    "LODESTAR_SWEEP_LOCK",
)

# Peer nudge (bin/lib/peernudge.py): no test ever ssh-es the other Mac or spawns a sender.
os.environ["LODESTAR_PEER_NUDGE"] = "off"

# Synced press tombstones (bin/lib/tombstone.py): no test reads or writes the live store.
_isolate_env_path("LODESTAR_TOMBSTONE_ROOT", "_LODESTAR_TEST_AUTO_TOMBSTONE", "lodestar-tombstones-")

# Untracked-project markers (bin/lib/untracked.py): no test sees the live machine's markers.
# A test that exercises them points LODESTAR_UNTRACKED_ROOT at its own fixture tree.
_untracked_root = _isolate_env_path(
    "LODESTAR_UNTRACKED_ROOT", "_LODESTAR_TEST_AUTO_UNTRACKED", "lodestar-untracked-"
)
os.environ["LODESTAR_UNTRACKED_CACHE"] = os.path.join(_untracked_root, "cache.json")

GUI_COMMANDS = frozenset({"open", "osascript", "axprobe", "m365-reconnect.sh", "cliclick"})
_SHELL_HEAD = re.compile(r"(?:^|[;&|(]\s*|\$\(\s*)(?:\S*/)?(open|osascript|axprobe|m365-reconnect\.sh|cliclick)(?=\s|$)")

_violations = []
_shim_dir = tempfile.mkdtemp(prefix="lodestar-nogui-")
_shim_log = os.path.join(_shim_dir, "launches.log")


class GuiLaunchRefused(RuntimeError):
    pass


def _gui_head(cmd):
    """The GUI command `cmd` would launch, or None."""
    if isinstance(cmd, (bytes, bytearray)):
        cmd = cmd.decode(errors="replace")
    if isinstance(cmd, str):
        m = _SHELL_HEAD.search(cmd.strip())
        return m.group(1) if m else None
    try:
        head = os.fsdecode(list(cmd)[0])
    except (TypeError, IndexError):
        return None
    return os.path.basename(head) if os.path.basename(head) in GUI_COMMANDS else None


def _refuse(what, detail):
    msg = "test tried to launch %r for real (%s); stub the runner/opener" % (what, detail)
    _violations.append(msg)
    raise GuiLaunchRefused(msg)


_real_popen_init = subprocess.Popen.__init__
_real_system = os.system
_real_popen = os.popen


def _guarded_popen_init(self, args, *a, **kw):
    head = _gui_head(args)
    if head:
        _refuse(head, "subprocess %r" % (args,))
    return _real_popen_init(self, args, *a, **kw)


def _guarded_system(cmd):
    head = _gui_head(cmd)
    if head:
        _refuse(head, "os.system %r" % (cmd,))
    return _real_system(cmd)


def _guarded_os_popen(cmd, *a, **kw):
    head = _gui_head(cmd)
    if head:
        _refuse(head, "os.popen %r" % (cmd,))
    return _real_popen(cmd, *a, **kw)


def _guarded_browser(url, *a, **kw):
    _refuse("webbrowser.open", "url %r" % (url,))


def _write_shims():
    for name in sorted(GUI_COMMANDS) + ["nogui-browser"]:
        path = os.path.join(_shim_dir, name)
        with open(path, "w") as fh:
            fh.write('#!/bin/sh\necho "%s $* :: $PYTEST_CURRENT_TEST" >> %s\n'
                     'echo "lodestar test guard: refused %s" >&2\nexit 97\n'
                     % (name, shlex.quote(_shim_log), name))
        os.chmod(path, 0o755)


def pytest_configure(config):
    if os.environ.get("LODESTAR_ALLOW_GUI") == "1":
        return
    _write_shims()
    os.environ["PATH"] = _shim_dir + os.pathsep + os.environ.get("PATH", "")
    os.environ["BROWSER"] = os.path.join(_shim_dir, "nogui-browser")
    subprocess.Popen.__init__ = _guarded_popen_init
    os.system = _guarded_system
    os.popen = _guarded_os_popen
    for name in ("open", "open_new", "open_new_tab"):
        setattr(webbrowser, name, _guarded_browser)


def _shim_lines():
    try:
        with open(_shim_log) as fh:
            return fh.read().splitlines()
    except FileNotFoundError:
        return []


def _no_gui_launches():
    """Fail the test that launched a GUI command, even if its code swallowed the refusal."""
    before_v, before_s = len(_violations), len(_shim_lines())
    yield
    new = _violations[before_v:] + ["child process: " + s for s in _shim_lines()[before_s:]]
    if new:
        pytest.fail("GUI launch during test (focus steal guard):\n  " + "\n  ".join(new),
                    pytrace=False)


if pytest is not None:
    _no_gui_launches = pytest.fixture(autouse=True)(_no_gui_launches)
