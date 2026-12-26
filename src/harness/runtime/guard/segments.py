"""The command normaliser: a bash syntax tree (`shfmt --to-json`) into one record per simple command, the way the shell
would run them, plus the strings to parse again and the output redirections.

Each segment carries the directory it runs in (the starting directory moved by every earlier `cd` whose target holds no `$`
or backtick), its heredoc and here-string text, whether each word was quoted, and its words after leading assignments and
wrappers (`env`, `sudo`, `timeout`, `if`, ...) with their options. Read as structure: `$(...)`, backticks and process
substitutions anywhere (also an unquoted heredoc's body) come straight from the tree as payloads; `[[ ]]`, `(( ))`, `let` and
loop headers give only those payloads. `sh -c`, `eval` and a shell's stdin are payloads too: strings the caller parses again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from harness.runtime.guard.leading import SHELL, lead, literal, resolve, shell_input
from harness.runtime.guard.words import Node, Source, Word, substitutions

OUTPUT_REDIRECTS = (">", ">>", ">|", "&>", "&>>")


@dataclass
class Segment:
    dir: str
    body: str
    quoted: str
    words: list[str]
    pipe: int = 0
    shin: bool = False
    cat: bool = False
    lit: str | None = None


@dataclass
class Item:
    """Statements still to walk, or (`text` set) a string for the caller to parse again."""

    dir: str
    stmts: list[Node] = field(default_factory=list)
    text: str | None = None


def bits(words: list[Word]) -> str:
    return "".join("1" if word.q else "0" for word in words)


class Walker:
    def __init__(self, tree: Node, text: str, directory: str, home: str) -> None:
        self.source, self.home, self.dir = Source(text), home, directory
        self.segs: list[Segment] = []
        self.redirs: list[tuple[str, str]] = []
        self.queue = [Item(directory, tree.get("Stmts") or [])]
        self.pipein = self.last = 0

    def walk(self) -> None:
        """Every queued item in order, then the shells that read stdin."""
        index = 0
        while index < len(self.queue):
            item = self.queue[index]
            index += 1
            if item.text is None:
                self.scan(item)

    def scan(self, item: Item) -> None:
        first = len(self.segs)
        self.dir, self.pipein, self.last = item.dir, 0, 0
        for st in item.stmts:
            self.stmt(st)
        self.stdins(first)

    def payload(self, text: str, directory: str) -> None:
        self.queue.append(Item(directory, text=text))

    def enqueue_substitutions(self, *nodes: object) -> None:
        for sub in substitutions(list(nodes)):
            self.queue.append(Item(self.dir, sub.get("Stmts") or []))

    def add_redirects(self, redirs: list[Node] | None) -> None:
        for redir in redirs or []:
            if redir.get("Op") in OUTPUT_REDIRECTS:
                self.redirs.append((self.dir, self.source.word(redir["Word"]).t))

    def stmt(self, st: Node) -> None:
        cmd = st.get("Cmd") or {}
        kind = cmd.get("Type") or ""
        op = cmd.get("Op")
        if kind == "CallExpr":
            self.seg(st, [self.source.word(a) for a in cmd.get("Args") or []], [cmd.get("Assigns"), cmd.get("Args")])
        elif kind == "DeclClause":
            words = [Word(cmd["Variant"]["Value"])] + [self.source.declaration_word(a) for a in cmd.get("Args") or []]
            self.seg(st, words, cmd.get("Args"))
        elif kind == "BinaryCmd" and op in ("|", "|&"):
            self.stmt(cmd["X"])
            self.pipein = self.last if self.last > 0 else -1
            self.stmt(cmd["Y"])
        elif kind == "BinaryCmd" and op == "||":
            self.stmt(cmd["X"])
            self.pipein = 0
            self.stmt(cmd["Y"])
        elif kind == "BinaryCmd":
            self.stmt(cmd["X"])
            self.stmt(cmd["Y"])
        elif kind in ("TimeClause", "CoprocClause"):
            if cmd.get("Stmt") is not None:
                self.stmt(cmd["Stmt"])
            self.enqueue_substitutions(st.get("Redirs"))
            self.add_redirects(st.get("Redirs"))
        else:
            self.compound(cmd, kind)
            self.enqueue_substitutions(st.get("Redirs"))
            self.add_redirects(st.get("Redirs"))
            self.last = 0

    def stmts(self, nodes: list[Node] | None) -> None:
        for node in nodes or []:
            self.stmt(node)

    def if_clause(self, clause: Node) -> None:
        self.stmts(clause.get("Cond"))
        self.stmts(clause.get("Then"))
        if clause.get("Else") is not None:
            self.if_clause(clause["Else"])

    def compound(self, cmd: Node, kind: str) -> None:
        if kind in ("Subshell", "Block"):
            self.stmts(cmd.get("Stmts"))
        elif kind == "IfClause":
            self.if_clause(cmd)
        elif kind == "WhileClause":
            self.stmts(cmd.get("Cond"))
            self.stmts(cmd.get("Do"))
        elif kind == "ForClause":
            self.enqueue_substitutions(cmd.get("Loop"))
            self.stmts(cmd.get("Do"))
        elif kind == "CaseClause":
            self.enqueue_substitutions(cmd.get("Word"))
            for item in cmd.get("Items") or []:
                self.enqueue_substitutions(item.get("Patterns"))
                self.stmts(item.get("Stmts"))
        elif kind == "FuncDecl":
            self.stmt(cmd["Body"])
        else:
            self.enqueue_substitutions(cmd)

    def seg(self, st: Node, ws: list[Word], nodes: object) -> None:
        """One simple command: its words, its here-string and heredoc text, and what it does to the scan. When an
        expansion that may be empty sits in a word, a second record follows with those expansions removed (a word left
        empty and unquoted dropped, as bash drops it), so `${X}git` reads as git."""
        redirs = st.get("Redirs") or []
        body = "".join(
            [self.source.word(r["Word"]).t + "\n" for r in redirs if r.get("Op") == "<<<"]
            + [re.sub(r"[^\n]*$", "", self.source.raw(r["Hdoc"]), count=1) for r in redirs if r.get("Op") in ("<<", "<<-") and r.get("Hdoc") is not None]
        )
        self.enqueue_substitutions(nodes)
        self.enqueue_substitutions([[r.get("Word"), r.get("Hdoc")] for r in redirs])
        self.add_redirects(redirs)
        a = [w.t for w in ws]
        i = lead(a)
        if i >= len(a):
            self.last = 0
            return
        base = re.sub(r".*/", "", a[i], count=1)
        k = len(self.segs)
        self.segs.append(Segment(self.dir, body, bits(ws[i:]), a[i:], self.pipein))
        alt = [w for w in ws if (w.t if w.e is None else w.e) != "" or w.q]
        e = [w.t if w.e is None else w.e for w in alt]
        if e != a and (ai := lead(e)) < len(e):
            self.segs.append(Segment(self.dir, "", bits(alt[ai:]), e[ai:], 0))
        self.pipein, self.last = 0, k + 1
        self.effect(base, a, i, k)

    def effect(self, base: str, a: list[str], i: int, k: int) -> None:
        """What the command at `a[i]` does to what follows: `cd` moves the directory, a shell runs a payload or reads
        stdin, `echo`, `printf` and `cat` can feed a shell, `eval` runs its words."""
        if base == "cd":
            j = next((j for j in range(i + 1, len(a)) if not re.search(r"^-.", a[j])), None)
            if j is None:
                self.dir = resolve("~", self.dir, self.home)
            elif not re.search(r"[$`]|[\x00-\x1f\x7f-\x9f]", a[j]):
                self.dir = resolve(a[j], self.dir, self.home)
        elif SHELL.search(base):
            reads, j = shell_input(a, i)
            if reads == "c":
                self.payload(a[j], self.dir)
            elif reads == "stdin":
                self.segs[k].shin = True
        elif base in ("echo", "printf"):
            self.segs[k].lit = literal(a, i, base)
        elif base == "cat":
            self.segs[k].cat = all(w.startswith("-") for w in a[i + 1 :])
        elif base == "eval" and i < len(a) - 1:
            self.payload(" ".join(a[i + 1 :]), self.dir)

    def stdins(self, first: int) -> None:
        """A shell that reads stdin gets its own heredoc or here-string, or what an `echo`, `printf` or heredoc `cat`
        pipes into it; what any other producer pipes is not read."""
        for g in self.segs[first:]:
            if not g.shin:
                continue
            if g.body != "":
                self.payload(g.body, g.dir)
                continue
            p = g.pipe
            while p > 0 and self.segs[p - 1].cat and self.segs[p - 1].body == "":
                p = self.segs[p - 1].pipe
            if p > 0 and self.segs[p - 1].lit is not None:
                self.payload(self.segs[p - 1].lit or "", g.dir)
            elif p > 0 and self.segs[p - 1].cat:
                self.payload(self.segs[p - 1].body, g.dir)

    def payloads(self) -> list[tuple[str, str]]:
        return [(item.dir, item.text) for item in self.queue if item.text is not None]


def normalise(tree: Node, text: str, directory: str, home: str) -> Walker:
    walker = Walker(tree, text, directory, home)
    walker.walk()
    return walker
