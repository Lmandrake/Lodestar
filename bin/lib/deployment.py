"""This deployment's identity, read from data rather than written into code.

Lodestar runs for one person on his own machines, and nearly everything about that is a FACT
ABOUT THE INSTALLATION rather than about the system: whose home directory the jobs live in,
which interpreter can reach Graph, which Slack workspace gets the DM, which app registration
the token watcher uses. A second person installing Lodestar (ticket
`LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`, owner's rulings 2026-11-17) runs on a
very similar Mac with different accounts -- so the delta is identity and paths, never platform,
and every one of those facts belongs in `sync/deployment.json` beside the fleet registry.

This is deliberately the SAME SHAPE as `lib/boundary.py`, which already does exactly this job
for the private boundary. Follow that precedent rather than inventing a second scheme:

    deployment.owner_name()                 "Your Name"
    deployment.interpreter("graph")         the venv that can reach Graph
    deployment.sibling_repo("mail")         a configured root, present or not
    deployment.require_sibling_repo("mail") …or a RuntimeError naming the repo and its root
    deployment.m365("client_id")            this deployment's app registration
    deployment.github("handle")
    deployment.slack("dm_user")
    deployment.service_machine("bearing")   the ONE machine key that runs a singleton service

🔴 **A MISSING VALUE FAILS LOUDLY BY NAME. There is no fallback, and that is the whole point.**
`boundary.py` can default to "no host is private", because that fails CLOSED -- a store write
simply refuses. Nothing here has a safe default: a guessed home path writes a job into the
wrong account, a guessed client id authenticates nobody, a guessed outbox machine sends a reply
twice. So an absent config, or an absent key inside it, raises `ConfigError` naming the file and
the key, and the caller reports that rather than running.

**Why singleton SERVICES live in `machines.md`, not here.** Four constants used to pin "the one
machine that may do this" by key (`bearing_cycle.BEARING_MACHINE`, `holdqueue.OUTBOX_MACHINE`,
`calroute.CALENDAR_MACHINE`, `mailreconcile.REPAIR_MACHINE`). Every one of them is a statement
about a MACHINE, and `machines.md` is already the one place machine facts live (Role, Locks,
Labels, Hosts, Storage, Liveness). So they become a `Services` column there, read through
`service_machine()`, which refuses when zero or two machines claim a service -- the two failure
modes the constants existed to prevent: a row that never fires, and a reply sent twice. A
second person with one laptop writes `bearing, outbox, calendar, mailrepair` in one cell and
changes no code.

`LODESTAR_DEPLOYMENT_CONFIG` names another file, which is how a test exercises a SECOND
person's deployment without a second computer.

Stdlib only. Read-only. No model calls.
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

try:
    from . import mdtable, paths
except ImportError:  # pragma: no cover - direct execution from bin/
    import mdtable  # type: ignore
    import paths  # type: ignore

CONFIG_ENV = "LODESTAR_DEPLOYMENT_CONFIG"
_HERE = os.path.dirname(os.path.abspath(__file__))
#: Beside the code's own checkout, exactly like `boundary.DEFAULT_CONFIG`: a test that redirects
#: the board to a temp dir must not lose (or invent) the deployment it is running in.
DEFAULT_CONFIG = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "sync", "deployment.json")

#: Top-level keys the file may carry. An unknown key is refused, never ignored -- a typo in a
#: config that nothing validates is a value silently taking its default for ever.
KEYS = ("owner_name", "checkout_root", "logs_dir", "apps_dir",
        "interpreters", "sibling_repos", "m365", "github", "slack",
        "untracked_roots")
#: Keys whose value is a mapping of name -> string.
TABLE_KEYS = ("interpreters", "sibling_repos", "m365", "github", "slack")
#: Keys whose value is a list of strings.
LIST_KEYS = ("untracked_roots",)

#: The `Services` column of `machines.md`: singleton duties, at most one machine each.
SERVICES_COLUMN = "services"
#: Every singleton service a machine may claim. A name not listed here is a typo, and a typo in
#: this cell means a service silently has no machine -- so `service_machine` refuses it.
SERVICES = ("bearing", "outbox", "calendar", "mailrepair")

_CACHE: Dict[str, Dict[str, object]] = {}


class ConfigError(RuntimeError):
    """The deployment config is missing, unreadable, or lacks a value the caller needs.

    Always carries the file path and the key, because the fix is always "write that value".
    """


def config_path() -> str:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return os.path.expanduser(override)
    return os.path.join(paths.data_root(), "sync", "deployment.json")


def load(path: Optional[str] = None) -> Dict[str, object]:
    """The config as written. A missing file RAISES -- nothing here has a safe default."""
    path = os.path.expanduser(path) if path else config_path()
    try:
        stat = os.stat(path)
        key = "%s|%d|%d" % (path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        raise ConfigError(
            "no deployment config at %s. Lodestar will not guess this deployment's identity: "
            "a guessed home path installs a job into the wrong account and a guessed account id "
            "authenticates nobody. Copy sync/deployment.json from the repo and write your own "
            "values, or point %s at yours." % (path, CONFIG_ENV))
    if key in _CACHE:
        return _CACHE[key]
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise ConfigError("%s is unreadable: %s" % (path, error))
    if not isinstance(data, dict):
        raise ConfigError("%s is not a JSON object" % path)
    unknown = sorted(k for k in data if k not in KEYS and not k.startswith("_"))
    if unknown:
        raise ConfigError("%s: unknown key(s) %s. Refused rather than ignored: a key nothing "
                          "validates is a value silently taking a default for ever."
                          % (path, ", ".join(unknown)))
    for name in TABLE_KEYS:
        value = data.get(name)
        if value is not None and not isinstance(value, dict):
            raise ConfigError("%s: %r must be an object of name -> value" % (path, name))
    for name in LIST_KEYS:
        value = data.get(name)
        if value is not None and (not isinstance(value, list)
                                  or any(not isinstance(item, str) for item in value)):
            raise ConfigError("%s: %r must be a list of strings" % (path, name))
    _CACHE.clear()
    _CACHE[key] = data
    return data


def _string(key: str, path: Optional[str] = None) -> str:
    data = load(path)
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("%s: %r is missing or empty. Write it; there is no fallback."
                          % (config_path() if path is None else path, key))
    return value.strip()


def string_list(key: str, path: Optional[str] = None) -> List[str]:
    """A configured list of strings, or a refusal naming the key. 🔴 An ABSENT key raises, and
    an EMPTY list is returned as `[]` -- the two are different answers and a caller must be able
    to tell "nobody wrote this value" from "this deployment deliberately declares none."""
    where = config_path() if path is None else os.path.expanduser(path)
    data = load(path)
    if key not in data:
        raise ConfigError("%s: %r is missing. Write it (an empty list is a legitimate value and "
                          "says so explicitly); there is no fallback." % (where, key))
    value = data.get(key)
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigError("%s: %r must be a list of strings" % (where, key))
    return [item.strip() for item in value if item.strip()]


