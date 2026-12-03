"""Each machine's current network addresses, recorded in the private store so another machine can find it.

Why: 2026-11-06 the Desktop could not find the second machine on a managed Wi-Fi network (its key is NXDOMAIN in that DNS and
its old DHCP address went to another machine). Every sync sweep calls `emit()`; `lodestar_host.py` reads.

One writer per file: `lodestar/hosts/<machine-key>.json` in the private store is written only by that
machine. IPs are internal to a private network, so this NEVER goes to the github.com Lodestar repo (privatestore refuses
a checkout that could push elsewhere). The file is rewritten only when something other than the
timestamps and the Lodestar commit changed, or when it is older than REFRESH_S, so an unchanged machine
does not churn git hourly yet a stale record stays distinguishable from a stable one. The sweep itself
commits and pushes the file, by pathspec, like the other private-store files.
"""

import ipaddress
import json
import os
import re
import subprocess
import time
from typing import Dict, List, Optional, Tuple

try:
    from lib import machine, paths, privatestore
except ImportError:  # pragma: no cover
    import machine  # type: ignore
    import paths  # type: ignore
    import privatestore  # type: ignore

SUBDIR = os.path.join("lodestar", "hosts")
REFRESH_S = 6 * 3600          # rewrite at least this often even when nothing changed
PULL_AFTER_S = 600            # reader pulls when the record is older than this
STALE_S = 8 * 3600            # reader says STALE past this
VOLATILE = ("generated_at", "generated_epoch", "lodestar_commit")


def _run(cmd: List[str], timeout: float = 10) -> str:
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def parse_ifconfig(text: str) -> Dict[str, str]:
    """{interface: first IPv4} for every non-loopback interface that has one."""
    out: Dict[str, str] = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9]+):", line)
        if m:
            cur = m.group(1)
            continue
        m = re.match(r"^\s+inet (\d+\.\d+\.\d+\.\d+)", line)
        if m and cur and cur != "lo0" and cur not in out and not m.group(1).startswith("127."):
            out[cur] = m.group(1)
    return out


def default_interface(text: str) -> Optional[str]:
    m = re.search(r"^\s*interface:\s*(\S+)", text, re.M)
    return m.group(1) if m else None


def _on_site() -> Optional[bool]:
    """Augur's machine.vpn.on_site, the repo's existing detector; None when unreadable."""
    try:
        from lib import augur_reader
        v = augur_reader.shared_reader().get().machine("vpn")
        if isinstance(v, dict) and isinstance(v.get("on_site"), bool):
            return v["on_site"]
    except Exception:
        pass
    return None


def _ssid() -> Optional[str]:
    try:
        from lib import netwatch
        return netwatch.wifi_ssid()
    except Exception:
        return None


def _commit() -> Optional[str]:
    return _run(["git", "-C", paths.root(), "rev-parse", "--short", "HEAD"]).strip() or None


def collect(key: Optional[str] = None, now: Optional[float] = None) -> Dict:
    now = time.time() if now is None else now
    host = _run(["scutil", "--get", "LocalHostName"]).strip()
    route = _run(["route", "-n", "get", "default"])
    return {
        "machine": key or machine.key(),
        "hostname": host or None,
        "mdns_name": (host + ".local") if host else None,
        "interfaces": parse_ifconfig(_run(["ifconfig"])),
        "default_interface": default_interface(route),
        "ssid": _ssid(),
        "on_site": _on_site(),
        "lodestar_commit": _commit(),
        "generated_epoch": round(now, 1),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
    }


def path_for(key: str, store: str) -> str:
    return os.path.join(store, SUBDIR, key + ".json")


