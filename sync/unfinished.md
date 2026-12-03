# Ships unfinished, or by hand — the honest-note table

Owner's ruling 3, 2026-11-17 (ticket `LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`,
on porting Lodestar to a second person's own install): *"We can port Tender in its current state
with a note that it's not yet finished. He will occasionally be pulling from this repo to update
his install as we grow Lodestar. Tender will come along once it's proven."*

So a module nothing imports, nothing schedules and no prose prescribes is **not automatically
dead**. It is dead only if it is also absent from this table. A row here is the honest note that
travels with the code: what it is, why nothing calls it, and what would make it live (or retire
it for good).

`bin/lib/deployscan.py` reads this table; `tests/test_dead_modules.py` fails on any module with
neither evidence of use nor a row here. **A row is not a parking space.** Each one states a
condition, so a reader a year from now can tell whether it has been met.

Columns:
- **module** — repo-relative path, exactly as `deployscan.modules()` reports it.
- **kind** — `unfinished` (built, not yet proven, meant to go live), `evidence` (a measurement
  or replay harness, run by hand when its question is asked, keeping the method reproducible),
  `compat` (a shim kept so persisted names or ids stay valid).
- **note** — why nothing calls it, and the condition that ends the row.

| module | kind | note |
|--------|------|------|
| bin/burning_replay.py | evidence | Replays Burning v1 against v2 over a cached Orders view, counts only, zero model calls. The instrument that proved the v2 invariant (one number across Orders, lamps, strip and Bearing). Keep while v1 numbers still appear anywhere; delete once nothing can produce a v1 figure. |
| bin/chore_replay.py | evidence | Replays the chore templates over the `~/dev/Mail` dump to measure detection, dedup and closure in memory, writing nothing to the Reckoning (design 2026-10-20 §C). Keep while chore rules are still being tuned. |
| bin/invites_replay.py | evidence | Replays the invite rule over the calendar dump at 09:00 on each of the last 20 working days present. Its own docstring states the caveat that limits it (a dump records the response at dump time, not at the replayed hour). Keep while invite handling is tuned; retire with that caveat fixed or the rule frozen. |
| bin/outlook_direct_probe.py | evidence | Proves Graph is reachable from a process holding **no** connector, no accessibility grant and no Claude Desktop — the capability `bin/maildump_direct.py` exists because of. Run when the mail route is doubted. Its M365 tenant and client ids moved to `sync/deployment.json` on 2026-11-17, so it names no deployment identity. |
| bin/git_scan.py | unfinished | Scans the owner's own `~/dev` repos for commits asking him for a decision and proposes one bundled Reckoning item per repo. Its library half (`bin/lib/gitscan.py`) IS live — `design/plans/2026-11-10-retire-loops.md` names it as the measured replacement for `last_touch` — but this entry point has no scheduled caller, so the proposals it would file are never filed. Ends when it is either scheduled or folded into the Bearing cycle. |
| bin/page.py | unfinished | Pages the owner's iPhone through Pushover Critical Alerts (owner, 2026-11-19). Built and hand-tested, but nothing calls it until his phone registers; ticket `LODESTAR_WIRE_PAGER_INTO_BEARING_ONCE_PHONE_REGISTERS` wires it into Bearing and RimMandrake. The row ends when that ticket closes with a caller, or the pager is dropped. |
| bin/rules_coverage.py | evidence | Proves a restructure of the global CLAUDE.md lost no rule text (renders plus `claude/rules/`); the instrument behind the global-claudemd 0.2.0 bar in `design/specs/2026-11-27-global-claudemd-restructure.md`. Run by hand at each restructure. Retire it if the global file stops being restructured or a test takes over that bar. |
| bin/acceptance_bearing_cycle_pacific.py | evidence | The acceptance test of open ticket `LODESTAR_PRINT_BEARING_TIMES_PACIFIC_RECORDS_STAY_UTC` (Bearing's cycle record stamps `at` in Pacific), run by hand against that ticket. The row ends when the ticket closes and the check moves into `tests/`, or the ticket is dropped. |
