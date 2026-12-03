"""The GUI-free scheduled calendar route: when to collect, and what a run reported.

**Why this module exists.** Calendar sensing had two legs and neither was scheduled, which is
why it "worked by hand and never on a timer" (2026-11-06):

1. **Collect** — Graph into `~/dev/Mail/cal--*.md`, by `bin/calendar_dump.py`. Mail's own
   equivalent leg has been scheduled since the sweep learned to run `bin/mail_reconcile.py`
   (`sync.mail_reconcile_step`); calendar had no scheduled caller anywhere, and the mail
   census cannot stand in for one — `mailreconcile.disk_names_by_day` skips `cal` files by
   name, so it is mail-only by construction.
2. **Capture** — those files into `airlock/captures/<date>/calendar--*.md`, by
   `maildump.try_calendar_capture`. Its only caller is `bin/sense.py`, and the LaunchAgents
   that ran `sense.py` were deleted on 2026-11-06 (they drove Claude Desktop's UI, which
   foregrounded the app and took the owner's screen). So the capture writer — which
   foregrounds nothing and was always the good half — lost its trigger along with the GUI
   half it sat in front of.

🔴 **Both legs, in that order, or the gate fails forever.** `airlock.source_freshness`
measures `captured - source_as_of`, where `source_as_of` is the newest mtime among the
`cal--*.md` files a capture actually read, against a 24 h threshold for calendar. Scheduling
only leg 2 would write a fresh `captured` every tick over a frozen `source_as_of` and report
STALE SOURCE for ever — verbatim the incident `SOURCE_STALE_AFTER` was built to catch ("five
days of `status: sensed` calendar captures, gate PASSED every one, built from the same Sep-3
files"). A route that collects and then captures in the same pass keeps the lag at seconds.

**Nothing here foregrounds an application, and nothing here needs a new LaunchAgent.** The
route rides `bin/sync.py`'s existing hourly sweep (`com.lodestar.sync`), the same job that
already carries the mail census on the same machine under the same interpreter. Registering
a new launchd job on this host is the owner's call, not an agent's (endpoint security has
quarantined a freshly registered job before), and the Bearing cycle was
the other candidate but ticks every 600 s — a 561-event Graph pull at that cadence is waste,
and its `_default_calendar_items` feeds routing and project notes, a different product from
an airlock capture.

**Pure on purpose.** No network, no filesystem, no clock of its own: every decision here is a
function of values the caller passes in, so the due gate and the window arithmetic are
checkable without a mailbox. `bin/sync.py` holds the subprocess call and the report file.
"""

import os
import re
from typing import List, NamedTuple, Optional

def calendar_machine() -> str:
    """One machine collects: the `calendar` service in `machines.md`.

    The mail archive syncs between machines, so two of them pulling the same window would race
    the same files and each would prune what the other just wrote. Kept on the same machine as
    the `mailrepair` and `bearing` services for the same reason they are together: an always-on
    host (no battery, no lid) is the right place for an unattended sweep, and splitting the
    collectors would give the archive two writers with no lock between them.

    This was a pinned machine-key literal until 2026-11-17 (ticket
    `LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`). Imported lazily so this module
    stays pure: a caller that passes `here` explicitly reaches no registry at all.
    """
    from . import deployment
    return deployment.service_machine("calendar")


def collects_here(here: Optional[str] = None) -> bool:
    """Whether THIS machine is the calendar collector. False when nobody claims the duty (a
    deployment may collect no calendar); raises when two machines do, since both would race."""
    from . import deployment
    return deployment.claims_service("calendar", here)

#: How far ahead a routine collection looks. `calendar_dump.py`'s own default, restated here
#: because the sweep must not inherit a default that changes under it: Lodestar proposes
#: travel and prep off accepted invitations and recomputes due dates from an event's real
#: start, so the horizon is a decision, not a convenience.
DEFAULT_DAYS_AHEAD = 31

#: Re-collect at most this often from the sweep. Chosen against the consumer, not the clock:
#: `airlock.SOURCE_STALE_AFTER["calendar"]` is 24 h, so anything at or above that guarantees
#: the gate reports STALE SOURCE somewhere in every cycle. Six hours leaves margin for a
#: sweep that does not run (a reboot, a `sync.py --pause`) and still never approaches the
#: threshold, while keeping the Graph pull to four windows a day rather than the sweep's
#: hourly tick or Bearing's 600 s one.
MIN_INTERVAL_HOURS = 6

#: Machine-local, beside the mail census's own report (`mailreconcile.REPORT_NAME`). This file
#: IS the interval gate — its mtime is the only record of when the route last ran, so a run
#: must write it whatever the outcome, or a failing route would retry on every sweep.
REPORT_NAME = "calendar-route.json"

#: 🔴 `calendar_dump.py` writes `.status-cal-<start>..<end>` and, until 2026-11-06, wrote it
#: ONLY on UNREACHABLE and nothing anywhere read it — zero readers in `bin/` or `tests/`, and
#: `~/dev/Mail/.gitignore` reserves a THIRD spelling (`.cal-status-*`) that matches no file
#: any code writes. So a failed calendar pull was recorded nowhere a consumer looks, which is
#: the same silent-failure class as the mail sentinel regex that forced every tick onto the
#: GUI path for two months (`maildump._STATUS_DONE`, fixed 2026-11-06 in b72240f8) — only
#: reached by a different route: not a parse that always failed, but a signal nobody parsed.
#: This is the one spelling, and `read_sentinel` below is its first reader.
SENTINEL_PREFIX = ".status-cal-"

_SENTINEL_DONE = re.compile(r"^done\b", re.I)
_SENTINEL_UNREACHABLE = re.compile(r"^unreachable:\s*(.*)$", re.I)

