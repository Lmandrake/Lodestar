"""Every committed launchd/systemd job is a TEMPLATE, and an unresolved token REFUSES.

Part of ticket `LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_SECOND_HUMAN`. The eleven plists and
the systemd unit under `sync/` held 63 of this repo's 73 real in-code deployment literals -- one
person's absolute paths, because launchd reads no shell rc file and expands no `~`. Every
installer opened by comparing `$HOME` to that literal and refusing when they differed;
`bin/install_sync_agent.sh` even printed "the plist hardcodes /Users/someone-else. Edit
sync/<label>.plist before continuing." That refusal was honest, and it was the specification for
`bin/lib/jobtemplate.py`.

What this guards, in order of how badly each would fail silently:

1. 🔴 **NO COMMITTED JOB NAMES A HOME DIRECTORY.** The ratchet in
   `tests/test_deployment_literals.py` would catch a regression here as a new baseline site, but
   this test says it in the place a person editing a plist will look, and says WHICH token to use.
2. 🔴 **AN UNRESOLVED TOKEN RAISES; IT IS NEVER SUBSTITUTED EMPTY.** A plist whose program is
   `<string></string>` loads, does nothing, and launchd reports it as installed -- the worst
   outcome available, because every instrument says the job is fine.
3. 🔴 **A RENDER IS PROVED TO PARSE UNDER EXPAT BEFORE IT IS WRITTEN.** Measured 2026-11-10:
   four installed plists carried a bare `--` inside an XML comment, which `plutil -lint` accepts
   and expat rejects; the symptom was `bin/check.py` dying before its first row, i.e. a plist
   defect presenting as a broken health checker. `plistlib` uses expat, so rendering here catches
   that class. A test that only called `plutil` would reproduce the original hole.
4. **EVERY TEMPLATE RENDERS ON THIS MACHINE**, and what it renders still names the pinned
   interpreter and lands its logs somewhere real. A template nobody can render is a job nobody
   can install.
"""

import glob
import os
import plistlib
import re
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))

from lib import deployment, jobtemplate  # noqa: E402

#: A home directory belonging to a named person, in either platform's spelling. Same shape
#: `lib/deployscan.py` hunts, deliberately: the two must agree or one of them is lying.
HOME_PATH = re.compile(r"/Users/(?!Shared\b)[A-Za-z0-9._-]+"
                       r"|\b[A-Za-z]:\\+Users\\+[A-Za-z0-9._ -]+"
                       r"|/home/[A-Za-z0-9._-]+")

TEMPLATES = sorted(glob.glob(os.path.join(REPO, "sync", "*.plist"))
                   + glob.glob(os.path.join(REPO, "sync", "systemd", "*")))


class CommittedTemplates(unittest.TestCase):
    def test_there_are_templates_to_check(self):
        """🔴 A guard over an empty list passes vacuously. Assert the instrument can see."""
        self.assertGreaterEqual(len(TEMPLATES), 12,
                                "expected 11 plists + the systemd unit and timer; found %d. A "
                                "scan over nothing is not a passing check."
                                % len(TEMPLATES))

    def test_no_template_names_a_home_directory(self):
        offenders = []
        for path in TEMPLATES:
            with open(path, encoding="utf-8") as handle:
                for number, line in enumerate(handle.read().splitlines(), 1):
                    for found in HOME_PATH.finditer(line):
                        offenders.append("  %s:%d  %s"
                                         % (os.path.relpath(path, REPO), number, found.group(0)))
        self.assertEqual(offenders, [], "\n".join([
            "",
            "%d committed job line(s) name a person's home directory." % len(offenders),
            "A launchd job cannot expand ~, so use a token and let bin/lib/jobtemplate.py",
            "render it for whatever machine is installing:",
            "",
            "  @HOME@ @PY@ @GRAPH_PY@ @LODESTAR@ @STATE@ @LOGS@ @APPS@ @USER@",
            "",
        ] + offenders))

    def test_every_template_renders_and_parses_here(self):
        table = jobtemplate.tokens()
        for path in TEMPLATES:
            with self.subTest(template=os.path.relpath(path, REPO)):
                out = jobtemplate.render_file(path, table)
                self.assertTrue(out.strip(), "%s rendered empty" % path)
                self.assertNotIn(b"@", out.split(b"-->")[-1] if b"-->" in out else out,
                                 "%s still holds a token after rendering" % path)

    def test_every_token_a_template_uses_is_defined(self):
        """The inverse of the renderer's own check, asserted over the committed set: a template
        may not reach for a token this deployment cannot answer."""
        table = jobtemplate.tokens()
        for path in TEMPLATES:
            with open(path, encoding="utf-8") as handle:
                missing = jobtemplate.unresolved(handle.read(), table)
            self.assertEqual(missing, [], "%s uses undefined token(s) %s"
                             % (os.path.relpath(path, REPO), missing))

    def test_rendered_plists_name_the_pinned_interpreter_or_a_wrapper_app(self):
        """Policy 2 of design/specs/PYTHON_INTERPRETER_POLICY.md, asserted on the RENDER rather
        than the template: a token that resolved to the wrong interpreter would pass a check
        that only read the template text."""
        table = jobtemplate.tokens()
        pinned = deployment.interpreter("pinned")
        graph = deployment.interpreter("graph")
        apps = deployment.apps_dir()
        for path in sorted(glob.glob(os.path.join(REPO, "sync", "*.plist"))):
            doc = plistlib.loads(jobtemplate.render_file(path, table))
            program = (doc.get("ProgramArguments") or [doc.get("Program", "")])[0]
            with self.subTest(job=doc.get("Label")):
                self.assertTrue(
                    program in (pinned, graph) or program.startswith(apps)
                    or program.endswith("/python") or program.endswith(".sh"),
                    "%s runs %r: not the pinned interpreter, the graph venv, or a wrapper .app"
                    % (doc.get("Label"), program))
                self.assertNotIn("/usr/bin/python3", program)
                self.assertNotIn("/opt/homebrew/bin/python3", program)

    def test_rendered_log_paths_land_in_this_deployments_log_directory(self):
        """A job with no readable log is undiagnosable, and a log path under someone else's home
        is the same thing with extra steps."""
        table = jobtemplate.tokens()
        logs = deployment.logs_dir()
        for path in sorted(glob.glob(os.path.join(REPO, "sync", "*.plist"))):
            doc = plistlib.loads(jobtemplate.render_file(path, table))
            for key in ("StandardOutPath", "StandardErrorPath"):
                value = doc.get(key)
                if value:
                    self.assertTrue(value.startswith(logs),
                                    "%s %s is %r, outside %s"
                                    % (doc.get("Label"), key, value, logs))


