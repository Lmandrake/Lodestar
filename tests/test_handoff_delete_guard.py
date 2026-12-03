"""Tests for bin/hooks/handoff_delete_guard.py."""

import json
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "bin", "hooks", "handoff_delete_guard.py")
sys.path.insert(0, os.path.join(REPO, "bin", "hooks"))
import handoff_delete_guard as guard  # noqa: E402
from tests import needs_private  # noqa: E402


def _lexer_present():
    here = os.path.dirname(os.path.abspath(__file__))
    return any(os.path.isfile(os.path.join(d, "shell_lex.py")) for d in (
        os.path.expanduser("~/dev/Machinist/tools/hooks"),
        os.path.join(here, "..", "..", "Machinist", "tools", "hooks")))


class GuardTest(unittest.TestCase):
    @unittest.skipUnless(_lexer_present(), "needs the external shell_lex module (quote-aware lexing); "
                                           "the regex fallback is quote-blind by design")
    def test_quote_blind_false_positives_allowed(self):
        for cmd in [
            "git rm --cached handoffs/x.md",
            "python3 ticket.py new --body 'mentions rm handoffs/a and git rm handoffs/x'",
            'echo "rm handoffs/a"',
        ]:
            self.assertIsNone(guard.decide(cmd), cmd)

    def test_refuses_deleting_forms(self):
        for cmd in [
            "rm ~/dev/Foo/handoffs/a.md",
            "rm -f handoffs/*.md",
            "cd x && git rm handoffs/a.md",
            "git -C /r rm -r handoffs",
            "mv handoffs/a.md /tmp/",
            "find ~/dev/Foo/handoffs -name '*.md' -delete",
            "find handoffs -type f -exec rm {} +",
            "unlink ./handoffs/a.md",
            "python3 -c \"import os; os.remove('/r/handoffs/a.md')\"",
            "python3 -c \"import shutil; shutil.rmtree('handoffs')\"",
            "python3 -c \"from pathlib import Path; Path('handoffs/a.md').unlink()\"",
        ]:
            self.assertIsNotNone(guard.decide(cmd), cmd)

    def test_harvest_file_removal_allowed_only_alone(self):
        for cmd in ("git rm handoffs/harvest_2026-11-19.md",
                    "git -C /r/repo rm -q handoffs/harvest_a.md handoffs/harvest_b.md"):
            self.assertIsNone(guard.decide(cmd), cmd)
        for cmd in ("git rm handoffs/SOLO_HANDOFF_202611190354.md",
                    "git rm handoffs/harvest_a.md handoffs/SOLO_HANDOFF_1.md",
                    "git rm handoffs/harvest_a.md; rm handoffs/SOLO_HANDOFF_1.md",
                    "git rm handoffs/harvest_a.md && git rm handoffs/SOLO_HANDOFF_1.md",
                    "rm handoffs/harvest_a.md"):
            self.assertIsNotNone(guard.decide(cmd), cmd)

    def test_allows_harmless_and_sanctioned(self):
        for cmd in [
            "ls handoffs/",
            "cat handoffs/a.md",
            "python3 ~/dev/Lodestar/bin/handoff.py --cull --apply",
            "rm /tmp/scratch.txt",
            "git rm src/old.py",
            "git add handoffs/a.md && git commit -m x",
            "mv notes.md archive/",
        ]:
            self.assertIsNone(guard.decide(cmd), cmd)

    # --- heredoc bodies (2026-11-19 false refusal) ---
    def _fixture(self):
        with open(os.path.join(REPO, "tests", "fixtures", "handoff_guard_heredoc_cmd.txt")) as h:
            return h.read()

    def test_verbatim_refused_command_is_allowed(self):
        self.assertIsNone(guard.decide(self._fixture()))

    def test_heredoc_prose_and_words_allowed(self):
        for cmd in [
            "python3 - <<'EOF'\nd = {}\nd['handoffs'] = 1\nprint('rm handoffs/a, then mv handoffs/b')\n"
            "s = 'x'.replace('handoffs', 'h')\n(root / '.git').rmdir()\nEOF",
            "python3 <<EOF\n# we never unlink handoffs/ here\nprint('rmdir handoffs')\nEOF",
            "python3 - <<'EOF'\nrm handoffs/a.md is what the guard forbids\nEOF",
            'grep -rn "rm handoffs" docs/',
            'echo "do not rm handoffs/x"',
            'git commit -m "stop deleting handoffs/ by hand: rm handoffs/a.md is refused"',
            "git commit -m 'x' -m 'unlink handoffs'",
            "cat <<'EOF'\nrm -rf handoffs\nEOF",
        ]:
            self.assertIsNone(guard.decide(cmd), cmd)

    def test_heredoc_real_calls_still_refused(self):
        for cmd in [
            "python3 - <<'EOF'\nimport shutil\nshutil.rmtree('state/handoffs')\nEOF",
            "python3 <<EOF\nimport os\nos.remove('handoffs/A.md')\nEOF",
            "python3 - <<'EOF'\nfrom pathlib import Path\nPath('x/handoffs/A.md').unlink()\nEOF",
            "python3 - <<'EOF'\nimport os\np = 'handoffs/A.md'\nos.rename(p, '/tmp/a')\nEOF",
            "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['rm', 'handoffs/A.md'])\nEOF",
            "python3 - <<'EOF'\nimport os\nos.system('rm handoffs/A.md')\nEOF",
            "bash <<'EOF'\nrm handoffs/A.md\nEOF",
            "perl <<'EOF'\nsystem(\"rm handoffs/A.md\");\nEOF",
            "sh <<EOF\nrm handoffs/A.md\nEOF",
            "git rm handoffs/A.md",
            "rm infrastructure/state/handoffs/X.md",
            "rm -rf handoffs",
            "find handoffs -name '*.md' -delete",
            "python3 -c \"import os; os.remove('handoffs/A.md')\"",
        ]:
            self.assertIsNotNone(guard.decide(cmd), cmd)

    def test_cd_into_handoffs_then_delete_refused(self):
        for cmd in [
            "cd handoffs && rm A.md",
            "cd ~/dev/Foo/handoffs; rm -f A.md",
            "cd infrastructure/state/handoffs\nmv A.md /tmp/",
            "(cd handoffs && rm A.md)",
            "pushd handoffs && git rm A.md",
            "cd handoffs && find . -name '*.md' -delete",
            "cd handoffs && python3 -c \"import os; os.remove('A.md')\"",
            "cd handoffs/x && cd .. && rm A.md",
            "cd ~/dev/Foo/handoffs/sub && cd .. && rm A.md",
            "cd handoffs && cd sub && rm A.md",
            "cd handoffs && cd . && rm A.md",
            "cd handoffs && cd /tmp && cd - && rm A.md",
            "pushd handoffs && pushd /tmp && popd && rm A.md",
        ]:
            self.assertIsNotNone(guard.decide(cmd), cmd)
            self.assertTrue(guard._regex_hit(cmd), "regex fallback missed: " + cmd)

    def test_cd_elsewhere_or_back_out_allowed(self):
        for cmd in [
            "cd src && rm A.md",
            "cd handoffs && ls && cd .. && rm A.md",
            "cd handoffs && cd /tmp && rm A.md",
            "cd handoffs/x && cd ../.. && rm A.md",
            "pushd handoffs && popd && rm A.md",
            "cd handoffs && cat A.md",
            "cd handoffs; git status",
        ]:
            self.assertIsNone(guard.decide(cmd), cmd)
            self.assertFalse(guard._regex_hit(cmd), "regex fallback false positive: " + cmd)

    def test_perl_unlink_call_refused(self):
        for cmd in [
            "perl <<'EOF'\nunlink('handoffs/A.md');\nEOF",
            "perl -e \"unlink('handoffs/A.md')\"",
            "ruby <<'EOF'\nFile.unlink('handoffs/A.md')\nEOF",
            "node <<'EOF'\nrequire('fs').unlinkSync('handoffs/A.md')\nEOF",
        ]:
            self.assertIsNotNone(guard.decide(cmd), cmd)

    def test_override_works_in_heredoc_command(self):
        self.assertIsNone(guard.decide(
            "python3 - <<'EOF'\nimport os\nos.remove('handoffs/A.md')\nEOF\n# handoff-delete-ok"))

    def test_override_token(self):
        self.assertIsNone(guard.decide("rm handoffs/a.md  # handoff-delete-ok"))

    def _run(self, payload):
        return subprocess.run([sys.executable, HOOK], input=json.dumps(payload),
                              capture_output=True, text=True)

    def test_exit_codes_and_pointer(self):
        bad = self._run({"tool_name": "Bash", "tool_input": {"command": "rm handoffs/x.md"}})
        self.assertEqual(bad.returncode, 2)
        self.assertIn("handoff.py --cull", bad.stderr)
        self.assertEqual(self._run({"tool_name": "Bash", "tool_input": {"command": "ls"}}).returncode, 0)
        self.assertEqual(self._run({"tool_name": "Write", "tool_input": {}}).returncode, 0)
        junk = subprocess.run([sys.executable, HOOK], input="not json", capture_output=True, text=True)
        self.assertEqual(junk.returncode, 0)

    @needs_private("claude/settings-base.json")
    def test_wired_into_settings_base(self):
        with open(os.path.join(REPO, "claude", "settings-base.json")) as handle:
            base = json.load(handle)
        cmds = [h["command"] for g in base["hooks"]["PreToolUse"] if g.get("matcher") == "Bash"
                for h in g["hooks"]]
        # Since 2026-10-24 the guard runs inside Machinist's one-process Bash dispatcher.
        self.assertTrue(any(c.endswith("bin/hooks/handoff_delete_guard.py")
                            or c.endswith("Machinist/tools/hooks/bash_guard.py") for c in cmds))

    def test_reached_through_the_dispatcher(self):
        dispatcher = os.path.expanduser("~/dev/Machinist/tools/hooks/bash_guard.py")
        if not os.path.isfile(dispatcher):
            self.skipTest("Machinist not on this machine")
        body = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm handoffs/a.md"}})
        p = subprocess.run([sys.executable, dispatcher, "--checks", "handoff"], input=body,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("handoff.py --cull", p.stderr)


if __name__ == "__main__":
    unittest.main()
