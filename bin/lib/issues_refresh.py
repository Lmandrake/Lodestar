"""Refresh the pinned GitHub Issues STATE issue and its offline export (owner, 2026-10-23:
"at every wake and on the sync sweep"). Shared by `handoff.py --wake` and `sync.py`.

Runs `bin/issues_state.py --project P --write --quiet` as a subprocess under a hard timeout.
It NEVER raises: offline, a gh failure or a timeout is one line that carries the age of the
offline export. A changed export is committed (named paths only, message
`issues: refresh STATE export (P)`), then pushed after `pull --rebase`; if the push cannot be
done safely (a dirty tree or a conflict blocks the rebase, which is then aborted, or offline) the commit stays local and the next
sweep pushes it as an ahead-commit. Wake and sweep both commit; neither blocks the caller.

Sweep state: `~/dev/.lodestar/issues-refresh.json` ({project: {"last_run": epoch, "last":
line}}), machine-private, never in a repo.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional, Sequence

from . import gh_issues as G
from . import gitutil, paths, pushguard

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "issues_state.py")
THROTTLE_S = 30 * 60
WAKE_TIMEOUT_S = 10
SWEEP_TIMEOUT_S = 30
STATE_NAME = "issues-refresh.json"
_DIRS = {"lodestar": "Lodestar", "pillar": "PILLAR"}
#: The checkout this code lives in. A board elsewhere (the demo fleet's sandbox ~/dev/Lodestar,
#: a fixture root) must never reach real GitHub through `issues_state.py`.
_CODE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _foreign_board() -> bool:
    return os.path.realpath(paths.root()) != os.path.realpath(_CODE_ROOT)


def project_repo(name: str) -> str:
    return os.path.join(G.DEV, _DIRS[name])


def project_for_repo(root: str) -> Optional[str]:
    """The pilot project whose repo is `root` (realpath-compared), else None."""
    try:
        real = os.path.realpath(root)
        for name in G.PROJECTS:
            if os.path.realpath(project_repo(name)) == real:
                return name
    except OSError:
        pass
    return None


def export_age_line(name: str, now: Optional[float] = None, why: str = "offline") -> str:
    try:
        _, meta = G.read_export(G.project(name))
        when = meta.get("exported_at")
        ts = datetime.fromisoformat(str(when).replace("Z", "+00:00")).timestamp()
        hours = ((now or time.time()) - ts) / 3600.0
        return "issues STATE: %s, using export from %s (%.1f h old)" % (why, when, hours)
    except Exception:  # noqa: BLE001 - no export is a line, not a crash
        return "issues STATE: %s, no export for %s" % (why, name)


def _rel_exports(name: str) -> List[str]:
    repo = project_repo(name)
    return [os.path.relpath(f, repo) for f in G.export_paths(G.project(name))]


def _git(repo: str, *a: str, t: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True,
                          timeout=t)


def _named_paths(name: str, export_line: str) -> List[str]:
    """Repo-relative paths named on issues_state's `export:` line (any dir inside the repo),
    plus the standard export files. Paths outside the repo are dropped."""
    repo = os.path.realpath(project_repo(name))
    out = list(_rel_exports(name))
    body = export_line.split(":", 1)[1] if ":" in export_line else ""
    for tok in body.split(","):
        tok = tok.strip()
        if not tok.startswith("/"):
            continue
        real = os.path.realpath(tok)
        if real.startswith(repo + os.sep):
            rel = os.path.relpath(real, repo)
            if rel not in out:
                out.append(rel)
    return out


def _commit_export(name: str, rel: Optional[List[str]] = None) -> str:
    """Commit (and best-effort push) only the named export paths. Returns a short note."""
    repo = project_repo(name)
    rel = rel or _rel_exports(name)
    try:
        if gitutil.rebase_in_progress(repo):
            return "rebase already in progress, not committed"
        if not _git(repo, "status", "--porcelain", "--", *rel).stdout.strip():
            return "nothing to commit"
        _git(repo, "add", "--", *rel)
        c = _git(repo, "commit", "-m",
                 "issues: refresh STATE export (%s)\n\n"
                 "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>" % name,
                 "--", *rel)
        if c.returncode != 0:
            return "commit failed"
        if pushguard.refusal_for(repo):
            return "committed locally, push refused (origin is not the registry's Remote)"
        try:
            p = _git(repo, "-c", "rebase.autoStash=false", "pull", "--rebase",
                     "--no-autostash", t=90)
        finally:
            # A conflicted or timed-out pull leaves a rebase in progress: HEAD detached and
            # every later commit off-branch (PILLAR sat 32h like that, 2026-11-04). Abort it.
            if gitutil.rebase_in_progress(repo):
                gitutil.rebase_abort(repo)
                p = None
        if p is None or p.returncode != 0:
            return "committed locally, push deferred (pull --rebase failed, aborted)"
        if _git(repo, "push", t=90).returncode != 0:
            return "committed locally, push failed"
        return "committed and pushed"
    except Exception as e:  # noqa: BLE001
        return "commit error: %s" % type(e).__name__


def refresh(name: str, timeout: int = WAKE_TIMEOUT_S, commit: bool = True,
            now: Optional[float] = None) -> str:
    """Refresh one project; return ONE line. Never raises."""
    try:
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join(["/opt/homebrew/bin", "/usr/local/bin",
                                       env.get("PATH", "")])
        r = subprocess.run([sys.executable, SCRIPT, "--project", name, "--write", "--quiet"],
                           capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return export_age_line(name, now, "offline (timed out after %ds)" % timeout)
    except Exception:  # noqa: BLE001
        return export_age_line(name, now)
    if r.returncode != 0:
        return export_age_line(name, now)
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    state = lines[0] if lines else "STATE ok"
    changed = lines[1] if len(lines) > 1 else "export: unchanged"
    note = ""
    if commit:
        # also catches an export left uncommitted by an earlier deferred run
        try:
            rel = _named_paths(name, changed)
            if _git(project_repo(name), "status", "--porcelain", "--", *rel).stdout.strip():
                note = "; " + _commit_export(name, rel)
        except Exception:  # noqa: BLE001
            pass
    return "issues STATE: %s refreshed (%s; %s%s)" % (name, state, changed, note)


def wake_line(root: str) -> Optional[str]:
    """For `handoff.py --wake`: None when `root` is not a pilot repo (silent)."""
    if _foreign_board():
        return None
    name = project_for_repo(root)
    if not name:
        return None
    line = refresh(name, WAKE_TIMEOUT_S)
    _record(name, line=line)
    return line


# --- sweep side ---------------------------------------------------------------------------

def _state_path() -> str:
    return paths.state_file(STATE_NAME)


def _load() -> Dict[str, Dict]:
    try:
        with open(_state_path()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _record(name: str, now: Optional[float] = None, line: str = "") -> None:
    try:
        d = _load()
        d[name] = {"last_run": now or time.time(), "last": line}
        os.makedirs(os.path.dirname(_state_path()), exist_ok=True)
        tmp = _state_path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=1, sort_keys=True)
        os.replace(tmp, _state_path())
    except OSError:
        pass


def pick_for_sweep(repo_paths: Dict[str, str], is_paused: Callable[[str], bool],
                   now: Optional[float] = None, throttle: int = THROTTLE_S) -> Optional[str]:
    """The project to refresh this run: registered, not paused, not run in the last `throttle`
    s; the one run longest ago (never = oldest) wins, which is round-robin."""
    now = time.time() if now is None else now
    state = _load()
    due = []
    for name in G.PROJECTS:
        path = repo_paths.get(name)
        if not path or not os.path.isdir(path) or is_paused(path):
            continue
        last = float(state.get(name, {}).get("last_run", 0) or 0)
        if now - last >= throttle:
            due.append((last, name))
    return min(due)[1] if due else None


def sweep_step(entries: Sequence, dry_run: bool, now: Optional[float] = None) -> Optional[str]:
    """One project per sweep run. Returns a log line, or None when nothing was due."""
    if _foreign_board():
        return None
    from . import repopause
    registered = {os.path.realpath(os.path.expanduser(e.path)) for e in entries}
    repo_paths = {n: project_repo(n) for n in G.PROJECTS
                  if os.path.realpath(project_repo(n)) in registered}

    def paused(path: str) -> bool:
        try:
            return bool(repopause.evaluate(path, dry_run=True).directions)
        except Exception:  # noqa: BLE001
            return True

    name = pick_for_sweep(repo_paths, paused, now)
    if not name:
        return None
    if dry_run:
        return "issues STATE: would refresh %s" % name
    line = refresh(name, SWEEP_TIMEOUT_S, now=now)
    _record(name, now, line)
    return line
