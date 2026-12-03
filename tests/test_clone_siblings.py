"""`bin/clone_siblings.py` closes ruling 5 of 2026-11-17, and says FIVE different things.

Ticket `LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`, owner's ruling 5: *"[The second person] has
access to all my ~/dev repo's and installing/pulling them during the install will be completely
acceptable behavior."* `bin/install_preflight.py` names each missing sibling and changes nothing;
this is the step that acts on that report.

🔴 **WHAT IS ACTUALLY UNDER TEST IS THE DISTINCTION BETWEEN FOUR ANSWERS**, which is this
estate's most expensive bug class: "could not look", "failed", "zero" and "empty set". A tool that
exits 0 having cloned nothing because it could not resolve a single URL reads exactly like a tool
that exits 0 because every repo was already there. So every case below asserts the VERDICT LINE
and the EXIT CODE separately, because a caller that loses the status (`cmd > log 2>&1; echo $?`
captures the wrong command's) must still be able to read the truth out of the log.

Each test writes its own fixture `deployment.json` in a temp directory, pointed at by
`LODESTAR_DEPLOYMENT_CONFIG` -- the same override `tests/test_deployment_config.py` uses to run
the loader as a second person without a second computer. `LODESTAR_ROOT` is redirected too, so
`sync/remotes.md` under test is the fixture's and never this deployment's recorded remotes.

**The apply path is exercised against a real `git clone`**, from a bare repository created in the
same temp directory. No network, ~1 s, and it proves the thing a mocked clone cannot: that a repo
really arrives at its CONFIGURED root and that the verdict then says `CLONED`, not `NOTHING TO
DO`. The failure cases use an unreachable local URL, so git's own refusal is the cause reported.

Watched to fail, 2026-11-17, before being trusted (fleet rule: a guard is untested until it has
rejected a deliberately broken input). Four deliberate breakages of `clone_siblings.py`, each
caught here:

    verdict() returning one sentence for both "all present" and "cloned some"
        -> test_all_present_is_not_the_same_sentence_as_cloned_some
    exit_code() returning 0 when a clone failed
        -> test_a_failed_clone_exits_non_zero_and_names_the_repo
    plan() falling back to a github.com URL when none could be derived
        -> test_an_unresolvable_url_is_named_and_never_guessed
    the dry run cloning anyway
        -> test_a_dry_run_changes_nothing_on_disk
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))

from lib import deployment  # noqa: E402

# This deployment's own config exists, so the entry point's `refuse_without_config()` passes at
# import time; every test below then redirects the env var to its own fixture. The no-config
# refusal is asserted by subprocess in `RefusesWithoutConfig`, which is the only way to observe
# a module-level `SystemExit`.
import clone_siblings  # noqa: E402


def write_config(path, sibling_repos, github=None):
    """A complete config for an invented second person, with the siblings a test wants.

    Nothing here may resolve to a real account or a real repository: the roots are inside the
    test's own temp directory and the identity values are reserved-style.
    """
    doc = {
        "owner_name": "Dana Rivers",
        "checkout_root": os.path.join(os.path.dirname(path), "checkout"),
        "logs_dir": os.path.join(os.path.dirname(path), "logs"),
        "apps_dir": os.path.join(os.path.dirname(path), "apps"),
        "interpreters": {"pinned": os.path.join(os.path.dirname(path), "py")},
        "sibling_repos": sibling_repos,
        "m365": {"client_id": "11111111-2222-3333-4444-555555555555",
                 "tenant_id": "66666666-7777-8888-9999-aaaaaaaaaaaa"},
        "slack": {"team": "TDANA0000", "dm_user": "UDANA0000"},
    }
    if github is not None:
        doc["github"] = github
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(doc, handle)
    return path


class CloneSiblingsCase(unittest.TestCase):
    """A sandbox: fixture config, fixture board root, and a bare repo to clone from."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="clone-siblings-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.board = os.path.join(self.tmp, "board")
        os.makedirs(os.path.join(self.board, "sync"))
        self.config = os.path.join(self.tmp, "deployment.json")

        self.env = {}
        for key, value in ((deployment.CONFIG_ENV, self.config),
                           ("LODESTAR_ROOT", self.board)):
            self.env[key] = os.environ.get(key)
            os.environ[key] = value
        self.addCleanup(self.restore)
        deployment._CACHE.clear()
        self.addCleanup(deployment._CACHE.clear)

    def restore(self):
        for key, value in self.env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # -- fixtures ----------------------------------------------------------------------------

    def bare_repo(self, name):
        """A real git repository with one commit, to clone from. No network involved."""
        work = os.path.join(self.tmp, "origin-work", name)
        os.makedirs(work)
        with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as handle:
            handle.write("# %s\n" % name)
        env = dict(os.environ, GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.invalid")
        for args in (["init", "-q", "-b", "main"], ["add", "README.md"],
                     ["commit", "-q", "-m", "seed"]):
            subprocess.run(["git", "-C", work] + args, check=True, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        bare = os.path.join(self.tmp, "remotes", "%s.git" % name)
        os.makedirs(os.path.dirname(bare), exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--bare", work, bare], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return bare

    def record_remote(self, name, url):
        """Write the fixture's `sync/remotes.md`, which is recorded truth, not a pattern."""
        path = os.path.join(self.board, "sync", "remotes.md")
        rows = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    parts = [p.strip() for p in line.strip().strip("|").split("|")]
                    if len(parts) == 2 and parts[0] not in ("Name", "------"):
                        rows[parts[0]] = parts[1]
        rows[name] = url
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("| Name | Remote |\n|------|--------|\n")
            for key in sorted(rows):
                handle.write("| %s | %s |\n" % (key, rows[key]))

    def present_repo(self, path):
        os.makedirs(os.path.join(path, ".git"))

    # -- running -----------------------------------------------------------------------------

    def run_tool(self, *argv):
        """(exit code, text). The code is captured immediately, never inferred from the text."""
        out = io.StringIO()
        code = clone_siblings.main(list(argv), out=out)
        return code, out.getvalue()

    def tree(self, root):
        """Every path under a root, for a before/after comparison of the filesystem."""
        found = set()
        for base, dirs, files in os.walk(root):
            for name in dirs + files:
                found.add(os.path.join(base, name))
        return found


class DryRunChangesNothing(CloneSiblingsCase):
    """Default is a dry run. 🔴 It must name what it would do and touch nothing."""

    def setUp(self):
        super().setUp()
        self.bare = self.bare_repo("Alpha")
        self.dest = os.path.join(self.tmp, "dev", "Alpha")
        write_config(self.config, {"knowledge_graph": self.dest},
                     github={"handle": "danariv",
                             "noreply": "9999999+danariv@users.noreply.github.com",
                             "board_repo": "danariv/Lodestar",
                             "ssh_template": "git@github.com:danariv/%s.git"})
        self.record_remote("Alpha", self.bare)

    def test_a_dry_run_changes_nothing_on_disk(self):
        before = self.tree(self.tmp)
        code, text = self.run_tool()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.tree(self.tmp), before,
                         "a dry run wrote something; the whole promise of the default is that "
                         "it does not")
        self.assertFalse(os.path.exists(self.dest))

    def test_a_dry_run_names_the_repo_and_says_nothing_was_changed(self):
        _, text = self.run_tool()
        self.assertIn("knowledge_graph", text, "the role must be named")
        self.assertIn("WOULD CLONE", text)
        self.assertIn("DRY RUN", text)
        self.assertIn("NOTHING WAS CHANGED", text)
        self.assertIn("--apply", text, "...and say how to actually do it")

    def test_the_dry_run_verdict_is_not_a_success_claim(self):
        _, text = self.run_tool()
        self.assertNotIn("CLONED 1", text,
                         "a dry run that reads as a completed clone is the worst outcome "
                         "available: every later instrument then believes the repo is there")


class AllPresentIsItsOwnAnswer(CloneSiblingsCase):
    """🔴 "nothing to do, all present" and "cloned them" are different facts about the world."""

    def setUp(self):
        super().setUp()
        self.one = os.path.join(self.tmp, "dev", "Alpha")
        self.two = os.path.join(self.tmp, "dev", "Beta")
        for path in (self.one, self.two):
            self.present_repo(path)
        write_config(self.config, {"knowledge_graph": self.one, "filing": self.two},
                     github={"handle": "danariv",
                             "noreply": "9999999+danariv@users.noreply.github.com",
                             "board_repo": "danariv/Lodestar",
                             "ssh_template": "git@github.com:danariv/%s.git"})

    def test_all_present_exits_zero_and_says_nothing_to_do(self):
        code, text = self.run_tool()
        self.assertEqual(code, 0, text)
        self.assertIn("NOTHING TO DO", text)
        self.assertIn("ALREADY PRESENT", text)
        self.assertIn("all 2", text, "the count is part of the answer")

    def test_apply_with_everything_present_still_clones_nothing(self):
        before = self.tree(self.tmp)
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 0, text)
        self.assertIn("NOTHING TO DO", text)
        self.assertEqual(self.tree(self.tmp), before,
                         "an already-present repo must never be re-fetched or merged into")

    def test_all_present_is_not_the_same_sentence_as_cloned_some(self):
        """The assertion a collapsed verdict would fail: two worlds, two sentences."""
        _, present = self.run_tool()
        rows = [clone_siblings.Row("filing", "Beta", self.two, clone_siblings.CLONED,
                                   "git@example.invalid:x/Beta.git", "recorded", "cloned"),
                clone_siblings.Row("knowledge_graph", "Alpha", self.one,
                                   clone_siblings.PRESENT, "", "", "")]
        cloned = clone_siblings.verdict(rows, applied=True)
        self.assertNotEqual(present.strip().splitlines()[-1], cloned)
        self.assertIn("NOTHING TO DO", present)
        self.assertIn("CLONED 1", cloned)
        self.assertNotIn("NOTHING TO DO", cloned)

    def test_an_empty_set_of_configured_siblings_is_its_own_answer(self):
        """Looked, and there are none -- distinct from "all present" and from a failure."""
        write_config(self.config, {})
        deployment._CACHE.clear()
        code, text = self.run_tool()
        self.assertEqual(code, 0, text)
        self.assertIn("EMPTY SET", text)
        self.assertIn("not a failure", text)


class ApplyReallyClones(CloneSiblingsCase):
    """The apply path, against a real local git repository."""

    def setUp(self):
        super().setUp()
        self.bare = self.bare_repo("Alpha")
        self.dest = os.path.join(self.tmp, "dev", "Alpha")
        self.present = os.path.join(self.tmp, "dev", "Beta")
        self.present_repo(self.present)
        write_config(self.config, {"knowledge_graph": self.dest, "filing": self.present},
                     github={"handle": "danariv",
                             "noreply": "9999999+danariv@users.noreply.github.com",
                             "board_repo": "danariv/Lodestar",
                             "ssh_template": "git@github.com:danariv/%s.git"})
        self.record_remote("Alpha", self.bare)

    def test_apply_clones_to_the_configured_root_and_says_so(self):
        code, text = self.run_tool("--apply")
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "README.md")),
                        "the repo must arrive at its CONFIGURED root, not a derived one:\n%s"
                        % text)
        self.assertIn("CLONED 1 of 2", text)
        self.assertIn("already present", text)

    def test_it_names_each_repo_as_it_clones_it(self):
        """Ruling 5's own wording. Printed before the attempt, so an interrupted run still says
        which repo it was inside."""
        _, text = self.run_tool("--apply")
        self.assertIn("cloning knowledge_graph", text)
        self.assertIn("Alpha", text)

    def test_the_present_repo_is_untouched(self):
        before = self.tree(self.present)
        self.run_tool("--apply")
        self.assertEqual(self.tree(self.present), before)

    def test_json_carries_the_verdict_and_the_exit_code(self):
        code, text = self.run_tool("--apply", "--json")
        doc = json.loads(text)
        self.assertEqual(doc["exit"], code)
        self.assertTrue(doc["applied"])
        self.assertIn("CLONED", doc["verdict"])
        states = dict((r["role"], r["state"]) for r in doc["repos"])
        self.assertEqual(states, {"knowledge_graph": clone_siblings.CLONED,
                                  "filing": clone_siblings.PRESENT})


