# Installing Lodestar as a second person

Lodestar was written for one person on his own Macs, and nearly everything about that is a fact
about the *installation* rather than about the system. This is the sequence for someone else, and
the short version is: **you author four files, and everything else arrives in the clone.**

Owner's rulings, 2026-11-17 (ticket `LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`):

- The install target is a **very similar Mac** — same OS, same mail and Slack servers, different
  accounts. So the delta is **identity and paths, never platform**: the 11 macOS LaunchAgents
  stay the target, and there is no systemd or WSL port to do.
- **Sibling repositories are not an absence problem.** The second person has access to all of
  them, and the install may clone them. So absence is reported by name and fixed, never silently
  degraded into.
- **He gets his own private store and his own mail archive**, standing beside the first person's
  rather than sharing them.
- **The install is a supervised event.** In-situ fixes, pushed back to git afterwards, are an
  accepted outcome rather than a failure. Nothing here has to be perfect on the first run; it has
  to be *legible* when it is wrong.

---

## 0 · STEP ONE IS YOUR PRIVATE STORE — before the installer, not after it

🔴 **Lodestar cannot file anything private until it knows where your private data repo is.** The
prose guard, the Reckoning, beacon evidence and every ticket overlay resolve through
`sync/private-store.json`, so a clone that has not been pointed at a store of your own has those
four subsystems inert. Owner's ask, 2026-11-18 (ticket
`LODESTAR_DEMAND_PRIVATE_STORE_LOUDLY_OFFER_TO_MAKE_IT`): *"make LODESTAR complain loudly if it
doesn't yet know the private data repo and offer to create it patterened on ours (or be pointed to
it)."* So it now complains, in the house yellow beacons use, at every session start and in every
hourly sweep, until this step is done.

**Ask it where it stands first.** The tool is read-only without `--create` or `--point`:

```sh
python3 bin/private_store_check.py
```

🔴 **FOUR ANSWERS, NOT TWO, AND THE EXIT CODE KEEPS THEM APART.** A fresh install whose store is
there and empty is **correct**, and must never read as broken; a clone with no store of its own
must never read as healthy with nothing to do:

| Verdict | Exit | Means |
|---|---|---|
| `NO_CONFIG` | 2 | **could not look** — no config, an unreadable one, or no `host` key. Nothing is known about any store. |
| `NOT_CLONED` | 1 | **a failure, named** — the config names a store this machine does not hold, or holds one that could push off the private host |
| `EMPTY` | 0 | **an empty set, legitimate** — the store is here, safe, and holds no records yet. Exactly a fresh install. Nothing to do. |
| `HEALTHY` | 0 | the store is here and holds records |

### Route (a) — make one, patterned on this repo's shape

```sh
python3 bin/private_store_check.py --create ~/dev/your-private-store
```

That creates **the directory shape and nothing else**: one directory per place Lodestar's own code
writes (`obligations/events`, `bearing/evidence`, `projects/Lodestar/loops`, `lodestar/spend`, …),
each with a `.gitkeep` so git carries the empty shape, plus a README naming what each is for, plus
a config skeleton whose every value is a placeholder. 🔑 **No file from anyone else's store is
copied, ever** — not his data, not his addresses, not his org words. The first person's store also
holds folders that are his own business (research, career, travel, hiring); none of those are
Lodestar's to reproduce, so none of them are in the shape.

Three things stay yours, because none can be guessed safely:

1. `git -C ~/dev/your-private-store init -b main` and commit the shape.
2. Create a **private** repo on the host you want, add it as `origin`, and push.
3. Put that host in the `host` key of `sync/private-store.json`, then re-run the check.

### Route (b) — point it at one you already have

```sh
python3 bin/private_store_check.py --point ~/dev/your-private-store
python3 bin/private_store_check.py --point ~/dev/your-private-store --remote <url>   # clone first
```

This reads the host out of the checkout's **own push URLs**, so being pointed at a store you
already have needs no second answer, and writes `sync/private-store.json` naming where it is.
Every other key stays a placeholder: where your store lives is a fact the tool can read, and whose
addresses, data class and org words belong in your boundary is not.

🔴 **The line is PUBLIC versus PRIVATE, not one host versus another.** A **private** repository is
a legitimate private store on any host, `github.com` included (owner's correction, 2026-11-18, of
an invented rule an agent had written down). What Lodestar enforces is narrower and is about the
checkout, not the brand: **every push URL of your store's checkout must be on the one host named
as `host`**, or every write to it is refused (`bin/lib/reckoning.py`, `private_only`). That
refusal is the boundary working, not a defect.

