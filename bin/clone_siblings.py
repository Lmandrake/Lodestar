#!/usr/bin/env python3
"""Clone the sibling checkouts this deployment names, one repo at a time, saying each name.

    clone_siblings.py              # DRY RUN: name every repo it would clone, change nothing
    clone_siblings.py --apply      # actually clone the missing ones
    clone_siblings.py --json

Owner's ruling 5, 2026-11-17 (ticket `LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`):
*"[The second person] has access to all my ~/dev repo's and installing/pulling them during the
install will be completely acceptable behavior."* `bin/install_preflight.py` deliberately does not do this -- it
is read-only and names what is missing -- so this is the step that closes the gap it reports, and
it is run **after** the preflight, by a person who has read that report.

🔴 **FOUR ANSWERS, NOT TWO.** "could not look", "failed", "zero" and "empty set" are different
facts in this estate, and collapsing them is its most expensive bug class. So every repo lands in
exactly one of five states, and the exit code and the verdict line carry them separately:

    PRESENT       already on disk. Reported and SKIPPED -- never re-fetched, never merged.
    WOULD CLONE   missing, its URL resolves, and this is a dry run. Nothing was changed.
    CLONED        missing, and `git clone` succeeded here, now.
    FAILED        we tried and git refused. The cause is named beside the repo.
    UNRESOLVABLE  we could not work out a URL at all, so we did NOT try and did NOT guess one.

    exit 0  every configured repo is present, or was cloned successfully (a dry run with
            nothing unresolvable also exits 0: it answered the question it was asked)
    exit 2  no usable deployment config -- one sentence, never a traceback
    exit 3  at least one clone FAILED
    exit 4  at least one repo was UNRESOLVABLE and no clone failed

🔑 **"Nothing to do, all eight were already here" and "cloned eight" are different verdicts**, and
the verdict line says which, with both counts. It is printed whatever happens, because a caller
that loses the exit status (`cmd > log 2>&1; echo $?` captures the wrong command's) must still be
able to read the truth out of the log.

**Where the URL comes from, and why it is never a literal.** `sync/remotes.md` is each repo's real
`origin`, recorded by the sweep as it visits them -- truth, not a pattern. That matters: three of
this deployment's siblings live on a private git host that no `github.com` pattern produces, so a
template-only tool would clone the wrong URL (or nothing) for them. When a repo has no recorded
remote, the URL is derived from `github.ssh_template` and `github.handle` in
`sync/deployment.json`, so a second person's repos come from HIS account. When neither answers,
the repo is UNRESOLVABLE **by name** -- a guessed URL is worse than a refusal, because it clones
somebody else's repository or fails on every retry for ever.

Nothing here merges, fetches into, or writes inside an existing checkout: the only write is a
`git clone` into a path that did not exist. Prompting is disabled outright by `lib.skillclone`
(an install can be supervised, but a wedged clone is still useless), and a failed clone's partial
directory is discarded there so a retry is not permanently blocked.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, List, NamedTuple, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from lib import deployment  # noqa: E402

# A command that cannot do anything without this deployment's config refuses with ONE SENTENCE
# rather than a traceback out of an import line (see refuse_without_config). A LIBRARY must not
# call this; this is an entry point, which is the one place it belongs.
deployment.refuse_without_config()

from lib import skillclone  # noqa: E402

PRESENT = "PRESENT"
WOULD_CLONE = "WOULD CLONE"
CLONED = "CLONED"
FAILED = "FAILED"
UNRESOLVABLE = "UNRESOLVABLE"

EXIT_OK = 0
EXIT_NO_CONFIG = 2          # raised by refuse_without_config, named here so the set is readable
EXIT_CLONE_FAILED = 3
EXIT_UNRESOLVABLE = 4


class Row(NamedTuple):
    role: str        # the key in `sibling_repos`: what Lodestar needs the repo FOR
    repo: str        # the directory/repository name, from the configured path
    path: str        # where this deployment keeps it
    state: str       # one of the five states above
    url: str         # the URL used, or "" when none could be resolved
    source: str      # "recorded" (sync/remotes.md) or "derived" (github.ssh_template) or ""
    detail: str      # what a reader must know: the cause of a failure, or why it is unresolvable


def repo_name(path: str) -> str:
    """The repository name a configured root implies -- its last path element.

    Not the role: a role is `knowledge_graph`, the repo is whatever that person calls it. An
    empty answer is possible (a root written as `~/` or `/`), and it is reported as unresolvable
    rather than patched into something plausible.
    """
    return os.path.basename(os.path.abspath(os.path.expanduser(path)).rstrip(os.sep))


def derive_url(repo: str, recorded: Dict[str, str]) -> tuple:
    """(url, source, why-not). Recorded truth first, the configured template second, never a guess.

    `why-not` is non-empty only when both failed, and it names what would settle it -- which is
    the difference between "this repo has no URL" and "this tool could not look".
    """
    if not repo:
        return "", "", ("the configured root has no final path element, so no repository name "
                        "can be read out of it. Write a full path in sibling_repos.")
    if repo in recorded:
        return recorded[repo], "recorded", ""
    try:
        template = deployment.github("ssh_template")
    except deployment.ConfigError as error:
        return "", "", ("no remote recorded for %r in %s, and no github.ssh_template to derive "
                        "one from: %s" % (repo, skillclone.remotes_file(), error))
    if "%s" not in template:
        return "", "", ("no remote recorded for %r in %s, and github.ssh_template (%r) has no "
                        "'%%s' where the repository name goes, so nothing can be derived from it."
                        % (repo, skillclone.remotes_file(), template))
    return template % repo, "derived", ""


def plan() -> List[Row]:
    """One row per configured sibling repo, in role order. Reads only; clones nothing."""
    table = deployment.sibling_repos()
    recorded = skillclone.read_remotes()
    rows: List[Row] = []
    for role in sorted(table):
        path = deployment.sibling_repo(role)
        repo = repo_name(path)
        if os.path.isdir(path):
            detail = ""
            if not os.path.isdir(os.path.join(path, ".git")):
                # Said out loud rather than acted on: the tree is there, so the install's job is
                # done, and whatever is in it is not this tool's to touch.
                detail = "present but not a git checkout -- left exactly as it is"
            rows.append(Row(role, repo, path, PRESENT, "", "", detail))
            continue
        if os.path.exists(path):
            rows.append(Row(role, repo, path, FAILED, "", "",
                            "%s exists and is not a directory, so nothing can be cloned there. "
                            "Move it, or fix sibling_repos[%r]." % (path, role)))
            continue
        url, source, why_not = derive_url(repo, recorded)
        if not url:
            rows.append(Row(role, repo, path, UNRESOLVABLE, "", "", why_not))
            continue
        rows.append(Row(role, repo, path, WOULD_CLONE, url, source, ""))
    return rows


def apply(rows: List[Row], out) -> List[Row]:
    """Clone every WOULD CLONE row, **naming each repo as it goes** (ruling 5's own wording).

    Printed before the attempt and flushed, so a run interrupted mid-clone still says which repo
    it was inside. Returns the rows with each WOULD CLONE replaced by CLONED or FAILED.
    """
    done: List[Row] = []
    for row in rows:
        if row.state != WOULD_CLONE:
            done.append(row)
            continue
        print("   cloning %s (%s) from %s (%s) into %s"
              % (row.role, row.repo, row.url, row.source, row.path), file=out, flush=True)
        ok, detail = skillclone.clone(row.url, row.path)
        # On success the detail is "cloned <url>", which the row already shows; keeping it would
        # print the URL twice. A failure's detail is git's own last line and is the whole point.
        done.append(row._replace(state=CLONED if ok else FAILED, detail="" if ok else detail))
    return done


def verdict(rows: List[Row], applied: bool) -> str:
    """🔴 ONE LINE THAT CANNOT BE CONFUSED WITH ANOTHER OUTCOME, printed whatever happens.

    "all of them were already here" and "I cloned all of them" are different facts about the
    world and must not share a sentence; nor may "nothing to do" and "nothing could be tried".
    """
    total = len(rows)
    counts = {state: len([r for r in rows if r.state == state])
              for state in (PRESENT, WOULD_CLONE, CLONED, FAILED, UNRESOLVABLE)}
    failed = [r for r in rows if r.state == FAILED]
    unresolvable = [r for r in rows if r.state == UNRESOLVABLE]
    tail = ""
    if failed:
        tail += "  FAILED: %s." % "; ".join("%s (%s)" % (r.repo, r.detail) for r in failed)
    if unresolvable:
        tail += "  UNRESOLVABLE: %s." % "; ".join("%s (%s)" % (r.repo, r.detail)
                                                  for r in unresolvable)
    if not total:
        return ("VERDICT: EMPTY SET -- this deployment configures no sibling repos at all, so "
                "there was nothing to clone. That is an answer, not a failure: write "
                "sibling_repos in %s if you expected some." % deployment.config_path())
    if not applied:
        if counts[WOULD_CLONE]:
            return ("VERDICT: DRY RUN -- %d of %d configured sibling repos are missing and would "
                    "be cloned; %d already present; %d unresolvable. NOTHING WAS CHANGED. "
                    "Re-run with --apply.%s"
                    % (counts[WOULD_CLONE], total, counts[PRESENT], counts[UNRESOLVABLE], tail))
        if counts[PRESENT] == total:
            return ("VERDICT: NOTHING TO DO -- all %d configured sibling repos were ALREADY "
                    "PRESENT; nothing was cloned and nothing was changed." % total)
        return ("VERDICT: DRY RUN, NOTHING CLONEABLE -- %d of %d present, and the remaining %d "
                "could not be attempted at all. NOTHING WAS CHANGED.%s"
                % (counts[PRESENT], total, counts[FAILED] + counts[UNRESOLVABLE], tail))
    if counts[CLONED] and not failed and not unresolvable:
        return ("VERDICT: CLONED %d of %d configured sibling repos (%d were already present); "
                "every one is now on disk." % (counts[CLONED], total, counts[PRESENT]))
    if failed:
        return ("VERDICT: %d CLONE(S) FAILED of %d attempted -- %d cloned, %d already present, "
                "%d unresolvable.%s" % (len(failed), len(failed) + counts[CLONED], counts[CLONED],
                                        counts[PRESENT], counts[UNRESOLVABLE], tail))
    if unresolvable:
        return ("VERDICT: %d REPO(S) UNRESOLVABLE of %d -- %d cloned, %d already present, and "
                "nothing was guessed.%s"
                % (len(unresolvable), total, counts[CLONED], counts[PRESENT], tail))
    return ("VERDICT: NOTHING TO DO -- all %d configured sibling repos were ALREADY PRESENT; "
            "nothing was cloned and nothing was changed." % total)


def exit_code(rows: List[Row]) -> int:
    """Failure and unreachability outrank success, and they are not the same code."""
    if any(r.state == FAILED for r in rows):
        return EXIT_CLONE_FAILED
    if any(r.state == UNRESOLVABLE for r in rows):
        return EXIT_UNRESOLVABLE
    return EXIT_OK


def main(argv: Optional[List[str]] = None, out=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true",
                        help="actually clone (without it this changes nothing at all)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    out = out or sys.stdout

    rows = plan()
    if args.apply:
        # Under --json the per-repo naming goes to stderr: stdout must stay ONE parseable
        # document, and a progress line mixed into it turns a machine-readable answer into a
        # parse error -- which a caller would read as "the tool produced nothing".
        rows = apply(rows, sys.stderr if args.json else out)
    line = verdict(rows, args.apply)
    code = exit_code(rows)

    if args.json:
        print(json.dumps({"applied": args.apply,
                          "repos": [r._asdict() for r in rows],
                          "verdict": line,
                          "exit": code}, indent=1), file=out)
        return code

    width = max([len(r.role) for r in rows] or [4])
    for row in rows:
        mark = {PRESENT: "  ", WOULD_CLONE: "· ", CLONED: "+ ",
                FAILED: "🔴", UNRESOLVABLE: "🔴"}[row.state]
        # Both ends, always, for anything that involves a URL: a line that showed only the
        # remote would leave a reader unable to see WHERE it is going, and the configured root
        # is the half this tool exists to honour.
        where = "%s -> %s" % (row.url, row.path) if row.url else row.path
        bits = [b for b in (where, row.detail) if b]
        print("%s %-12s %-*s  %s" % (mark, row.state, width, row.role, "  ".join(bits)),
              file=out)
    print(file=out)
    print(line, file=out)
    return code


if __name__ == "__main__":
    sys.exit(main())
