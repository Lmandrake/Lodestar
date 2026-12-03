#!/usr/bin/env python3
"""Report retired checkouts still parked under `<agent storage>/retired-trees/`.

A retirement is not finished when the registry row says `retired`: the checkout is moved to
`<agent storage>/retired-trees/` and is supposed to be removed once its history is known safe
somewhere else. Nothing re-checked that, so eight trees (216 MB) sat there from 2026-11-09 to
2026-11-18, and by then EVERY one of their GitHub remotes had been deleted -- four of them under
a registry note that still read "Repo kept on GitHub". A lingering tree is therefore not merely
untidy: it is the last copy of that history, and the note promising otherwise is false.

This reports; it never deletes. For each tree it answers, separately:

  REMOTE_PRESENT   the remote exists and contains local HEAD -- the tree is safe to delete
  REMOTE_AHEAD     the remote exists but does NOT contain local HEAD -- commits only here
  REMOTE_GONE      the remote 404s -- this tree is the LAST COPY, bundle it before removing
  BUNDLED          no reachable remote, but a verified bundle of this repo exists in backups
  UNMEASURED       the question could not be answered (no network, no auth, unreadable repo)

`UNMEASURED` is never folded into any other verdict: "could not look" is not "nothing found",
and a tree whose remote could not be checked is not cleared for deletion.

Exit codes are distinct so a caller cannot mistake one case for another:

  0  no retired trees on disk (an empty set, measured)
  3  trees present, every one of them REMOTE_PRESENT or BUNDLED (safe to remove)
  4  at least one REMOTE_GONE or REMOTE_AHEAD (history lives only here)
  5  at least one UNMEASURED and nothing worse (re-run where the answer can be had)

Stdlib only, Python 3.9. `--json` for machine use; `--no-network` to skip remote probes and
report every tree UNMEASURED rather than guessing from a stale remote-tracking ref.
"""

import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from lib import agent_storage  # noqa: E402

#: Where a bundled history would have been parked, relative to the storage root.
BACKUPS = "backups"


def _git(repo, *args):
    """(ok, stdout) for a git command in `repo`; ok is False on any non-zero exit."""
    try:
        p = subprocess.run(("git", "-C", repo) + args, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False, ""
    return p.returncode == 0, p.stdout.strip()


def trees(root=None):
    """The directories parked under `<root>/retired-trees/`, sorted. [] means looked and found none."""
    base = os.path.join(root or agent_storage.root(), "retired-trees")
    if not os.path.isdir(base):
        return []
    return sorted(os.path.join(base, n) for n in os.listdir(base)
                  if not n.startswith(".") and os.path.isdir(os.path.join(base, n)))


def _github_reachable():
    """True when github.com answers and authenticates us, so a 404 means the repo is really gone.

    Separated so a caller (and the tests) can tell "the repo was deleted" from "we had no
    network": without this probe both look like a failed fetch, and collapsing them would
    report a reachable-but-deleted remote as merely unknown, or worse, the reverse.
    """
    try:
        p = subprocess.run(("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                            "-T", "git@github.com"), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return "successfully authenticated" in (p.stdout + p.stderr)


def _bundle_for(path, root):
    """A verified bundle covering this tree's HEAD, or None. Only a bundle that VERIFIES counts."""
    name = os.path.basename(path)
    backups = os.path.join(root, BACKUPS)
    if not os.path.isdir(backups):
        return None
    for dirpath, _dirs, files in os.walk(backups):
        for f in files:
            if f != name + ".bundle":
                continue
            b = os.path.join(dirpath, f)
            ok, out = _git(path, "bundle", "verify", b)
            if ok and "complete history" in out:
                return b
    return None


def inspect(path, root, network=True):
    """One tree's verdict. Never returns a guess: an unanswerable probe yields UNMEASURED."""
    r = {"path": path, "name": os.path.basename(path), "verdict": "UNMEASURED",
         "why": "", "remote": None, "head": None, "bundle": None}
    if not os.path.isdir(os.path.join(path, ".git")):
        r["why"] = "not a git checkout: nothing here can be compared to a remote"
        return r
    ok, head = _git(path, "rev-parse", "HEAD")
    if not ok or not head:
        r["why"] = "could not read HEAD"
        return r
    r["head"] = head
    ok, branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD")
    ok_r, remote = _git(path, "remote", "get-url", "origin")
    r["remote"] = remote if ok_r and remote else None

    r["bundle"] = _bundle_for(path, root)

    if not network:
        r["why"] = "--no-network: a remote-tracking ref is local and may be stale"
        if r["bundle"]:
            r["verdict"], r["why"] = "BUNDLED", "verified bundle present; remote not probed"
        return r
    if not r["remote"]:
        r["verdict"] = "BUNDLED" if r["bundle"] else "REMOTE_GONE"
        r["why"] = ("no origin remote; verified bundle present" if r["bundle"]
                    else "no origin remote: this checkout is the only copy")
        return r

    fetched, _ = _git(path, "fetch", "origin", "--prune")
    if not fetched:
        # Distinguish "the repo is gone" from "we could not reach github at all".
        if not _github_reachable():
            r["why"] = "fetch failed and github.com could not be reached or authenticated"
            return r
        r["verdict"] = "BUNDLED" if r["bundle"] else "REMOTE_GONE"
        r["why"] = ("remote is gone; a verified bundle holds this history" if r["bundle"]
                    else "remote is gone while github is reachable: this tree is the LAST COPY")
        return r

    contains, _ = _git(path, "merge-base", "--is-ancestor", head, "origin/%s" % branch)
    if contains:
        r["verdict"], r["why"] = "REMOTE_PRESENT", "origin/%s contains local HEAD" % branch
    else:
        r["verdict"] = "REMOTE_AHEAD"
        r["why"] = "origin/%s does NOT contain local HEAD: commits exist only here" % branch
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="machine-readable report on stdout")
    ap.add_argument("--no-network", action="store_true",
                    help="skip remote probes; report UNMEASURED rather than trust a local ref")
    ap.add_argument("--root", default=None, help="override the agent storage root (tests)")
    a = ap.parse_args(argv)

    root = a.root or agent_storage.root()
    found = trees(root)
    results = [inspect(p, root, network=not a.no_network) for p in found]

    # Verdict precedence: history-only-here beats could-not-look beats safe.
    bad = [r for r in results if r["verdict"] in ("REMOTE_GONE", "REMOTE_AHEAD")]
    unk = [r for r in results if r["verdict"] == "UNMEASURED"]
    code = 0 if not results else (4 if bad else (5 if unk else 3))

    if a.json:
        json.dump({"root": root, "count": len(results), "exit": code, "trees": results},
                  sys.stdout, indent=2)
        sys.stdout.write("\n")
    elif not results:
        print("retired-trees: none on disk (measured empty set) under %s" % root)
    else:
        for r in results:
            print("%-40s %-15s %s" % (r["name"], r["verdict"], r["why"]))
        print("\n%d tree(s); %d with history only here; %d unmeasured."
              % (len(results), len(bad), len(unk)))
        if bad:
            print("Do NOT delete those: bundle them (git bundle create ... --all) first.")
    return code


if __name__ == "__main__":
    sys.exit(main())