def untracked_roots(path: Optional[str] = None) -> List[str]:
    """Directories that hold projects, each scanned one level down for a `.lodestar-untracked`
    marker (`lib/untracked.py`). 🔴 DIRECTORIES, never marker paths: this file is synced, and an
    untracked project's name may live only in its own marker. `~/work` names nobody."""
    return string_list("untracked_roots", path)


def _from_table(table: str, name: str, path: Optional[str] = None) -> str:
    where = config_path() if path is None else os.path.expanduser(path)
    group = load(path).get(table)
    if not isinstance(group, dict):
        raise ConfigError("%s: %r is missing. Write it; there is no fallback." % (where, table))
    value = group.get(name)
    if not isinstance(value, str) or not value.strip():
        known = ", ".join(sorted(k for k in group if not k.startswith("_"))) or "(none)"
        raise ConfigError("%s: %s[%r] is missing or empty (have: %s). Write it; a guessed value "
                          "here is worse than a refusal." % (where, table, name, known))
    return value.strip()


# --------------------------------------------------------------------------- the owner


def owner_name(path: Optional[str] = None) -> str:
    """The person this deployment belongs to, as they write their own name."""
    return _string("owner_name", path)


# --------------------------------------------------------------------------- trees


#: 🔴 THERE IS NO `dev_root` HERE, AND THAT IS DELIBERATE (owner's ruling, 2026-11-18: *"I would
#: actually like to totally retire it, not have it as an optional convenience. We simply dont
#: need it in the design anymore, so it will certainly bite me at some point when I forget this
#: in the future. Make it entirely flexible for path, period."*). A PROJECT IS TRACKED WHEREVER
#: IT LIVES, so no value here names the parent directory projects sit under, and `dev_root` is
#: refused as an unknown key rather than ignored. Where to scan comes from the parents
#: `sync/registry.md`'s own rows name: `paths.project_roots()` for a read path that may not
#: raise, `skillclone.scan_roots()` where the caller must tell "could not look" from "looked and
#: found none". Never add the key back; a future session reading it re-adopts one tree root.


