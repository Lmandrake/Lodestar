---
name: tickets
description: File, list, move, link and close TICKETS, Lodestar's ticket system for EVERY tracked project (one markdown file per ticket in the project's own git home). Use whenever anyone says "make a ticket", "file a ticket/bug/issue", "open a ticket in <project>", "track this", "add it to the backlog", "what's planned for <project>", "what tickets are open", "ticket for Lodestar about X", or asks another project for work ("ask Lodestar to build X": a cross-project need). Also when an agent finds a bug with a likely fix, a build/process improvement, an ongoing repair or upgrade, or a dated real-world action (book the flight, repay someone, submit the form) that should be planned rather than remembered. Lodestar DOES have a ticketing system.
---

# Tickets

## Names: PROJECT_VERB_INTENTION_TWIST

- Mint every new ticketᴸ with `--name`, never a number.
- Cite every ticket id, numbered or named, with its plain-language title.
- Never rename a ticket. If its intention was wrong, file a new ticket and link it.
- A ticket name has the form `PROJECT_VERB_INTENTION_TWIST`: 4-9 words, at most 64 characters, only `A-Z 0-9 _`.
- **PROJECT** is the project's registry `Id` or `Name`, one that `ticket namecheck --slots` lists. For a ticket that belongs to no project, mint an obvious throwaway slot on the spot, `PROJNOW` or `PROJTEMP`, and reuse the same one for the same topic.
- **VERB** is **free-form**.
- **INTENTION** is what the ticket set out to do when filed.
- **TWIST** is a true, specific, kind aside as of filing (`THIRD_TIME_LUCKY`, `STILL_RED`). It is not a guess, it needs no knowledge of this conversation, and it never mocks a person.
- Besides the name, give the ticket a title that says what done looks like.
- Run `ticket namecheck NAME` to see how a name parses. It refuses bad names.
- The ticket tool works from any directory.

## File one (one line)

- File a ticket with `python3 ~/dev/Lodestar/bin/ticket.py new`; in an interactive zsh, `ticket ...` is the same command. Example: `python3 ~/dev/Lodestar/bin/ticket.py new --project lodestar --type build --name LODESTAR_BUILD_MODEL_DISPATCH_CHEAPEST_FIRST "Intelligent model dispatch"`. The command claims the name, writes `tickets/<NAME>.md`, commits that one file and pushes.
- Give `--type` one of these: `build` (make the project or its process better), `bug` (with `--likely-fix`), `repair` (ongoing repair or upgrade), `action` (a dated real-world action; give `--due` or `--act-by`), `note` (a needed action with no date).
- Give `--project` the registry Name, its Id or the code (`LODE`).
- Other options are `--body TEXT` (or `--body -` for stdin), `--owner`, `--effort 30m`, `--next` and `--link commit:<sha>` (also `pr:`, `handoff:<path>` and `ob:<id>`). Add `--source agent` when an agent, not the user, decided to file it.
- Pass a body that holds backticks by `--body -` from a heredoc or a file, never inside double quotes.
- A bug, build or repair ticket for code or data work carries its acceptance test in the body, watched failing on the base. If it has no such test, write `Acceptance test: none, <reason>`.
- When the command returns, print its one-line answer to the user.
- After filing a long body, `grep` the stored `tickets/<NAME>.md` for the phrases the body should hold.

## Another project's work: a need

- To give another project work, file a need: `python3 ~/dev/Lodestar/bin/ticket.py need --from <this-project> --to <target-project> --name NAME "Title"`, for example `python3 ~/dev/Lodestar/bin/ticket.py need --from opencodecli --to lodestar --name LODESTAR_BUILD_MODEL_DISPATCH_CHEAPEST_FIRST "Intelligent model dispatch"`. The need lands in the target project's inbox as `proposed`.
- An agent working in the target project lists what waits with `ticket inbox --project <target-project>`. It accepts a need with `move ID open` or declines it with `drop ID`.

## Work them

- `ticket list --project P [--mine] [--type bug] [--status blocked] [--closed]`, `ticket list --all`
- `ticket show ID`, `ticket search WORDS`, `ticket inbox [--project P]`, `ticket ready [--project P | --all]`
- `ticket move ID active|blocked|open`, `ticket edit ID --due D --next --note "..."`
- `ticket close ID [--said "the user's words" | --evidence commit:<sha>]`, `ticket close ID ... --release`, `ticket drop ID [--said "..."]`
- `ticket link ID --blocked-by ID2 | --blocks ID2 | --relates ID2 | --ref commit:<sha>`, `ticket link ID --unblock ID2`
- `ticket link ID --blocked-on "<condition>" | "until <ISO date>" | owner/repo#N [--host <private host>] | <issue URL>`
- `ticket link ID --met "<condition>" [--said "the user's words" | --evidence TEXT]`
- `ticket check [--project P]`, `ticket homes`
- `ticket face` shows the Companion TICKETS row.

## Dependencies

- `link --blocked-by` (or `--blocks`) writes both sides and moves an open or active dependent to `blocked`, unless the blocker is already done.
- `link` refuses a link that would close a wait cycle, across projects too, and prints the chain.
- Only ticket ids join the cycle check and the `blocks` back-link.
- `--blocked-on "a rainy day"` sets a free-text condition in the same `blocked_by` field. The condition never resolves by itself. `ticket ready` lists it under "waiting on a condition" with its age. `link ID --met "a rainy day" --said "..."` (or `--evidence`) ends it and logs who said so.
- `--blocked-on "until <ISO date>"` (or a bare ISO date) clears when the date passes, and `ready` reports it cleared.
- `--blocked-on owner/repo#N --host <private host>` (or the issue URL; github.com and the private host only) clears when `gh` says the issue is closed. When `gh` is unreachable or offline, the blocker reads "unknown", never "done".
- Write a condition with no commas inside it.
- In a github.com session, private-host refs print as "private-host issue #N" and condition text is withheld.
- `ticket ready` lists status `open` tickets whose blockers are all done. It then prints one line per `blocked` ticket whose blockers are all done ("unblocked by X, move it open?") and one line per live ticket with a dropped blocker ("blocker dropped, confirm").
- `close` and `drop` name each live dependent as one of three cases: every blocker done (move it open), still waiting, or blocker dropped (confirm). They change no status unless `close --release` is given, and `close --release` opens only the all-done ones.
- **A dropped blocker never releases a dependent.** The user answers with `link ID --unblock X` (keep the work) or `drop ID` (it no longer makes sense).
- To move a ticket out of `blocked` by hand, use `move ID open`, which warns when a blocker is not done. The log line records the blockers' states.
- Run `ticket check` to find `blocked` tickets with no `blocked_by`, `blocked_by` ids that resolve nowhere, stale blocks (every blocker done) and dropped blockers awaiting confirmation.

## Rules

- **Mail-born obligations are not tickets**: they stay in the Reckoning (`reckon.py`). A ticket may cite one with `--link ob:<id>`, never copy it.
- **Private text never lands on github.com.** A private-host project (the private store and any repo pushing only to the private host) keeps its tickets in its repo. Private work on a github.com repo keeps them in the private-store overlay. A github.com tool repo refuses work markers and takes `--private` to file that one ticket in its overlay.
- In a github.com session, `list`/`show` of a private-host project print ids and dates only; do not work around that.
- **Closing takes an optional reason**: the user's words (`--said`) or evidence (`--evidence commit:<sha>`), recorded when given; none is required.
- **An undeclared project is refused by name**: to declare it, add a row with a unique code to `~/dev/Lodestar/sync/ticket-homes.md`.
- **Commits carry the id and verb only** (`ticket: LODE-12 close`), never the title.