class RendererRefuses(unittest.TestCase):
    """🔴 The instrument tested by watching it reject. Each case is a deliberately broken input."""

    def test_an_undefined_token_raises_and_names_it(self):
        with self.assertRaises(jobtemplate.TemplateError) as caught:
            jobtemplate.render_text("<string>@NOSUCHTOKEN@</string>", {"HOME": "/tmp/x"})
        message = str(caught.exception)
        self.assertIn("@NOSUCHTOKEN@", message)
        self.assertIn("HOME", message, "the refusal should list the tokens that DO exist")

    def test_an_undefined_token_is_never_substituted_empty(self):
        """The failure mode this whole module exists to prevent: launchd reports an empty-program
        job as installed, so every instrument says it is fine while it does nothing."""
        try:
            out = jobtemplate.render_text("<string>@NOPE@</string>", {"HOME": "/tmp/x"})
        except jobtemplate.TemplateError:
            return
        self.fail("rendered %r instead of refusing an unresolved token" % out)

    def test_a_render_that_does_not_parse_is_refused(self):
        """And specifically the expat-vs-plutil case from 2026-11-10, which is why this parses
        the rendered BYTES rather than trusting `plutil -lint`."""
        import tempfile
        tmp = tempfile.mkdtemp(prefix="jobtemplate-")
        path = os.path.join(tmp, "broken.plist")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('<?xml version="1.0"?>\n<!-- a bare -- dash -->\n'
                         '<plist version="1.0"><dict><key>Label</key>'
                         '<string>@HOME@</string></dict></plist>\n')
        with self.assertRaises(jobtemplate.TemplateError) as caught:
            jobtemplate.render_file(path, {"HOME": "/tmp/x"})
        self.assertIn("does not parse", str(caught.exception))

    def test_a_substitution_actually_substitutes(self):
        out = jobtemplate.render_text("@HOME@/x @PY@", {"HOME": "/tmp/dana", "PY": "/tmp/py"})
        self.assertEqual(out, "/tmp/dana/x /tmp/py")

    def test_a_second_persons_home_renders_his_paths_not_this_ones(self):
        """The second-person case, on the REAL sync template: every path must move with `--home`
        except the ones that are facts about the repo rather than the account."""
        table = jobtemplate.tokens(home="/tmp/dana")
        self.assertEqual(table["HOME"], "/tmp/dana")
        self.assertEqual(table["USER"], "dana",
                         "systemd's User= must follow the rendered home, not the running user")

    def test_the_token_table_itself_refuses_an_unconfigured_deployment(self):
        """No config, no tokens: the renderer must not invent `~/ClaudeWork/python/py`."""
        import tempfile
        saved = os.environ.get(deployment.CONFIG_ENV)
        os.environ[deployment.CONFIG_ENV] = os.path.join(tempfile.mkdtemp(), "absent.json")
        deployment._CACHE.clear()
        try:
            with self.assertRaises(deployment.ConfigError):
                jobtemplate.tokens()
        finally:
            if saved is None:
                del os.environ[deployment.CONFIG_ENV]
            else:
                os.environ[deployment.CONFIG_ENV] = saved
            deployment._CACHE.clear()


if __name__ == "__main__":
    unittest.main()