def checkout_root(path: Optional[str] = None) -> str:
    """Where third-party clones live. Not a project root: these are not Lodestar's to sweep."""
    return os.path.abspath(os.path.expanduser(_string("checkout_root", path)))


def logs_dir(path: Optional[str] = None) -> str:
    """Where a launchd job's stdout/stderr land. A job with no log is undiagnosable."""
    return os.path.abspath(os.path.expanduser(_string("logs_dir", path)))


def apps_dir(path: Optional[str] = None) -> str:
    """Where the wrapper `.app`s live (TCC is granted to the app, not the interpreter)."""
    return os.path.abspath(os.path.expanduser(_string("apps_dir", path)))


# --------------------------------------------------------------------------- interpreters


def interpreter(name: str, path: Optional[str] = None) -> str:
    """A named interpreter, expanded. Not checked for existence: a caller that needs it present
    says so with `require_interpreter`, and a caller merely rendering a template does not."""
    return os.path.abspath(os.path.expanduser(_from_table("interpreters", name, path)))


def require_interpreter(name: str, path: Optional[str] = None) -> str:
    """…and refuse by name when it is not executable, rather than failing inside a subprocess."""
    found = interpreter(name, path)
    if not os.access(found, os.X_OK):
        raise ConfigError("interpreter %r is configured as %s but is not executable there. "
                          "Install it or fix interpreters[%r] in %s."
                          % (name, found, name, config_path() if path is None else path))
    return found


def interpreters(path: Optional[str] = None) -> Dict[str, str]:
    group = load(path).get("interpreters") or {}
    return {k: str(v) for k, v in group.items() if not k.startswith("_")}


# --------------------------------------------------------------------------- sibling repos


def sibling_repo(name: str, path: Optional[str] = None) -> str:
    """A configured sibling-checkout root, expanded. May or may not exist on disk."""
    return os.path.abspath(os.path.expanduser(_from_table("sibling_repos", name, path)))


def sibling_repo_display(name: str, path: Optional[str] = None) -> str:
    return _from_table("sibling_repos", name, path)


def has_sibling_repo(name: str, path: Optional[str] = None) -> bool:
    """Whether it is actually there. 🔴 `False` means "not present", NEVER "present and empty":
    the two are different facts and a caller must not collapse them."""
    return os.path.isdir(sibling_repo(name, path))


def require_sibling_repo(name: str, path: Optional[str] = None) -> str:
    """…or refuse, naming the repo and where it was expected.

    Owner ruling 5 of 2026-11-17: a second person has access to every sibling repo and the
    install may clone what is missing, so absence is a thing to REPORT and fix, not a mode to
    silently degrade into.
    """
    found = sibling_repo(name, path)
    if not os.path.isdir(found):
        raise ConfigError("sibling repo %r is not at %s. Clone it there, or fix "
                          "sibling_repos[%r] in %s -- this is reported rather than skipped "
                          "because a tool that cannot see must say so."
                          % (name, found, name, config_path() if path is None else path))
    return found