Once the check says `EMPTY` or `HEALTHY`, go on to §1.

---

## 1 · Clone, then run the preflight

```sh
git clone <this repo> ~/dev/Lodestar
cd ~/dev/Lodestar
python3 bin/install_preflight.py
```

It prints one line per check and never changes anything. Three verdicts, and **the middle one is
the point**:

| Verdict | Means |
|---|---|
| `OK` | in place |
| `MISSING` | absent, install can proceed, **and the line says what is lost** |
| `BLOCKED` | nothing will work until this is fixed; exit code 1 |

The distinction exists because this project's hardest-won rule is that *"reachable and empty"*
and *"could not look"* are different facts. A preflight that called every absence a failure would
teach you to ignore it; one that stayed quiet would let you believe a crippled install is
complete.

🔴 **READ THE FIRST FIVE ROWS AS "A FILE EXISTS", NEVER AS "THIS FILE IS YOURS".** The four
authored files are **tracked files in this repository**, so your clone already contains them —
the first person's copies. `install_preflight.py` checks only that each path is a file, so on a
fresh clone all four report `OK`, and so does everything derived from them. Measured 2026-11-18
on an untouched `git archive HEAD` tree: exit 0, every row `OK`, closing line *"Everything this
deployment names is in place."* Run the same clone under a different person's `HOME` and the
report stays confident and becomes wrong — `owner` names the first person, `machine key` and
`machine role` report **his** machine, and because every registry row's `Path` is written under *his* `~/dev`, those paths
expands under **your** home, so 17 `MISSING` lines invite you to clone his repositories into your
tree. (That `MISSING repo …` reading is also where §3's name-collision trap lives.)

So before trusting any row below the fifth, check the two things the preflight cannot:

```sh
python3 -c "import json;print(json.load(open('sync/deployment.json'))['owner_name'])"   # you?
grep -c "^| *$(hostname | cut -d. -f1 | tr 'A-Z' 'a-z') *|" machines.md                # 1?
```

Your name and a `1` mean step 2 is done. The first person's name, or a `0`, means **you have not
authored anything yet** and every `OK` above is about his deployment. Two rows further down say
so on their own once you start: `machine role` and `agent storage` both go `BLOCKED` as soon as
your machine's key is the one being looked up and `machines.md` has no row for it.

Add `--jobs` to also render all 11 LaunchAgent templates and the systemd unit, and report each.
Measured on a foreign clone, 2026-11-18: all 13 render, each with its byte count.

### Install the pinned interpreter first — it is the one unskippable block

```sh
uv python install 3.13
STORAGE="$(python3 bin/lib/agent_storage.py)" && mkdir -p "$STORAGE/python"
ln -sfn "$(env -u VIRTUAL_ENV uv python find 3.13)" "$STORAGE/python/py"
"$STORAGE/python/py" -V          # must print 3.13.x
```

🔑 **`env -u VIRTUAL_ENV`, and link the MINOR directory.** Run inside an activated venv (this
repo has one), plain `uv python find 3.13` answers with that venv's interpreter instead of uv's —
measured 2026-11-18, it returned `…/Lodestar/.venv/bin/python3`, which would pin every LaunchAgent
to a venv. The right target is uv's `cpython-3.13-<platform>` directory, **not** the
`cpython-3.13.15-…` patch directory beside it: the minor path survives a patch upgrade, so the
installed plists stay valid.

**Not optional, and not last.** `bin/install_sync_agent.sh` resolves `interpreter('pinned')` at
its *first* line and exits 2 if nothing is executable there, before machine identity, before the
plist render, before the test gate — so without this, nothing in §4 runs at all. It is the
`BLOCKED interpreter pinned` row of the preflight, and on a fresh Mac it is the only row that
survives doing everything else right. Policy 1 of
`design/specs/PYTHON_INTERPRETER_POLICY.md`: one pinned interpreter per machine at one stable
absolute path, a symlink into uv's `cpython-3.13-<platform>` minor directory, **never Homebrew**
(brew floats majors and moves Cellar paths, so the plists would break on an upgrade you did not
make).

---

## 2 · The four files you author

Nothing else in the repository needs editing. If this number ever grows, the suite says so:
`tests/test_second_identity.py::test_he_authors_exactly_four_files`.

### `machines.md` — your machine's row

One row per machine, keyed on `waypoint machine` (else the lowercased hostname). **A machine with
no row fails loudly by design** — a guessed role would corrupt the sync soft-lock and mislabel
history. Columns are documented in the file itself; the two that matter most here:

- **`Storage`** — the agent-storage root (`~/ClaudeWork` on the first person's Macs). Never
  inside `~/dev`, which holds managed git projects only. A blank cell makes
  `bin/lib/agent_storage.py` fail by name; there is no fallback.
- **`Services`** — the **singleton duties** this machine runs: `bearing`, `outbox`, `calendar`,
  `mailrepair`. 🔴 **Exactly one machine may claim each**, and the code refuses on zero *and* on
  two — those are the two failures the duty exists to prevent: a due row that never fires, and the
  same reply sent twice. **With one laptop, write all four in one cell.**

  These were four machine keys pinned in code until 2026-11-17. The handover still travels by
  **git, not ssh**: once an edit is pushed, the losing machine stands itself down at its next pull
  while the winner cannot act until the same line reaches it, so the flip is never "both armed".

### `sync/deployment.json` — who you are and where your things live

🔴 **There is NO `dev_root`, and writing one makes the config REFUSE to load** (owner's ruling,
2026-11-18: *"I would actually like to totally retire it... Make it entirely flexible for path,
period."*). A project is tracked **wherever it lives**: each registry row's `Path` column is an
ordinary absolute path, and Lodestar derives the directories it scans from those rows. So your
projects need not sit under one parent, and nothing asks you to name one. `dev_root` is refused
as an unknown key rather than ignored — an ignored key is exactly the trap this retirement
removed. `checkout_root` stays, and is only for third-party clones you do not own.

Read by `bin/lib/deployment.py`. Copy this repo's copy as a shape and replace every value:
display name, the `checkout` root (third-party clones only — there is no `dev` root, see below),
logs and apps directories, named interpreters,
sibling-repo roots, your M365 tenant and client ids, your GitHub identity, your Slack team and
your own Slack user id.

🔴 **No value here has a fallback, and that is deliberate.** `bin/lib/boundary.py` can safely
default to "no host is private", because that fails *closed* — a store write refuses and nothing
leaks. Nothing here has a safe direction: a guessed home path installs a job into the wrong
account, a guessed client id authenticates nobody, a guessed singleton machine fires a reply
twice. So a missing file, a missing key and an empty value all refuse by name, and an **unknown
key is refused rather than ignored** — a typo in a config nothing validates is a value silently
taking its default for ever.

Two notes on specific keys:

- **`sibling_repos` is keyed by ROLE, not by repo name** (`knowledge_graph`, `filing`, `mail`),
  because a repo's name is the first person's choice. Your knowledge graph is not called
  "Dialexis". The key says what Lodestar needs it *for*; the value is wherever you keep it. Drop
  an entry entirely for something you do not want.
- **`github.noreply` must carry the numeric user id** (the form is `<id>+<handle>@users.noreply.github.com`;
  find your id at https://api.github.com/users/<handle>). The same address WITHOUT the numeric
  id prefix belongs to a *different person*. `tests/test_deployment_config.py`
  asserts the shape.

### `sync/private-store.json` — your own boundary

**Done in §0, which is why §0 is first.** `bin/private_store_check.py --create` or `--point` wrote
this file; what follows is what the remaining keys mean when you fill them in.

Read by `bin/lib/boundary.py`: which git host counts as private, where your private checkout
lives, the data-class and ref tags its records carry, your own addresses, your public commit
address. **With no file at all, every value takes a documented default under which no host is
private, so every private-store write fails closed and the guards still run** — a fresh public
clone is safe, just unable to file anything private. 🔑 **Safe is not the same as working**, which
is the trap §0 closes: that same default also made a store-less install silent, so a person could
install everything and never learn that four subsystems had nowhere to write.

### Git identity — not one of the four files

Lodestar's `github` block in `deployment.json` is narrower than it looks: it holds only the
identity Lodestar itself uses when it pushes the board or files an issue on your public host
(`handle`, `noreply`, `board_repo`, `ssh_template`). It carries nothing for a private host (an
employer's internal git server, say), and that is deliberate, not a gap — which address your own `git commit`
carries on which host is a property of your machine's `~/.gitconfig`, not of this repo's config.
Lodestar never reads it to operate: `bin/project_drift.py`'s `identity` check reports a mismatch
as drift, one line in a report, never a block on anything.

The per-host split is Machinist's job, not Lodestar's:
`~/dev/Machinist/tools/install-git-identity.sh` gives your public-host commits one address and
your private-host commits another, keyed on the **remote URL**, never the checkout directory — a
repo cloned to a different path on a different machine still gets the right address. Run it once
per machine you commit from. Because a wrong `includeIf` pattern looks exactly like success (it
silently falls back to whatever identity was already in place), verify per host rather than
trusting the script's own say-so:

```sh
git -C <repo-on-your-public-host>  var GIT_AUTHOR_IDENT
git -C <repo-on-your-private-host> var GIT_AUTHOR_IDENT
```

Each should print the address you expect for that host. Ruling 6 means your private host may not
exist yet (your private store and mail repo arrive in parallel, later) — until it does, only the
public-host identity matters.

**The policy, and the check for it.** A commit's address keys on where it is going, never on the
checkout's directory: a private repo on the public host carries your public address, a repo on
the private host your work address, and a PUBLIC repo only the numeric noreply
(`<id>+<handle>@users.noreply.github.com`, set repo-local; the bare `<handle>@users.noreply...`
belongs to whoever owns that login). A private source checkout that `bin/publish.py` exports to a
public mirror keeps the public address, because the exporter writes the release commits with the
noreply itself. `bin/identity_check.py` (read-only) reads every checkout's `git var
GIT_AUTHOR_IDENT` against the registry row's declared home, flags an `origin` that disagrees with
that row (REMOTE MISMATCH: includeIf then picks the wrong host's address), and judges each PUBLIC
repo by what the public remote actually holds, not by a local history whose fetch URL may be
stale. It keeps OK, WRONG, REMOTE MISMATCH, COULD NOT LOOK and NO REPOS apart (exit 0, 1, 2, 4, 3).
It never rewrites history: an address already in public history is the owner's decision.

### `sync/registry.md` — which repositories participate

One row per repo, with `Send` and `Receive` switches. **Participation is opt-in, never opt-out.**
A sweep with no participating rows exits 1 and says so.

---

## 3 · Clone the sibling repos the preflight named

```sh
python3 bin/clone_siblings.py            # DRY RUN: names what it would clone, changes nothing
python3 bin/clone_siblings.py --apply    # actually clone the missing ones
```

Ruling 5 is that you have access to all of these and cloning them during the install is fine, so
this is the step that acts on the `MISSING repo …` lines the preflight printed. **The preflight
itself never clones** — it is read-only, and one that silently fetched eight repositories would
be performing the install rather than describing it. This tool is the other half, run by someone
who has read that report.

The default is a dry run: it prints one line per configured sibling and changes nothing at all.
Cloning takes `--apply`, and each repo is **named as it is cloned**. A repo that is already there
is reported and skipped — never re-fetched, never merged into.

Five states, and the exit code tells them apart, because *"could not look"*, *"failed"*, *"zero"*
and *"empty set"* are four different answers here:

| State | Means |
|---|---|
| `PRESENT` | already on disk; skipped |
| `WOULD CLONE` | missing, URL resolves, and this is a dry run |
| `CLONED` | arrived just now |
| `FAILED` | git refused, and the cause is named beside the repo (exit 3) |
| `UNRESOLVABLE` | no URL could be worked out, so none was guessed (exit 4) |

It prints its own `VERDICT:` line whatever happens, and **"nothing to do, all eight were already
present" is a different sentence from "cloned eight"** — so a caller that lost the exit status can
still read the truth out of the log.

The URL comes from `sync/remotes.md`, which is each repo's real `origin` as the sweep recorded it,
and only falls back to `github.ssh_template` and `github.handle` from your `sync/deployment.json`
for a repo no machine has recorded yet. That order matters: three of the first person's siblings
live on a private git host, which no `github.com` pattern produces.

🔴 **READ EVERY URL IN THE DRY RUN BEFORE YOU PASS `--apply`, BECAUSE `remotes.md` IS KEYED ON THE
BARE REPO NAME.** `sync/remotes.md` ships in your clone holding the **first person's** origins, and
the lookup is the last element of your configured path with no owner or host in the key. So a
sibling you happen to name the same as his resolves to **his** repository, not yours, and the
fallback to your own `ssh_template` never runs. Measured 2026-11-18: a config naming
`~/dev/Machinist` and `~/dev/Dialexis` — ordinary names for a macOS-recipes repo and a knowledge
graph — produced `WOULD CLONE … Lmandrake/Machinist.git` and `WOULD CLONE …
Lmandrake/Dialexis-dev.git` into the second person's own tree, with `0 unresolvable` and no
warning. A URL carrying a handle that is not yours is the signal; the role name beside it is not.
Either rename that entry's path, or clone it yourself and re-run so it reports `PRESENT`. Tracked
on `LODESTAR_SMOOTH_INSTALL_FOR_THIRD_PERSON_LEARNED_ON_SECOND`.

---

## 3b · Your own `claude/` material, before anything renders CLAUDE.md

Three things in the clone are the first person's agent configuration, and §4's installer renders
two of them into your `~/.claude` **unconditionally**, at its fourth step:

- **`claude/global/machines/<your key>.md`** — required. `bin/install_sync_agent.sh` refuses
  without it: *"claudeconf refuses to render without it, because the Desktop section claims this
  box has no battery and no lid — wrong on a laptop."* Start from
  `claude/global/machines/_TEMPLATE-laptop.md`.
- **`claude/global/`'s shared `NN-*.md` fragments and `claude/skills.md`** — reseed from your own
  setup with `claudeconf.py skills --import --force` plus per-section fragments. On the second
  person's install the re-render then matched his hand-written `CLAUDE.md` 6/6 sections, which is
  why this is the documented route rather than editing the rendered file.
- **`~/.claude` itself** must exist if you have never run Claude Code on this Mac:
  `mkdir -p ~/.claude`. (`claudeconf render` creates it as of 2026-11-18; older clones end the
  install in a `FileNotFoundError` traceback here.)

🔴 **Do this before §4, not after.** Measured 2026-11-18 on a fresh HOME: with the machine section
in place but the fragments un-reseeded, `install_sync_agent.sh` wrote 40,330 bytes and 35 sections
of the **first person's** operating rules to `<your home>/.claude/CLAUDE.md` — including a
`# Machine` section asserting the box has no battery and no lid, and sections about his mail, his
Slack and his work host. The installer's backup branch does not fire, correctly: it backs up only an
*unmanaged* existing file, and a fresh Mac has none, so there is nothing to restore from.

Also author your machine's row before you reach the installer. §2 says to write it by hand;
`bin/laptop_bootstrap.py` does it for you and reports back through the repo, and it is what the
installer's refusal tells you to run.

---

## 4 · Install the jobs

```sh
bin/install_sync_agent.sh        # the hourly sweep; the one to do first
bin/install_bearing_agent.sh     # refuses unless this machine claims the `bearing` duty
bin/install_companion_agents.sh
bin/install_hostrecd.sh
bin/install_triage_instructions.sh
bin/install_sidepulse_{sparkle,clarity,resources}.sh
```

🔴 **Every committed job under `sync/` is a TEMPLATE, not a plist.** They carry `@TOKEN@`
placeholders — `@HOME@ @USER@ @PY@ @GRAPH_PY@ @LODESTAR@ @STATE@ @LOGS@ @APPS@` — rendered
for whatever machine is installing by `bin/lib/jobtemplate.py`. **Install through
`bin/render_job.sh <label>`; never `cp` a template into `~/Library/LaunchAgents`.** You can see
exactly what a token resolves to here:

```sh
python3 bin/lib/jobtemplate.py --tokens
python3 bin/lib/jobtemplate.py com.lodestar.sync     # print the render, install nothing
```

Two properties worth knowing, because each was a real failure:

- **An undefined token raises; it is never substituted empty.** A plist whose program is
  `<string></string>` loads, does nothing, and **launchd reports it as installed** — the worst
  outcome available, since every instrument then says the job is fine.
- **The render is parsed under `plistlib` (expat) before it is written.** `plutil -lint` is
  necessary and *not* sufficient: it accepts a bare `--` inside an XML comment that expat
  rejects, which is how four installed jobs broke `bin/check.py` on 2026-11-10 — a plist defect
  presenting as a broken health checker.

This replaces what every installer used to do, which was compare `$HOME` to a hard-coded path and
refuse. `bin/install_sync_agent.sh` said so outright: *"HOME is %s but the plist hardcodes
/Users/someone-else. Edit sync/<label>.plist before continuing."* That refusal was honest, and it was
the specification for this.

**An operational item is not done when it is committed; it closes when it is running.** Each
installer verifies its own job and refuses to print success otherwise. Then:

```sh
python3 bin/bootcheck.py      # is every job this role expects actually loaded
python3 bin/check.py          # fleet health
```

🔑 **`bootcheck.py` has no job expectations for your role until someone writes them.** `EXPECTED`
(in `bin/bootcheck.py`) lists labels for `desktop` and `laptop` only, so any other role gets
`n/a — no expectation list for role '<yours>'` and the run says nothing about launchd, which the
summary states outright. Add your role there once your jobs are installed; until you do, read a
clean `bootcheck` as *not measured*, not as *every job is loaded*.

### Two things your first sweep will report, which are not faults on your machine

- **~41 of the first person's approved lifecycle plans travel in your clone.** `sync/plans.md` and
  `sync/approvals.md` are tracked, and an approval travelling in git is the design. They are
  classified `foreign` by `plans.authoring_deployment` and neither executed nor counted, so you
  will not see them in the sweep report at all. `python3 bin/lifecycle.py status` shows the full
  `authored by:` picture on demand. **Do not "fix" a registry id to make one of them apply** — one
  of them rewrote the second person's `origin` to the first person's repository on 2026-11-17,
  which is why the scoping gate exists.
- **`mail-reconcile` reports `no graphaccess venv at …` on every sweep if you have no M365.**
  That is `FLAGGED`, the sweep's own "needs you", and it is wrong: a deployment with no mail is a
  legitimate deployment, not a fault. Until the per-deployment `services` list is built, either
  leave the `graphaccess` entry out of `sibling_repos` and expect the flag, or do not claim the
  `mailrepair` duty in your `machines.md` row. Item 8 of
  `LODESTAR_SMOOTH_INSTALL_FOR_THIRD_PERSON_LEARNED_ON_SECOND`.

---

## 5 · Try it as somebody else first, without touching anything real

```sh
python3 bin/demo_fleet.py --second-identity
```

This builds a sandbox for an invented second person — his own name, home, machine key,
interpreters, accounts, board repo and private store, with every sibling repo absent — and runs
**real commands** in it: `ticket.py list`, `ticket.py new`, `sync.py --dry-run`,
`lib/deployment.py`, a LaunchAgent render, and the preflight. It ends `USABLE` or `NOT usable`
with a report. HOME, the board root, the state dir, the agent-storage root and both config files
are redirected inside a temp directory: nothing touches a real `~/.claude`, `~/dev`, remote or
account.

🔴 **The assertion in there that no other guard can make** is that *nothing resolved to the host
deployment*. A surviving fallback is invisible to a literal scan and to a config check, and shows
up only as a job quietly pointed at somebody else's home directory. The exercise checks every
answer against the live home and fails on any that sits under it.

`tests/test_second_identity.py` runs the same exercise in the suite, and keeps the proof that the
verdict rejects a broken install: each of its dimensions was inverted in turn — a leaked host
path, the wrong owner name, a duty on the wrong machine, an unnamed absent repo, the host's
private boundary, a failing command, a job rendered under the host home, a blocked preflight, and
a preflight that reported no absences — and the verdict refused every one.

---

## 6 · What this does not do yet

Honest gaps, as of 2026-11-17, all tracked on
`LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`:

- **Nothing clones a sibling repo for a machine the sweep cannot reach.** `bin/clone_siblings.py`
  (§3) now closes the main gap — it clones every missing sibling to its configured root, naming
  each one — but it can only use a URL that is recorded in `sync/remotes.md` or derivable from
  your `github.ssh_template`. A repo that is neither is reported `UNRESOLVABLE` **by name** and
  left alone, because a guessed URL clones somebody else's repository or fails on every retry for
  ever. Those are yours to clone by hand, and the verdict line says which.
- **`docs/` still speaks as though there is one user**, and deliberately so: ruling 7 is that no
  privacy scrub is owed, and `docs/` *records* this deployment. What must not name one person is
  anything that **runs** — guarded by `tests/test_deployment_literals.py`.
- **About ten deployment literals remain on the executable surface**, plus roughly 200 inside
  comments and docstrings, which the ratchet currently counts together. Splitting those is
  `LODESTAR_SPLIT_LITERAL_DEBT_CODE_FROM_COMMENT_MOSTLY_PROSE`.
- **`airlock/` still holds retired data**, and some subsystems are deliberately unfinished rather
  than absent — each with an honest row in `sync/unfinished.md` stating the condition that ends
  it. Ruling 3: unfinished-but-deliberate work is ported with a note, not deleted.
