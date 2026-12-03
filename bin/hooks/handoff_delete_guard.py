#!/usr/bin/env python3
"""PreToolUse hook (Bash): refuse commands that delete or move files under a `handoffs/` directory.

Incident 2026-10-19: subagents deleted 40 handoff files outside `handoff.py --cull`, losing 18
live pointers. The only sanctioned route is
`~/dev/MandrakeWorkflows/tools/handoff/handoff.py --cull --apply` (the tool moved there
2026-11-10; `~/dev/Lodestar/bin/handoff.py` forwards to it, so either path is fine), which
deletes in-process (never through Bash, so this hook cannot see it) after checking supersession
and lessons-filing.

Pragmatic, not airtight: a command segment (split on ; && || | newline) that both names a
`handoffs` path component and contains a delete/move verb (rm, unlink, mv, git rm/mv, find
-delete, shred, trash, os.remove/unlink/rename, shutil.rmtree/move, Path.unlink) is refused.

Allowed without override: a lone `git [-C dir] rm [-q|-f] <paths>` whose every path is a
`handoffs/harvest_*.md` file. That is the harvest route the handoff tool's lessons-filing
check depends on (owner, 2026-11-19); anything else in the command, or any other path, is refused.

Override (one shot, per command): append the shell comment `# handoff-delete-ok`.
Contract: payload on stdin; exit 0 allow, exit 2 refuse with reason on stderr. Unparseable -> 0.
"""

import json
import posixpath
import re
import shlex
import sys

OVERRIDE = "# handoff-delete-ok"
SEGMENT_SPLIT = re.compile(r"\|\||&&|[;|\n]")
HANDOFFS = re.compile(r"(?:^|[/\s'\"=(,\[~])handoffs(?:[/\s'\"*)\],]|$)")
VERBS = re.compile(
    r"(?:^|[\s;&|(`'\"])(?:rm|unlink|rmdir|mv|shred|trash|srm)(?=[\s'\"(]|$)"
    r"|\b(?:File|FileUtils|fs)\.(?:unlink|rm|rm_f|rm_rf|remove|delete|rmtree)\b"
    r"|\.(?:unlinkSync|rmSync|rmdirSync|renameSync)\b"
    r"|\bgit\s+(?:-C\s+\S+\s+)?(?:rm|mv|clean)\b"
    r"|\bfind\b[^\n]*(?:-delete|-exec\s+(?:rm|mv|unlink))"
    r"|\bos\.(?:remove|unlink|rename|replace|rmdir)\b"
    r"|\bshutil\.(?:rmtree|move)\b"
    r"|\.unlink\(|\.rmdir\(|\.rename\(|\.replace\("
)


DELETERS = {"rm", "unlink", "rmdir", "mv", "shred", "trash", "srm"}
INTERPRETERS = re.compile(r"^(?:python[\d.]*|node|perl|ruby|php)$")


CD_SEG = re.compile(r"^\s*\(?\s*(cd|pushd|popd)(?:\s+(.*))?$")


class _DirTracker:
    """Track the virtual working directory across cd / pushd / popd commands."""

    def __init__(self):
        self.cwd = "."
        self.prev = "."
        self.stack = []

    @property
    def inside_handoffs(self) -> bool:
        return "handoffs" in self.cwd.split("/")

    def _resolve(self, target: str) -> str:
        t = target.strip().strip("'\"")
        if not t:
            return "~"
        if t.startswith(("/", "~", "$")):
            return posixpath.normpath(t)
        return posixpath.normpath(posixpath.join(self.cwd, t))

    def step(self, base: str, args) -> None:
        if base == "popd":
            self.prev = self.cwd
            self.cwd = self.stack.pop() if self.stack else "."
            return
        target = None
        after_dd = False
        for a in args:
            if not after_dd and a == "--":
                after_dd = True
                continue
            if not after_dd and a.startswith("-") and a != "-":
                continue
            target = a
            break
        if base == "pushd":
            if target is None:
                if self.stack:
                    self.prev = self.cwd
                    self.cwd, self.stack[-1] = self.stack[-1], self.cwd
                return
            self.stack.append(self.cwd)
        if target is None:
            self.prev, self.cwd = self.cwd, "~"
        elif target == "-":
            self.cwd, self.prev = self.prev, self.cwd
        else:
            new_cwd = self._resolve(target)
            self.prev, self.cwd = self.cwd, new_cwd


def _regex_hit(command: str) -> bool:
    """Old quote-blind check; used only as fallback and for inline interpreter code.
    Tracks the working directory across `cd`/`pushd`/`popd` so a later `cd` that stays
    inside `handoffs/` (e.g. `cd handoffs/x && cd ..`) does not end the check."""
    dirs = _DirTracker()
    for seg in SEGMENT_SPLIT.split(command):
        m = CD_SEG.match(seg)
        if m:
            base = m.group(1)
            rest = (m.group(2) or "").strip()
            if rest.endswith(")") and rest.count(")") > rest.count("("):
                rest = rest[:-1].strip()
            try:
                args = shlex.split(rest) if rest else []
            except ValueError:
                args = rest.split()
            dirs.step(base, args)
            continue
        if VERBS.search(seg) and (dirs.inside_handoffs or HANDOFFS.search(seg)):
            return True
    return False


HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1[^\n]*\n")
PY_DELETERS = {"remove", "unlink", "rmdir", "removedirs", "rename", "renames", "replace", "rmtree", "move"}
PY_RUNNERS = {"system", "popen", "run", "call", "check_call", "check_output", "Popen"}


