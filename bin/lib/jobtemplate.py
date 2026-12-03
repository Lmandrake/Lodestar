"""Render a launchd job template into a plist for THIS deployment.

Lodestar's eleven LaunchAgents and its systemd unit are the one place where a path has to be
absolute and literal: launchd reads no shell rc file, expands no `~`, and a job whose
`ProgramArguments[0]` is wrong simply never runs. So the committed files under `sync/` named
every path absolutely, under one person's home -- 63 of this repo's 73 real in-code literals,
and the single biggest thing blocking a second person's install (ticket
`LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`). `bin/install_sync_agent.sh` was
already honest about it: it compared `$HOME` to the literal and refused. That refusal was the
specification for this module.

So the committed files become TEMPLATES carrying `@TOKEN@` placeholders, and an install renders
one for the machine it is running on:

    jobtemplate.render_text(text)          -> plist text with every token substituted
    jobtemplate.render(src, dest)          -> write it, after proving it parses
    jobtemplate.tokens()                   -> the substitution table, from config
    jobtemplate.unresolved(text)           -> tokens a template uses that nothing defines

🔴 **AN UNKNOWN TOKEN IS A REFUSAL, NEVER AN EMPTY STRING.** A plist with
`<string></string>` for its program is a job that loads and does nothing, which is the worst
outcome available here: launchd reports it as installed. `render_text` raises on any `@TOKEN@`
it cannot resolve, naming the token and the template.

🔴 **A RENDERED PLIST IS PROVED TO PARSE BEFORE IT IS WRITTEN, UNDER `plistlib` AND NOT ONLY
`plutil -lint`.** Measured 2026-11-10: four installed plists carried a bare `--` inside an XML
comment, which `plutil` accepts and expat rejects; the symptom was `bin/check.py` dying before
its first row, i.e. a plist defect presenting as a broken health checker. `plistlib` uses expat,
so parsing the rendered bytes here catches exactly that class before it reaches launchd.

Tokens, and why each is a token rather than a literal:

    @HOME@        this account's home. The one value launchd will not expand for us.
    @PY@          the pinned interpreter (`interpreters.pinned`), 3.13 via uv.
    @GRAPH_PY@    the graphaccess venv: the only interpreter that can reach Graph.
    @LODESTAR@    this checkout of Lodestar.
    @STATE@       machine-local execution state (`~/dev/.lodestar`), watched by one job.
    @LOGS@        where a job's stdout/stderr land. A job with no log is undiagnosable.
    @APPS@        the wrapper `.app`s: TCC is granted to the app, not the interpreter, so
                  swapping the interpreter inside one needs no re-grant.
    @USER@        the account name (systemd `User=`/`Group=`; launchd needs no such line,
                  since a LaunchAgent already runs as the user who bootstrapped it).

Stdlib only. Read-only with respect to the templates; the only write is the rendered output.
"""

from __future__ import annotations

import os
import plistlib
import re
from typing import Dict, List, Optional

try:
    from . import deployment, paths
except ImportError:  # pragma: no cover - direct execution from bin/
    import deployment  # type: ignore
    import paths  # type: ignore

TOKEN = re.compile(r"@([A-Z0-9_]+)@")

#: Where the committed templates live, and the suffix that marks one.
TEMPLATE_DIR = "sync"


class TemplateError(RuntimeError):
    """A template uses a token nothing defines, or its render does not parse."""


def tokens(home: Optional[str] = None, config: Optional[str] = None) -> Dict[str, str]:
    """The substitution table for this deployment, every value absolute and expanded.

    `home` overrides `$HOME` (a test, or an install rendering for a sandbox). Everything else
    comes from `sync/deployment.json`, so there is no value here a second person cannot change
    without touching code.
    """
    here = os.path.abspath(os.path.expanduser(home or os.path.expanduser("~")))
    table = {
        "HOME": here,
        # The account name, for systemd's User=/Group=. Derived from HOME's last component so a
        # `--home` render stays self-consistent; `getpass` would answer for the running user,
        # which is a different question when rendering for a sandbox.
        "USER": os.path.basename(here),
        "PY": deployment.interpreter("pinned", config),
        "LODESTAR": os.path.abspath(paths.root()),
        # 🔴 There is NO `@DEV@` token: `dev_root` is retired (owner, 2026-11-18) and a project
        # is tracked wherever it lives, so no single parent directory is a fact about this
        # deployment. No committed template used it [measured 2026-11-18: 0 hits]. A template
        # reaching for one is refused by name in `render_text`, never substituted empty — which
        # is the right answer, because a job needing a project root reads the registry.
        "STATE": paths.state_dir(),
        "LOGS": deployment.logs_dir(config),
        "APPS": deployment.apps_dir(config),
    }
    # The Graph interpreter is optional: a deployment that drops Graph (no `graph` entry)
    # still renders every job that does not use it. A template that DOES use @GRAPH_PY@ is
    # then refused by name in render_text, never substituted empty.
    if "graph" in deployment.interpreters(config):
        table["GRAPH_PY"] = deployment.interpreter("graph", config)
    return table