class FailureIsNotSuccess(CloneSiblingsCase):
    """A clone that git refused. 🔴 Distinct exit code, and the repo is named with its cause."""

    def setUp(self):
        super().setUp()
        self.dest = os.path.join(self.tmp, "dev", "Alpha")
        write_config(self.config, {"knowledge_graph": self.dest},
                     github={"handle": "danariv",
                             "noreply": "9999999+danariv@users.noreply.github.com",
                             "board_repo": "danariv/Lodestar",
                             "ssh_template": "git@github.com:danariv/%s.git"})
        # A local path that is not a repository: git fails fast, offline, with its own message.
        self.record_remote("Alpha", os.path.join(self.tmp, "not-a-repo"))
        os.makedirs(os.path.join(self.tmp, "not-a-repo"))

    def test_a_failed_clone_exits_non_zero_and_names_the_repo(self):
        code, text = self.run_tool("--apply")
        self.assertEqual(code, clone_siblings.EXIT_CLONE_FAILED,
                         "a failed clone must have its OWN exit code, never 0:\n%s" % text)
        self.assertIn("FAILED", text)
        self.assertIn("Alpha", text, "the repo that failed must be named")
        self.assertIn("FAILED", text.strip().splitlines()[-1],
                      "the verdict line itself must carry the failure, for a caller that lost "
                      "the exit status")

    def test_a_failed_clone_leaves_nothing_behind(self):
        self.run_tool("--apply")
        self.assertFalse(os.path.exists(self.dest),
                         "a partial clone must be discarded, or every retry hits "
                         "'destination already exists' for ever")

    def test_a_non_directory_in_the_way_is_a_failure_not_a_clone_attempt(self):
        os.makedirs(os.path.dirname(self.dest), exist_ok=True)
        with open(self.dest, "w", encoding="utf-8") as handle:
            handle.write("a file where a checkout should be\n")
        code, text = self.run_tool("--apply")
        self.assertEqual(code, clone_siblings.EXIT_CLONE_FAILED)
        self.assertIn("is not a directory", text)
        with open(self.dest, encoding="utf-8") as handle:
            self.assertIn("a file where", handle.read(), "it must not be clobbered")