def _heredoc_bodies(command: str):
    out = []
    for m in HEREDOC.finditer(command):
        delim = m.group(2)
        body = []
        for line in command[m.end():].split("\n"):
            if line.strip() == delim:
                break
            body.append(line)
        out.append("\n".join(body))
    return out


def _py_hit(code: str):
    """True/False when `code` parses as Python: a delete/move CALL that takes a string
    containing a `handoffs` path component (words, dict keys, str.replace do not count).
    None when it does not parse (the caller falls back to the old text check)."""
    import ast
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return None
    names = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    names[t.id] = n.value.value

    def strings(node):
        for x in ast.walk(node):
            if isinstance(x, ast.Constant) and isinstance(x.value, str):
                yield x.value
            elif isinstance(x, ast.Name) and x.id in names:
                yield names[x.id]

    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
            continue
        attr = n.func.attr
        recv = n.func.value
        recv_name = recv.id if isinstance(recv, ast.Name) else ""
        if attr in PY_DELETERS:
            if attr == "replace" and recv_name != "os" and len(n.args) + len(n.keywords) >= 2:
                continue  # str.replace(old, new), not Path.replace(target)
            if any(HANDOFFS.search(" " + s + " ") for s in strings(n)):
                return True
        elif attr in PY_RUNNERS and recv_name in ("os", "subprocess"):
            words = [s for a in n.args for s in strings(a)]
            if _regex_hit(" ".join(words)):
                return True
    return False


def _stdin_code_hit(command: str, base: str = "") -> bool:
    bodies = _heredoc_bodies(command)
    if not bodies:
        return _regex_hit(command)  # code piped in from elsewhere; keep the old conservative check
    for body in bodies:
        hit = _py_hit(body) if base.startswith("python") else None
        if hit is None:  # does not parse
            # Python that does not parse never runs, so it deletes nothing; other languages
            # (perl/node/ruby/php) are not analysed, keep the old text check for them.
            hit = False if base.startswith("python") else _regex_hit(body)
        if hit:
            return True
    return False


def _lexed_hit(command: str):
    """True/False by shell_lex (quoted text is data); raises if the lexer is unavailable."""
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.expanduser(os.path.join(os.environ.get("MACHINIST_DIR", ""), "tools", "hooks")),
              os.path.expanduser("~/dev/Machinist/tools/hooks"),
              os.path.join(here, "..", "..", "..", "Machinist", "tools", "hooks")):
        if os.path.isfile(os.path.join(d, "shell_lex.py")):
            sys.path.insert(0, d)
            break
    import shell_lex
    dirs = _DirTracker()
    for words in shell_lex.commands(command):
        k = shell_lex.resolve(words)
        if k is None:
            continue
        base = os.path.basename(words[k])
        args = words[k + 1:]
        if base in ("cd", "pushd", "popd"):
            dirs.step(base, args)
            continue
        inside = dirs.inside_handoffs
        touches = inside or any(HANDOFFS.search(" " + a + " ") for a in args)
        if base in DELETERS:
            if touches:
                return True
        elif base == "git":
            i = 0
            while i < len(args) and args[i].startswith("-"):
                i += 2 if args[i] in ("-C", "-c") else 1
            sub = args[i] if i < len(args) else ""
            rest = args[i + 1:]
            if sub in ("rm", "mv", "clean") and (inside or any(HANDOFFS.search(" " + a + " ") for a in rest)):
                if sub == "rm" and "--cached" in rest:
                    continue  # index only; deletes nothing on disk
                return True
        elif base == "find":
            if touches and ("-delete" in args or any(
                    a == "-exec" and j + 1 < len(args) and os.path.basename(args[j + 1]) in DELETERS
                    for j, a in enumerate(args))):
                return True
        elif INTERPRETERS.match(base):
            if "-c" in args or "-e" in args:
                code = " ".join(args)
                if _regex_hit(code) or (inside and VERBS.search(code)):
                    return True
            elif not [a for a in args if not a.startswith("-")]:
                if _stdin_code_hit(command, base) or (
                        inside and any(VERBS.search(b) for b in _heredoc_bodies(command))):
                    return True
            # else: runs a script file; the rest are its arguments, i.e. data
    return False


HARVEST_RM = re.compile(
    r"^\s*git(?:\s+-C\s+\S+)?\s+rm(?:\s+-[qf]+)*(?:\s+(?:\S*/)?handoffs/harvest_[\w.-]*\.md)+\s*$"
)


def decide(command: str):
    """Return a refusal reason, or None to allow."""
    if OVERRIDE in command or HARVEST_RM.match(command):
        return None
    try:
        hit = _lexed_hit(command)
    except Exception:
        hit = _regex_hit(command)
    if hit:
        if True:
            return (
                "REFUSED: this command deletes or moves files under a handoffs/ directory. "
                "Handoffs carry live pointers; 40 were deleted by hand on 2026-10-19. "
                "Use the sanctioned route: python3 ~/dev/MandrakeWorkflows/tools/handoff/"
                "handoff.py --cull (dry run) then --cull --apply (the old "
                "~/dev/Lodestar/bin/handoff.py path still forwards to it). "
                "If the owner truly asked for this deletion, "
                "append the comment `%s` to the command." % OVERRIDE
            )
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return 0
        command = str((event.get("tool_input") or {}).get("command") or "")
    except Exception:
        return 0
    reason = decide(command)
    if reason:
        sys.stderr.write(reason + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