def unresolved(text: str, table: Optional[Dict[str, str]] = None) -> List[str]:
    """Tokens the template uses that the table does not define, sorted and de-duplicated."""
    known = set(table if table is not None else tokens())
    return sorted({name for name in TOKEN.findall(text) if name not in known})


def render_text(text: str, table: Optional[Dict[str, str]] = None,
                where: str = "<template>") -> str:
    """Substitute every token. Raises on any the table does not define."""
    table = tokens() if table is None else table
    missing = unresolved(text, table)
    if missing:
        raise TemplateError(
            "%s uses token(s) %s that this deployment does not define (have: %s). Refused "
            "rather than substituted empty: a plist with an empty program loads and does "
            "nothing, which launchd reports as installed."
            % (where, ", ".join("@%s@" % m for m in missing), ", ".join(sorted(table))))
    return TOKEN.sub(lambda m: table[m.group(1)], text)


def render_file(src: str, table: Optional[Dict[str, str]] = None) -> bytes:
    """Read a template, render it, and PROVE it parses under plistlib (expat) before returning.

    A `.plist` is parsed; anything else (a systemd unit, a shell launcher) is rendered only --
    there is no parser to hold it to, and claiming one would be the "a passing check is not a
    measured thing" failure this repo keeps paying for.
    """
    with open(src, encoding="utf-8") as handle:
        text = handle.read()
    out = render_text(text, table, where=src).encode("utf-8")
    if src.endswith(".plist"):
        try:
            plistlib.loads(out)
        except Exception as error:  # noqa: BLE001 - any parse failure is the same refusal
            raise TemplateError(
                "%s renders to a plist that does not parse: %s. `plutil -lint` is necessary "
                "and NOT sufficient -- it accepts a bare `--` inside an XML comment that expat "
                "rejects (measured 2026-11-10, four installed jobs)." % (src, error))
    return out


def render(src: str, dest: str, table: Optional[Dict[str, str]] = None) -> str:
    """Render `src` to `dest` atomically. Returns `dest`."""
    out = render_file(src, table)
    tmp = dest + ".tmp"
    with open(tmp, "wb") as handle:
        handle.write(out)
    os.replace(tmp, dest)
    return dest


def template_path(label: str, repo: Optional[str] = None) -> str:
    """The committed template for a launchd label, e.g. `com.lodestar.sync`."""
    return os.path.join(repo or paths.root(), TEMPLATE_DIR, label + ".plist")


def templates(repo: Optional[str] = None) -> List[str]:
    """Every committed job template, repo-relative and sorted."""
    base = os.path.join(repo or paths.root(), TEMPLATE_DIR)
    out = [os.path.join(TEMPLATE_DIR, name) for name in sorted(os.listdir(base))
           if name.endswith(".plist")]
    systemd = os.path.join(base, "systemd")
    if os.path.isdir(systemd):
        out += [os.path.join(TEMPLATE_DIR, "systemd", name)
                for name in sorted(os.listdir(systemd))]
    return out


def main(argv: Optional[List[str]] = None) -> int:
    """`python3 bin/lib/jobtemplate.py <label|path> [--out FILE]` -- render one job.

    With no `--out` it prints the rendered text, which is how an installer reviews a job before
    it installs one, and how a person reads what a token resolved to on this machine.
    """
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", nargs="?",
                        help="a launchd label (com.lodestar.sync) or a path to a template")
    parser.add_argument("--out", help="write here instead of printing")
    parser.add_argument("--home", help="render for this HOME instead of the current one")
    parser.add_argument("--list", action="store_true", help="list committed templates")
    parser.add_argument("--tokens", action="store_true", help="show the substitution table")
    args = parser.parse_args(argv)

    if args.list:
        for rel in templates():
            print(rel)
        return 0
    try:
        table = tokens(home=args.home)
    except deployment.ConfigError as error:
        print("REFUSED: %s" % error)
        return 2
    if args.tokens:
        for name, value in sorted(table.items()):
            print("@%-10s %s" % (name + "@", value))
        return 0
    if not args.target:
        parser.error("name a label or template path (or pass --list / --tokens)")
    src = args.target if os.path.exists(args.target) else template_path(args.target)
    try:
        out = render_file(src, table)
    except (OSError, TemplateError) as error:
        print("REFUSED: %s" % error)
        return 2
    if args.out:
        with open(args.out, "wb") as handle:
            handle.write(out)
        print("wrote %s" % args.out)
    else:
        print(out.decode("utf-8"), end="")
    return 0


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(main())