class UnresolvableIsNamedNotGuessed(CloneSiblingsCase):
    """🔴 "could not look" is its own answer, with its own code, and nothing is invented."""

    def setUp(self):
        super().setUp()
        self.dest = os.path.join(self.tmp, "dev", "Alpha")
        # No `github` block at all, and no recorded remote: there is no URL to be had.
        write_config(self.config, {"knowledge_graph": self.dest})

    def test_an_unresolvable_url_is_named_and_never_guessed(self):
        code, text = self.run_tool()
        self.assertEqual(code, clone_siblings.EXIT_UNRESOLVABLE,
                         "unresolvable must not share an exit code with success:\n%s" % text)
        self.assertIn("UNRESOLVABLE", text)
        self.assertIn("knowledge_graph", text)
        self.assertIn("Alpha", text, "the repository must be named BY NAME")
        self.assertNotIn("github.com", text,
                         "a URL was guessed for a repo with no resolvable remote; a wrong URL "
                         "clones somebody else's repository or fails for ever")

    def test_an_unresolvable_repo_is_not_attempted_under_apply(self):
        before = self.tree(self.tmp)
        code, text = self.run_tool("--apply")
        self.assertEqual(code, clone_siblings.EXIT_UNRESOLVABLE, text)
        self.assertEqual(self.tree(self.tmp), before)
        self.assertNotIn("cloning knowledge_graph", text)

    def test_a_template_without_a_placeholder_is_unresolvable_not_a_literal_url(self):
        write_config(self.config, {"knowledge_graph": self.dest},
                     github={"handle": "danariv",
                             "noreply": "9999999+danariv@users.noreply.github.com",
                             "board_repo": "danariv/Lodestar",
                             "ssh_template": "git@github.com:danariv/fixed.git"})
        deployment._CACHE.clear()
        code, text = self.run_tool()
        self.assertEqual(code, clone_siblings.EXIT_UNRESOLVABLE, text)
        self.assertIn("UNRESOLVABLE", text)

    def test_a_derived_url_uses_the_configured_account_not_this_deployments(self):
        """Nothing may resolve to the host deployment -- that would be a surviving fallback."""
        write_config(self.config, {"knowledge_graph": self.dest},
                     github={"handle": "danariv",
                             "noreply": "9999999+danariv@users.noreply.github.com",
                             "board_repo": "danariv/Lodestar",
                             "ssh_template": "git@github.com:danariv/%s.git"})
        deployment._CACHE.clear()
        code, text = self.run_tool()
        self.assertEqual(code, 0, text)
        self.assertIn("git@github.com:danariv/Alpha.git", text)
        self.assertNotIn(deployment.github("handle", os.path.join(REPO, "sync",
                                                                  "deployment.json")),
                         text, "this deployment's handle leaked into a second person's run")


class RefusesWithoutConfig(unittest.TestCase):
    """An entry point with no deployment config gets ONE SENTENCE, not a traceback."""

    def test_no_config_refuses_with_a_sentence_and_exits_two(self):
        env = dict(os.environ)
        env[deployment.CONFIG_ENV] = os.path.join(
            tempfile.mkdtemp(prefix="no-deployment-"), "absent.json")
        out = subprocess.run([sys.executable, os.path.join(REPO, "bin", "clone_siblings.py"),
                              "--help"], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
        self.assertEqual(out.returncode, 2,
                         "a command that cannot run without the config must refuse, and with "
                         "its own code:\n%s" % out.stdout)
        self.assertIn("REFUSED", out.stdout)
        self.assertNotIn("Traceback", out.stdout,
                         "a traceback says the same thing far less legibly and looks like a bug "
                         "in Lodestar rather than a step the installer has not done")


if __name__ == "__main__":
    unittest.main()