def sibling_repos(path: Optional[str] = None) -> Dict[str, str]:
    group = load(path).get("sibling_repos") or {}
    return {k: str(v) for k, v in group.items() if not k.startswith("_")}


def missing_sibling_repos(path: Optional[str] = None) -> List[str]:
    """Every configured sibling repo that is not on disk, by name -- for a preflight that names
    what an install still owes rather than crashing on the first one."""
    return sorted(name for name in sibling_repos(path)
                  if not os.path.isdir(sibling_repo(name, path)))


# --------------------------------------------------------------------------- accounts


def m365(name: str, path: Optional[str] = None) -> str:
    """`client_id` or `tenant_id` for this deployment's app registration."""
    return _from_table("m365", name, path)


def github(name: str, path: Optional[str] = None) -> str:
    """`handle`, `noreply`, `board_repo` or `ssh_template`."""
    return _from_table("github", name, path)


def slack(name: str, path: Optional[str] = None) -> str:
    """`team` or `dm_user`."""
    return _from_table("slack", name, path)


# --------------------------------------------------------------------------- singleton services


def services_table(machines_path: Optional[str] = None) -> Dict[str, List[str]]:
    """machine key -> the singleton services that machine claims, from `machines.md`."""
    where = machines_path or paths.machines_file()
    try:
        with open(where, encoding="utf-8") as handle:
            rows = mdtable.parse(handle.read())
    except OSError:
        return {}
    out: Dict[str, List[str]] = {}
    for row in rows:
        key = (row.get("key") or "").strip().strip("`").lower()
        if not key:
            continue
        cell = (row.get(SERVICES_COLUMN) or "").strip().strip("`")
        out[key] = [part.strip().lower() for part in cell.split(",") if part.strip()]
    return out


def service_machine(service: str, machines_path: Optional[str] = None) -> str:
    """The ONE machine key that runs a singleton service.

    🔴 Refuses on zero and on two, because those are the exact failures the pinned constants
    existed to prevent: a due row that never fires, and the same reply sent twice. The answer is
    a `machines.md` edit, which travels by git -- so a handover is one pushed line, and the loser
    disarms itself at its next pull while the winner cannot act until the same line reaches it.
    """
    name = service.strip().lower()
    if name not in SERVICES:
        raise ConfigError("%r is not a singleton service (known: %s). A typo here means a "
                          "service silently has no machine." % (service, ", ".join(SERVICES)))
    table = services_table(machines_path)
    claimants = sorted(key for key, listed in table.items() if name in listed)
    where = machines_path or paths.machines_file()
    if not claimants:
        raise ConfigError("no machine claims the %r service. Add it to one machine's `Services` "
                          "cell in %s: unclaimed means this duty never runs, and Lodestar will "
                          "not pick a machine for you." % (name, where))
    if len(claimants) > 1:
        raise ConfigError("%d machines claim the %r service (%s) in %s. Exactly one may: two "
                          "would double-file, double-send, or race the same files."
                          % (len(claimants), name, ", ".join(claimants), where))
    return claimants[0]


def service_claimants(service: str, machines_path: Optional[str] = None) -> List[str]:
    """Every machine key claiming a singleton service. Usually one; zero and two are the two
    states a caller must distinguish, which is why this is separate from `service_machine`."""
    name = service.strip().lower()
    if name not in SERVICES:
        raise ConfigError("%r is not a singleton service (known: %s). A typo here means a "
                          "service silently has no machine." % (service, ", ".join(SERVICES)))
    table = services_table(machines_path)
    return sorted(key for key, listed in table.items() if name in listed)


