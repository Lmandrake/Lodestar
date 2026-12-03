#!/usr/bin/env python3
"""What this machine still owes before Lodestar can run here, named one line at a time.

    install_preflight.py            # one line per check; exit 1 if anything BLOCKS
    install_preflight.py --json
    install_preflight.py --jobs     # also render every LaunchAgent template and report

The entry point for a second person's install (ticket
`LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`, section E; owner's rulings 2026-11-17).
A second person installs on a very similar Mac with his own accounts, with the first person sitting
beside him -- so what this must do is say, in words, exactly what is missing, rather than crash on
the first absence and make him bisect the install by hand.

🔴 **THREE VERDICTS, AND THE MIDDLE ONE IS THE POINT.** `OK` / `MISSING` / `BLOCKED`.

    OK        this is in place.
    MISSING   something is absent and the install can proceed without it, naming what is lost.
              A sibling repo he deliberately does not want, a job he will not run. NOT a failure.
    BLOCKED   nothing will work until this is fixed. Exit 1.

The distinction exists because this project's hardest-won rule is that **"reachable and empty"
and "could not look" are different facts**. A preflight that reports every absence as a failure
teaches its reader to ignore it; one that reports nothing teaches him to trust a broken install.

🔴 **IT NEVER FIXES ANYTHING AND IT NEVER GUESSES.** Read-only, stdlib-only, no network, no
model calls. Each row says what to do, and a human does it. In particular it does not clone a
missing sibling repo: ruling 5 of 2026-11-17 permits the install to clone them, but choosing to
is his call, and a preflight that silently fetched eight repositories would be doing the install
rather than describing it.

What the four authored files are, and why exactly four: everything else arrives in the clone.
`machines.md` (this machine's row and its duties), `sync/deployment.json` (who and where),
`sync/private-store.json` (his own boundary), `sync/registry.md` (which repos participate). That
number is asserted by `tests/test_second_identity.py` so it cannot grow unnoticed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from lib import deployment, paths  # noqa: E402

OK = "OK"
MISSING = "MISSING"
BLOCKED = "BLOCKED"

#: The four files a person authors for his own deployment. Everything else is in the clone.
AUTHORED = (
    ("machines.md", "this machine's row: Key, Role, Labels, Storage, and its Services duties"),
    ("sync/deployment.json", "who this deployment belongs to, and where its trees and "
                             "interpreters are"),
    ("sync/private-store.json", "his own private boundary, standing beside anyone else's"),
    ("sync/registry.md", "which repositories participate in the sweep"),
)

Row = Tuple[str, str, str]      # (verdict, subject, what to do or what is lost)


def repo_root() -> str:
    """Code and template repository root."""
    return paths.root()


def data_root() -> str:
    """Personal/board data repository root."""
    return paths.data_root()


def check_authored() -> List[Row]:
    """The four files. A missing one BLOCKS: nothing downstream can be answered without it."""
    rows: List[Row] = []
    for rel, what in AUTHORED:
        path = os.path.join(data_root(), rel)
        if os.path.isfile(path):
            rows.append((OK, rel, what))
        else:
            rows.append((BLOCKED, rel, "write it at %s -- %s. Copy the matching *.example.* "
                                       "template from the code repo and replace every value."
                                       % (path, what)))
    return rows


def check_config() -> List[Row]:
    """Every value the code asks for, resolved from the config. One row per group, because a
    reader fixing a config wants to know which GROUP is wrong, not twenty identical lines."""
    rows: List[Row] = []
    try:
        deployment.load()
    except deployment.ConfigError as error:
        return [(BLOCKED, "deployment config", str(error))]
    rows.append((OK, "deployment config", deployment.config_path()))

    try:
        rows.append((OK, "owner", deployment.owner_name()))
    except deployment.ConfigError as error:
        rows.append((BLOCKED, "owner", str(error)))

    # 🔴 No "dev root" row: `dev_root` is retired (owner, 2026-11-18) and a project is tracked
    # wherever it lives, so there is no single parent directory to preflight. What a project's
    # location has to satisfy is checked per row by `bin/validate.py`.
    for name, getter in (("checkout root", deployment.checkout_root),
                         ("logs dir", deployment.logs_dir),
                         ("apps dir", deployment.apps_dir)):
        try:
            value = getter()
        except deployment.ConfigError as error:
            rows.append((BLOCKED, name, str(error)))
            continue
        if os.path.isdir(value):
            rows.append((OK, name, value))
        else:
            # Not BLOCKED: `mkdir -p` is part of the install, and launchd creates a log file in
            # an existing directory but not the directory itself -- so this is worth saying.
            rows.append((MISSING, name, "%s does not exist yet; `mkdir -p %s`" % (value, value)))
    return rows


def check_interpreters() -> List[Row]:
    """Each named interpreter. The pinned one BLOCKS; the others only block the jobs that need
    them, so they are MISSING with the loss named."""
    rows: List[Row] = []
    try:
        table = deployment.interpreters()
    except deployment.ConfigError as error:
        return [(BLOCKED, "interpreters", str(error))]
    needs = {
        "pinned": "every Python LaunchAgent's first argument",
        "graph": "mail, calendar and the press worker (the only interpreter that reaches Graph)",
        "graph3": "the hold-queue sender and Bearing's mail steps",
        "slack": "posting to Slack",
        "slack3": "Bearing's Slack scan and its DM",
        "lodestar_venv": "the Bearing cycle, run through its wrapper .app",
    }
    for name in sorted(table):
        path = deployment.interpreter(name)
        why = needs.get(name, "a job that names it")
        if os.access(path, os.X_OK):
            rows.append((OK, "interpreter %s" % name, path))
        elif name == "pinned":
            rows.append((BLOCKED, "interpreter pinned",
                         "no executable at %s. Install uv 3.13 and link it there "
                         "(design/specs/PYTHON_INTERPRETER_POLICY.md); it is %s." % (path, why)))
        else:
            rows.append((MISSING, "interpreter %s" % name,
                         "not at %s -- without it: %s" % (path, why)))
    return rows


def check_siblings() -> List[Row]:
    """Sibling checkouts. Always MISSING, never BLOCKED: ruling 5 of 2026-11-17 is that the
    install MAY clone them, and a repo he deliberately does not want is a decision."""
    rows: List[Row] = []
    try:
        table = deployment.sibling_repos()
    except deployment.ConfigError as error:
        return [(BLOCKED, "sibling repos", str(error))]
    loses = {
        "mail": "the mail archive, its census and calendar collection",
        "machinist": "macOS preference, permission and power recipes",
        "graphaccess": "all Outlook mail and calendar access",
        "slackmaster": "all Slack reading and posting",
        "knowledge_graph": "name and acronym resolution in notes and alerts",
        "workflows": "the handoff tool and shared workflow tooling",
        "filing": "one filing destination for what Bearing reads",
        "personalcomms": "personal Gmail drafts in the Companion",
    }
    for name in sorted(table):
        path = deployment.sibling_repo(name)
        if os.path.isdir(path):
            rows.append((OK, "repo %s" % name, path))
        else:
            rows.append((MISSING, "repo %s" % name,
                         "not at %s -- without it: %s. Clone it there, or drop the entry from "
                         "sibling_repos if you do not want it."
                         % (path, loses.get(name, "whatever names it"))))
    return rows


def check_private_store() -> List[Row]:
    """🔴 Does this deployment KNOW its private data repo, and can it reach it? (owner,
    2026-11-18, ticket `LODESTAR_DEMAND_PRIVATE_STORE_LOUDLY_OFFER_TO_MAKE_IT`.)

    `check_authored` above reports only that the FILE exists -- on a fresh clone that is the
    first person's copy, so it says `OK` while this deployment knows nothing. This row reads the
    config's content and the checkout's reality instead, and maps the four outcomes of
    `lib/privatestore.status` onto the three verdicts:

        NO_CONFIG   -> BLOCKED  could not look: the `host` key is absent or unreadable
        NOT_CLONED  -> BLOCKED  a failure: the config names a store that is not here
        EMPTY       -> OK       an empty set, legitimate: a store present on a fresh install
        HEALTHY     -> OK

    EMPTY is deliberately `OK` and not `MISSING`: there is nothing to do about it, and a row that
    nags about a correct fresh install is a row people learn to skip.
    """
    try:
        from lib import privatestore
        st = privatestore.status()
    except Exception as error:  # noqa: BLE001 - name the failure; never report a verdict from it
        return [(BLOCKED, "private store", "the check itself failed, so NOTHING is known about "
                                           "the private store: %s" % error)]
    if st.verdict == privatestore.HEALTHY:
        return [(OK, "private store", st.detail)]
    if st.verdict == privatestore.EMPTY:
        return [(OK, "private store", st.detail)]
    return [(BLOCKED, "private store",
             "%s. Without it the prose guard, the Reckoning, beacon evidence and every ticket "
             "overlay have nowhere to write. Fix it with `bin/private_store_check.py --create "
             "<dir>` (a new store patterned on this repo's directory shape, never its contents) "
             "or `--point <path>` (one you already have; add `--remote <url>` to clone it). A "
             "PRIVATE repo on any host is fine, github.com included." % st.detail)]


def check_machine() -> List[Row]:
    """This machine's registry row, and the singleton duties. An unclaimed duty is MISSING (a
    deployment may want none of them); a doubly-claimed one BLOCKS, because both machines would
    believe they are the one."""
    rows: List[Row] = []
    try:
        from lib import machine
        key = machine.key()
    except Exception as error:  # noqa: BLE001 - identity failure must still report
        return [(BLOCKED, "machine identity", str(error))]
    rows.append((OK, "machine key", key))
    try:
        role = machine.role()
        rows.append((OK, "machine role", role))
    except Exception as error:  # noqa: BLE001
        rows.append((BLOCKED, "machine role",
                     "%s. Add a row to machines.md; Lodestar will not guess a role, because a "
                     "wrong one corrupts the sync soft-lock and mislabels history." % error))
    try:
        from lib import agent_storage
        rows.append((OK, "agent storage", agent_storage.root()))
    except Exception as error:  # noqa: BLE001
        rows.append((BLOCKED, "agent storage", str(error)))

    for service in deployment.SERVICES:
        try:
            claimants = deployment.service_claimants(service)
        except deployment.ConfigError as error:
            rows.append((BLOCKED, "service %s" % service, str(error)))
            continue
        if len(claimants) == 1:
            rows.append((OK, "service %s" % service,
                         "%s%s" % (claimants[0], " (this machine)" if claimants[0] == key else "")))
        elif not claimants:
            rows.append((MISSING, "service %s" % service,
                         "no machine claims it, so this duty never runs. Add `%s` to one "
                         "machine's Services cell in machines.md if you want it."
                         % service))
        else:
            rows.append((BLOCKED, "service %s" % service,
                         "%d machines claim it (%s). Exactly one may: two would double-file, "
                         "double-send, or race the same files."
                         % (len(claimants), ", ".join(claimants))))
    unknown = deployment.unknown_services()
    for machine_key, bad in sorted(unknown.items()):
        rows.append((BLOCKED, "services on %s" % machine_key,
                     "unknown duty name(s) %s -- a misspelled duty looks exactly like an "
                     "unclaimed one, so it is refused rather than ignored. Known: %s."
                     % (", ".join(bad), ", ".join(deployment.SERVICES))))
    return rows


def check_jobs() -> List[Row]:
    """Render every committed job template for this machine. A template that cannot render is a
    job nobody can install, and the failure would otherwise surface at `launchctl bootstrap`."""
    rows: List[Row] = []
    try:
        from lib import jobtemplate
        table = jobtemplate.tokens()
        names = jobtemplate.templates()
    except Exception as error:  # noqa: BLE001
        return [(BLOCKED, "job templates", str(error))]
    for rel in names:
        src = os.path.join(repo_root(), rel)
        try:
            out = jobtemplate.render_file(src, table)
        except Exception as error:  # noqa: BLE001 - every failure is the same row
            rows.append((BLOCKED, rel, str(error)))
            continue
        rows.append((OK, rel, "renders, %d bytes" % len(out)))
    return rows


def run(jobs: bool = False) -> List[Row]:
    rows = check_authored()
    if any(verdict == BLOCKED for verdict, _, _ in rows):
        # Without the four files nothing below can be answered, and twenty cascading BLOCKED
        # rows would bury the four that matter.
        return rows
    rows += (check_config() + check_private_store() + check_machine() + check_interpreters()
             + check_siblings())
    if jobs:
        rows += check_jobs()
    return rows


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--jobs", action="store_true",
                        help="also render every LaunchAgent template and report")
    args = parser.parse_args(argv)
    rows = run(jobs=args.jobs)
    blocked = [r for r in rows if r[0] == BLOCKED]
    missing = [r for r in rows if r[0] == MISSING]
    if args.json:
        print(json.dumps({"rows": [{"verdict": v, "subject": s, "detail": d}
                                   for v, s, d in rows],
                          "blocked": len(blocked), "missing": len(missing),
                          "ok": len(rows) - len(blocked) - len(missing)},
                         indent=1))
        return 1 if blocked else 0
    width = max(len(s) for _, s, _ in rows) if rows else 10
    for verdict, subject, detail in rows:
        mark = {OK: "  ", MISSING: "· ", BLOCKED: "🔴"}[verdict]
        print("%s %-7s %-*s  %s" % (mark, verdict, width, subject, detail))
    print()
    if blocked:
        print("%d BLOCKED: nothing will work until each is fixed." % len(blocked))
    if missing:
        print("%d missing but not blocking -- each line says what is lost." % len(missing))
    if not blocked and not missing:
        print("Everything this deployment names is in place.")
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