S_DONE = "done"
S_UNREACHABLE = "unreachable"
S_ABSENT = "absent"
S_MALFORMED = "malformed"


def sentinel_name(start: str, end: str) -> str:
    """The run-status filename for the window `start..end`.

    One spelling, used by the writer (`calendar_dump.py`) and the reader (`read_sentinel`)
    alike, so the two can never drift apart the way the three historical spellings did.
    """
    return "%s%s..%s" % (SENTINEL_PREFIX, start, end)


class Sentinel(NamedTuple):
    state: str                  # done | unreachable | absent | malformed
    reason: str
    path: str                   # "" when absent


def read_sentinel(first_line: Optional[str], path: str = "") -> Sentinel:
    """What a collection run said about itself, from its sentinel's first line.

    `None` means the file does not exist — ABSENT, which is **not** a negative finding: it
    means no run has been recorded for that window, never that the window is empty. A file
    that exists but parses as neither shape is MALFORMED rather than absent, because a
    sentinel that exists is evidence a run was attempted and folding that into "no sentinel
    at all" erases the one fact available. The caller is handed the distinction; see
    `maildump.read_sentinel`, which draws the same line for the same reason.

    🔑 **A `done` sentinel is a RUN-STATUS signal, never a census.** It says a run finished,
    not how many events exist — the honest count is always the files actually on disk at the
    moment a capture is built (`maildump.list_calendar_files`). Measured 2026-09-03 on the
    mail side: a sentinel claimed 15 messages while 21 sat on disk minutes later.
    """
    if first_line is None:
        return Sentinel(S_ABSENT, "no sentinel for this window", "")
    text = first_line.strip()
    if _SENTINEL_DONE.match(text):
        return Sentinel(S_DONE, "", path)
    unreachable = _SENTINEL_UNREACHABLE.match(text)
    if unreachable:
        return Sentinel(S_UNREACHABLE, unreachable.group(1) or "unreachable", path)
    return Sentinel(S_MALFORMED,
                    "first line matched neither 'done' nor 'unreachable: <reason>': %r" % text,
                    path)


def is_due(report_mtime: Optional[float], now: float,
           min_interval_hours: float = MIN_INTERVAL_HOURS) -> bool:
    """Has `min_interval_hours` elapsed since the last run wrote its report?

    `None` (no report yet) is always due: a machine that has never collected must collect.
    A report in the future (clock skew, or a file copied in) is treated as recent rather than
    as overdue — erring toward not hammering Graph, because the cost of one skipped cycle is
    bounded by the 24 h staleness threshold while the cost of a hot loop is not.
    """
    if report_mtime is None:
        return True
    return (now - report_mtime) >= (min_interval_hours * 3600.0)


def window_for(today: str, days_ahead: int = DEFAULT_DAYS_AHEAD) -> str:
    """`today..today+days_ahead`, the `START..END` shape `calendar_dump.py --window` takes.

    Forward only. Calendar is a forward-looking window: the risk a stale capture carries is a
    same-day reschedule or a new invite that was missed, which a backward horizon cannot
    address. Past events are already on disk from earlier runs and are not re-pulled.
    """
    import datetime
    start = datetime.date.fromisoformat(today)
    end = start + datetime.timedelta(days=max(0, days_ahead))
    return "%s..%s" % (start.isoformat(), end.isoformat())


def prune_floor(window_start: str, today: str) -> str:
    """The earliest event date a collection run may DELETE: never earlier than `today`.

    🔴 **Pruning is only ever correct for an event that has not happened yet.** A cancelled or
    moved FUTURE meeting left on disk reads as a real one, which is the whole reason
    `calendar_dump.py` prunes at all. A PAST event Graph no longer returns is history, not a
    cancellation — `calendarView` stops returning old occurrences and a mailbox cleanup drops
    them outright — so deleting it destroys the only copy of something that really happened.

    Measured 2026-11-06, by running it rather than reasoning about it: collecting
    `~/dev/Mail/.cal-window`'s standing request for a three-week window (filed weeks earlier for
    a trip that is now in the past) deleted 106 archived event files across
    that window. Restored from git. The old floor was the requested window's own
    start, which is no floor at all for a backward window, and the hazard was latent only
    because nothing ran the collector on a timer — the scheduled route would have re-pruned
    every cycle, and each cycle's deletions would have been committed and pushed by the same
    sweep.

    Lives here, in the pure module, rather than inline in the collector: `calendar_dump.py`
    imports graphaccess and so cannot be unit-tested on a machine without it, and a rule that
    destroyed real data earns a test.
    """
    return max(window_start, today)


def parse_requests(text: str) -> List[str]:
    """The explicit windows `~/dev/Mail/.cal-window` asks for, in order, deduplicated.

    That file is tracked (not gitignored like the run sentinels) because it is shared request
    INTENT, not machine state: the worked case is a trip 57 days out, well beyond any horizon
    sane for a routine run. It names "the lodestar-calendar-dump task" as its only reader —
    a task that no longer exists, leaving the file with zero readers in `bin/`. This is that
    reader.

    Comments (`#`) and blank lines are skipped. A line that is not a well-formed
    `YYYY-MM-DD..YYYY-MM-DD` is skipped rather than guessed at or completed: a half-parsed
    date would silently collect the wrong window, and this file is edited by hand.
    """
    out = []  # type: List[str]
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        start, _, end = line.partition("..")
        if not _is_date(start) or not _is_date(end) or start > end:
            continue
        if line not in out:
            out.append(line)
    return out


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_date(text: str) -> bool:
    if not _DATE.match(text.strip()):
        return False
    import datetime
    try:
        datetime.date.fromisoformat(text.strip())
    except ValueError:
        return False
    return True


def requests_path(mail_dir: str) -> str:
    return os.path.join(mail_dir, ".cal-window")
