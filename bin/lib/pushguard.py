"""Refuse a push whose destination is not the repo the registry declares (owner card 2026-10-28).

The card, approved 08:25: "I also add a guard to the sync so any machine refuses to push to a repo
whose GitHub name changed, until it has switched." The hazard it closes: a private repo is renamed
`<Name>-dev` and a NEW public repo takes `<Name>`. A machine that has not converged the rehome
still holds `origin = …/<Name>.git`, which now names the public repository, and an ordinary push
from it would publish private history there. This is the Phase 3 enforcement that
`sync.declared_remote_audit` reports on, for PUSH only; fetches and pulls are not gated here
(an unrelated public history is halted separately by `gitutil.upstream_rewrite`).

Compared with `skillclone.same_remote`, never string equality: ssh vs. https for the same repo is
not a mismatch. Every URL the push could reach is checked: origin's fetch URL, every push URL, and
the remote the current branch actually pushes to when that is not origin. A row with no declared
`Remote` is not checked (there is nothing to compare against); `declared_remote_audit` lists it.
"""

import os
from typing import List, Optional

from . import gitutil, registry, skillclone


def _push_remote(repo: str) -> str:
    """The remote `git push` with no arguments would use for HEAD's branch (default origin)."""
    code, out, _ = gitutil.run(repo, "for-each-ref", "--format=%(push:remotename)",
                               "refs/heads/%s" % (gitutil.current_branch(repo) or ""), timeout=30)
    name = out.strip() if code == 0 else ""
    return name or "origin"


def destinations(repo: str) -> List[str]:
    """Every URL a plain push from `repo` could write to, as git resolves them (insteadOf applied)."""
    urls = []  # type: List[str]
    for remote in dict.fromkeys(["origin", _push_remote(repo)]):
        fetch_url, push_urls = gitutil.remote_endpoints(repo, remote)
        for url in ([fetch_url] if fetch_url else []) + push_urls:
            if url not in urls:
                urls.append(url)
    return urls


def refusal(repo: str, declared: str) -> Optional[str]:
    """Why a push from `repo` must not happen, or None. `declared` is the registry's Remote."""
    if not declared:
        return None
    urls = destinations(repo)
    if not urls:
        return ("NOT pushed: no origin configured, and the registry declares %s — needs you"
                % declared)
    # git reports `urls` with `url.<base>.insteadOf` already applied, so the declaration is
    # put through the same rewriting (`ls-remote --get-url`, no network) and either form counts.
    code, resolved, _ = gitutil.run(repo, "ls-remote", "--get-url", declared, timeout=30)
    accepted = [declared] + ([resolved.strip()] if code == 0 and resolved.strip() else [])
    differing = [url for url in urls
                 if not any(skillclone.same_remote(url, ok) for ok in accepted)]
    if not differing:
        return None
    return ("NOT pushed: origin %s does not match the registry's declared Remote %s (a renamed "
            "repo's old name may now be a different, public repository); converge the rehome "
            "(`bin/lifecycle.py converge`) before this machine pushes — needs you"
            % (", ".join(differing), declared))


def refusal_for(repo: str) -> Optional[str]:
    """`refusal` for a checkout located by path in the registry; None when it is not registered."""
    real = os.path.realpath(os.path.expanduser(repo))
    for entry in registry.entries():
        if os.path.realpath(os.path.expanduser(entry.path)) == real:
            return refusal(repo, entry.remote)
    return None