def load(key: str, store: str) -> Optional[Dict]:
    try:
        with open(path_for(key, store), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def changed(old: Optional[Dict], new: Dict) -> bool:
    if old is None:
        return True
    strip = lambda d: {k: v for k, v in d.items() if k not in VOLATILE}  # noqa: E731
    return strip(old) != strip(new)


def write_if_needed(store: str, rec: Dict) -> bool:
    """Write rec when it differs from the stored record or the stored one is older than REFRESH_S."""
    old = load(rec["machine"], store)
    age = rec["generated_epoch"] - float((old or {}).get("generated_epoch") or 0)
    if not (changed(old, rec) or age >= REFRESH_S or age < 0):
        return False
    path = path_for(rec["machine"], store)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    return True


def emit() -> Optional[bool]:
    """Sweep hook: never raises. True written, False unchanged, None no private store here."""
    try:
        store = privatestore.root()
        return write_if_needed(store, collect())
    except Exception:
        return None


# ------------------------------------------------------------------ reading

def resolve(name: str, roles: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Machine key from a key or a role alias (laptop, desktop) via machines.md."""
    n = name.strip().lower()
    table = machine.roles() if roles is None else roles
    if n in table:
        return n
    for k, r in table.items():
        if r.lower() == n:
            return k
    return None


_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _is_link_local(ip: str) -> bool:
    try:
        return ipaddress.IPv4Address(ip).is_link_local
    except ValueError:
        return ip.startswith("169.254.")


def _is_cgnat(ip: str) -> bool:
    try:
        return ipaddress.IPv4Address(ip) in _CGNAT
    except ValueError:
        return False


def _is_tunnel(iface: str) -> bool:
    return iface.startswith(("utun", "tun", "ppp", "ipsec"))


def candidate_interfaces(rec: Dict) -> List[Tuple[str, str]]:
    """Recorded (interface, ip) pairs ordered best-first for remote reachability.

    When off-site (`on_site is False`), an active VPN tunnel (`utun*`) beats a local LAN `en*`
    interface even on split-tunnel VPNs. Otherwise the OS `default_interface` wins whether it is
    physical or a full-tunnel VPN `utun*`, followed by other physical interfaces, then tunnels.
    Link-local (`169.254.0.0/16`) addresses are excluded whenever any routable address exists.
    """
    ifs = rec.get("interfaces") or {}
    if not ifs:
        return []
    default_if = rec.get("default_interface")
    off_site = rec.get("on_site") is False
    routable = [(k, str(v)) for k, v in ifs.items() if v and not _is_link_local(str(v))]
    pool = routable if routable else [(k, str(v)) for k, v in ifs.items() if v]

    def rank(item: Tuple[str, str]) -> Tuple[int, str]:
        iface, ip = item
        is_def = iface == default_if
        is_tun = _is_tunnel(iface)
        is_cg = _is_cgnat(ip)
        if off_site:
            if is_tun and is_def:
                tier = 0
            elif is_tun and not is_cg:
                tier = 1
            elif is_tun:
                tier = 2
            elif is_def:
                tier = 3
            else:
                tier = 4
        else:
            if is_def:
                tier = 0
            elif not is_tun:
                tier = 1
            elif not is_cg:
                tier = 2
            else:
                tier = 3
        return (tier, iface)

    out: List[Tuple[str, str]] = []
    seen_ips = set()
    for iface, ip in sorted(pool, key=rank):
        if ip not in seen_ips:
            seen_ips.add(ip)
            out.append((iface, ip))
    return out


def candidate_addresses(rec: Dict) -> List[str]:
    """Candidate IP addresses ordered best-first (see `candidate_interfaces`)."""
    return [ip for _, ip in candidate_interfaces(rec)]


def best_address(rec: Dict) -> Optional[str]:
    """Highest-priority reachable IPv4 address from a host record."""
    cands = candidate_addresses(rec)
    return cands[0] if cands else None


def load_upstream(key: str, store: str) -> Optional[Dict]:
    """Read `<ref>:lodestar/hosts/<key>.json` from git objects without touching the working tree."""
    rel = "%s/%s.json" % (SUBDIR.replace(os.sep, "/"), key)
    for ref in ("@{upstream}", "FETCH_HEAD"):
        raw = _run(["git", "-C", store, "show", "%s:%s" % (ref, rel)], timeout=10)
        if not raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    return None


def age_s(rec: Dict, now: Optional[float] = None) -> float:
    return (time.time() if now is None else now) - float(rec.get("generated_epoch") or 0)


def is_stale(rec: Dict, now: Optional[float] = None) -> bool:
    return age_s(rec, now) > STALE_S


def read(name: str, store: Optional[str] = None, pull: bool = True,
         now: Optional[float] = None) -> Dict:
    """{key, record|None, age, stale, address, addresses, pulled}; missing record never raises."""
    key = resolve(name)
    if key is None:
        return {"key": None, "record": None, "error": "unknown machine %r" % name}
    try:
        base = store or privatestore.root()
    except Exception as e:
        return {"key": key, "record": None, "error": "no private store: %s" % e}
    rec = load(key, base)
    pulled = False
    if pull and (rec is None or age_s(rec, now) > PULL_AFTER_S):
        pulled = True
        # Fetch read-only and inspect git objects instead of `git pull --rebase --autostash`:
        # autostash mutates a shared working tree and can leave the private store conflicted/wedged.
        _run(["git", "-C", base, "fetch", "--quiet"], timeout=30)
        remote_rec = load_upstream(key, base)
        if remote_rec is not None and (
            rec is None
            or float(remote_rec.get("generated_epoch") or 0) > float(rec.get("generated_epoch") or 0)
        ):
            rec = remote_rec
    if rec is None:
        return {"key": key, "record": None, "pulled": pulled,
                "error": "no record for %s yet (its sweep has not run the writer)" % key}
    cands = candidate_addresses(rec)
    return {"key": key, "record": rec, "pulled": pulled, "age": age_s(rec, now),
            "stale": is_stale(rec, now), "address": cands[0] if cands else None,
            "addresses": cands}
