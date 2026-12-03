"""This machine's agent storage root, read from machines.md -- never guessed, never ~/dev.

Owner, 2026-10-19: "Could you please stop putting things in <home>\\dev\\_(filename) directories?
dev is my special directory for Lodestar-managed projects, not a temp dir for your stuff. Find
another storage place for yourself permanently and use it."

Every machine declares ONE root in the `Storage` column of `~/dev/Lodestar/machines.md`
(archmagi: `/mnt/d/ClaudeWork`, i.e. `D:\\ClaudeWork`). Scratch, build stages, backups,
generated art, logs, retired trees, git worktrees and pinned interpreters live under it, one sub-folder per purpose (SUBDIRS) or
per project (`project_dir("RimMandrake")` -> `<root>/rimmandrake`). The rule itself:
`claude/global/26-agent-storage.md`; detail: `docs/GLOBAL_RULES_DETAIL.md`.

`AGENT_STORAGE_ROOT` in the environment overrides the table (tests, a one-off relocation).
Otherwise an unregistered machine or a blank cell raises `AgentStorageUnset` naming the
column. There is no fallback, on purpose: a default is exactly how `D:\\<home>\\dev\\_rmscratch`
happened. A root inside `~/dev` (or its target) raises too.

A repo that cannot import this file runs it and reads stdout; its code should carry one
comment pointing here. Stdlib only, Python 3.9.

    python3 ~/dev/Lodestar/bin/lib/agent_storage.py            # /mnt/d/ClaudeWork
    python3 ~/dev/Lodestar/bin/lib/agent_storage.py --native   # D:\\ClaudeWork
    python3 ~/dev/Lodestar/bin/lib/agent_storage.py build      # <root>/build
"""

import argparse
import os
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from lib import machine  # noqa: E402
else:
    from . import machine

ENV_VAR = "AGENT_STORAGE_ROOT"
COLUMN = "storage"
#: Agreed sub-folders by purpose. A project gets its own lowercase folder beside these.
SUBDIRS = ("scratch", "build", "backups", "art", "logs", "retired-trees", "worktrees", "python")
DEV = os.path.expanduser("~/dev")


class AgentStorageUnset(RuntimeError):
    """This machine declares no agent storage root, or declares a forbidden one."""


def _check(path):
    real = os.path.realpath(path)
    for forbidden in {os.path.realpath(DEV), os.path.abspath(DEV)}:
        if real == forbidden or real.startswith(forbidden.rstrip("/") + "/"):
            raise AgentStorageUnset(
                "agent storage root %r is inside ~/dev (%s), which holds Lodestar-managed git "
                "projects only. Fix the Storage column of ~/dev/Lodestar/machines.md." % (path, forbidden))
    return path


def root(env=None, machines_path=None):
    """The agent storage root for this machine, as this shell spells it (expanded, absolute)."""
    e = os.environ if env is None else env
    override = (e.get(ENV_VAR) or "").strip()
    if override:
        return _check(os.path.abspath(os.path.expanduser(override)))
    value = machine.row(machines_path).get(COLUMN, "").strip().strip("`").strip()
    if not value:
        raise AgentStorageUnset(
            "machines.md has no Storage value for machine %r (column `Storage` of "
            "~/dev/Lodestar/machines.md, or %s in the environment). Add it; never fall back "
            "to ~/dev or a temp dir." % (machine.key(), ENV_VAR))
    return _check(os.path.abspath(os.path.expanduser(value)))


def subdir(name, *parts, env=None, machines_path=None, create=False):
    """`<root>/<name>/<parts...>`. `name` is a SUBDIRS purpose or a project slug; no `_` prefix."""
    if not name or name.startswith(("_", ".", "/", "-")) or os.sep in name:
        raise ValueError("sub-folder name must be a plain word (got %r)" % (name,))
    path = os.path.join(root(env, machines_path), name, *parts)
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def project_dir(project, *parts, env=None, machines_path=None, create=False):
    """The per-project folder, `<root>/<project lowercased>`, e.g. rimmandrake."""
    return subdir(project.strip().lower(), *parts, env=env, machines_path=machines_path, create=create)


def native(path):
    """The owner-facing spelling: a Windows path on WSL (via wslpath), unchanged elsewhere."""
    if path.startswith("/mnt/"):
        try:
            out = subprocess.run(["wslpath", "-w", path], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=10, universal_newlines=True)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return path


def _parser():
    ap = argparse.ArgumentParser(
        prog="agent_storage.py",
        description="Print this machine's agent storage root, or a sub-folder under it.",
    )
    ap.add_argument("--native", action="store_true",
                    help="print in the platform's native path style")
    ap.add_argument("names", nargs="*", metavar="SUBDIR",
                    help="sub-folder name and optional nested path parts")
    return ap


def main(argv):
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1
    try:
        path = subdir(args.names[0], *args.names[1:]) if args.names else root()
    except (AgentStorageUnset, ValueError) as exc:
        sys.stderr.write("agent_storage: %s\n" % exc)
        return 2
    print(native(path) if args.native else path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