def claims_service(service: str, here: Optional[str] = None,
                   machines_path: Optional[str] = None) -> bool:
    """Whether THIS machine is the one that runs a singleton service.

    The question every gate actually asks, and it needs three answers, not two:

    - **one claimant, and it is us** -> `True`, do the work.
    - **one claimant, and it is not us** -> `False`, stand down. The normal case on every other
      machine in the fleet.
    - **no claimant** -> `False`. A deployment that does not want this duty is legitimate (a
      second person may collect no calendar at all), so this is not an error — but it is also
      not invisible: `unclaimed_services()` lists it for a preflight to report by name.
    - 🔴 **two or more claimants** -> RAISES. This is the one state that must never run, because
      both machines would believe they are the one: a row fired twice, an archive with two
      writers. Refusing beats guessing.
    """
    claimants = service_claimants(service, machines_path)
    if len(claimants) > 1:
        where = machines_path or paths.machines_file()
        raise ConfigError("%d machines claim the %r service (%s) in %s. Exactly one may: two "
                          "would double-file, double-send, or race the same files."
                          % (len(claimants), service.strip().lower(), ", ".join(claimants), where))
    if not claimants:
        return False
    return (here or _this_key()).strip().lower() == claimants[0]


def _this_key() -> str:
    try:
        from . import machine
    except ImportError:  # pragma: no cover - direct execution from bin/
        import machine  # type: ignore
    return machine.key()


def unclaimed_services(machines_path: Optional[str] = None) -> List[str]:
    """Singleton duties no machine runs. Not a fault -- a deployment may want none of them --
    but never silent: an install preflight names these so an absence is a decision."""
    return [name for name in SERVICES
            if not service_claimants(name, machines_path)]


def unknown_services(machines_path: Optional[str] = None) -> Dict[str, List[str]]:
    """machine key -> service names in its cell that are not in `SERVICES`. Reported, never
    ignored: a misspelled duty looks exactly like an unclaimed one."""
    out: Dict[str, List[str]] = {}
    for key, listed in services_table(machines_path).items():
        bad = sorted(name for name in listed if name not in SERVICES)
        if bad:
            out[key] = bad
    return out


def refuse_without_config(stream=None) -> None:
    """Print one sentence and exit 2 when this deployment has no usable config.

    🔴 FOR AN ENTRY POINT, CALLED BEFORE THE IMPORTS THAT READ A VALUE. A command that cannot do
    anything without the config SHOULD refuse -- running one under a guessed identity is worse
    than not running it -- but a person who just cloned the repo deserves a sentence, not a
    traceback out of an import line. Measured 2026-11-17 from a bare clone: six commands died
    with `lib.deployment.ConfigError` printed as a stack trace, which says the same thing far
    less legibly and looks like a bug in Lodestar rather than a step the installer has not done.

    A LIBRARY must not call this: a library's job is to raise where the caller can report it,
    and a module-level read that exits the process decides the fate of every command that
    imports it (which is how `sync.py` and the whole sweep died on an unconfigured clone, from
    a constant in `lib/mirrors.py` it never used). Libraries went lazy instead.
    """
    import sys
    try:
        load()
    except ConfigError as error:
        print("REFUSED: %s" % error, file=stream or sys.stderr)
        raise SystemExit(2)


def main(argv: Optional[List[str]] = None) -> int:
    """`python3 bin/lib/deployment.py` -- what this deployment says about itself."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = load()
    except ConfigError as error:
        print("REFUSED: %s" % error)
        return 2
    report = {
        "config": config_path(),
        "owner_name": data.get("owner_name"),
        "interpreters": sorted(interpreters()),
        "sibling_repos_missing": missing_sibling_repos(),
        "services": {s: _service_or_error(s) for s in SERVICES},
        "unknown_services": unknown_services(),
    }
    if args.json:
        print(json.dumps(report, indent=1, sort_keys=True))
        return 0
    print("config        %s" % report["config"])
    print("owner         %s" % report["owner_name"])
    print("interpreters  %s" % ", ".join(report["interpreters"]))
    missing = report["sibling_repos_missing"]
    print("siblings      %s" % ("all present" if not missing
                                else "MISSING: " + ", ".join(missing)))
    for service, value in sorted(report["services"].items()):
        print("service %-10s %s" % (service, value))
    for key, bad in sorted(report["unknown_services"].items()):
        print("UNKNOWN service name(s) on %s: %s" % (key, ", ".join(bad)))
    return 0


def _service_or_error(service: str) -> str:
    try:
        return service_machine(service)
    except ConfigError as error:
        return "REFUSED: %s" % error


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(main())
