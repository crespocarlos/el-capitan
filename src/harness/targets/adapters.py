"""What every harness adapter shares: its manifest, the hook contract, and the harness-free sources it renders.

A harness is `harness/targets/<id>.json` (its manifest: each capability with a value or a declared `fallback`) and
`harness/targets/<id>.py` (its adapter: `render`, `normalize`, `encode`). The hook rules are harness-free: `contract.json`
in the hooks directory names each rule's canonical event, script, fail mode and timeout, and a rule reads one
normalised event on stdin. Only this package knows a harness's payloads, event names and config files.
"""

from __future__ import annotations

import importlib
import json
import re
import shlex
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from lib.cli import HARNESS_ENV, MARKER_ANYWHERE
from lib.files import first_user_line
from lib.markdown import FRONTMATTER, fill, frontmatter, skill_body
from lib.runtime import RuntimePaths

HERE = Path(__file__).resolve().parent
IDS = tuple(sorted(path.stem for path in HERE.glob("*.json")))
# The version of the normalised event and the contract (`version`): `elcap hook` refuses a contract stamped otherwise.
VERSION = 2
# The one entry point every registration runs: a launcher in ~/.agent/bin, so a refactor that moves a rule file never
# strands an installed registration.
LAUNCHER = "elcap"
ENTRY = f'"$HOME/.agent/bin/{LAUNCHER}" hook'
HOOK_REGISTRATION = re.compile(rf"/\.agent/bin/{LAUNCHER}\\?['\"]? hook ")  # in a rendered file, however its quotes are escaped
# The always-on rules' bodies, one file under HOME, for a harness that reads no user-level rules file (Cursor).
# Outside ~/.agent/hooks (install-only): the session-start refresh rewrites this file after a pull.
ALWAYS_ON = ".agent/always-on.md"
# A read-only agent's frontmatter `tools:` line ends with this YAML comment, so the source line is a valid list by
# itself; rendering replaces it with one `, mcp__<server>__*` for el-capitan's read server (`elcap`, never `elcap-ops`)
# and per server in `mcp` of ~/.agent/config.json.
PLACEHOLDER_COMMENT = re.compile(r"[ \t]+#[ \t]*\{\{mcp_servers\}\}[ \t]*$")
TOOLS_LINE = re.compile(r"^tools:[ \t]*(.*)$", re.MULTILINE)  # the shape `lint_prompts.TOOLS_LINE` reads
ELCAP_SERVERS = ("elcap", "elcap-ops")  # el-capitan's own servers, which no role names
LEGACY_SERVERS = ("crew", "crew-ops")  # their names before the rename: install removes them so no harness runs both
# The neutral installed home every harness links from: one link per skill, and the contracts the review tools append to
# a dispatch (the checkout's `agents/references`).
SKILLS = ".agent/skills"
REFERENCES = ".agent/references"
ACCESS = ("readonly", "probe")  # an agent's frontmatter `access:`, which `lint_prompts` checks
REVISION_ENV = "ELCAP_REVISION"  # in each el-capitan server's registration: the installed revision
# elcap-ops tools no harness allowlists, so each call waits for the owner: the `Access.GATED` verbs of `elcap_tool.VERBS`
# (harness may not import tools; `test_install_blocks` holds the two equal).
OWNER_ONLY = ("mem_consolidate", "mem_rescope", "mem_retire", "pr_thread", "review_close")
# `addon/`: the opt-in add-ons, `rules/`, `skills/` and `agents/` rendered beside core once the user says yes to
# install.sh's question, which the manifest records as `addon`.
ADDON = "addon"
ADDON_CONTENT = ("rules/*.mdc", "skills/*/SKILL.md", "agents/*.md")
LEGACY_ADDON = "owner"  # `addons/owner`, now `addon/`: a manifest whose `addons` list names it said yes
PROTECTED_RULE = "rules/core.mdc"  # core's precedence and hard constraints: no add-on replaces them


def manifest(harness: str) -> dict:
    """`<harness>.json`; ValueError when its `tested` (the one record of the last live run) is malformed. A harness is
    verified when `tested.version` names a version, with the date in `tested.on`; `live` is only a free-text note."""
    path = HERE / f"{harness}.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    tested = spec.get("tested")
    command = tested.get("command") if isinstance(tested, dict) else None
    if not (isinstance(command, list) and command and all(isinstance(part, str) for part in command)):
        raise ValueError(f"{path}: `tested` needs `command`, the argv that prints the installed version")
    version = tested.get("version", False)  # absent is malformed; null is never tested live
    if not (version is None or (isinstance(version, str) and isinstance(tested.get("on"), str))):
        raise ValueError(f"{path}: `tested.version` is null or a version, with the date of that live run in `tested.on`")
    return spec


def adapter(harness: str) -> ModuleType:
    return importlib.import_module(f"harness.targets.{harness.replace('-', '_')}")


def ours(command: object, harness: str = "") -> bool:
    """A command running el-capitan's launcher (for `harness`, when named), however its path is quoted or spelled
    (`$HOME`, `${HOME}`, absolute)."""
    if not isinstance(command, str):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    return bool(words) and words[0].endswith(f"/.agent/bin/{LAUNCHER}") and words[1:2] == ["hook"] and (not harness or words[2:3] == [harness])


def hook_files(harness: str, root: Path, home: Path) -> list[Path]:
    """Each installed file that may register this harness's hooks: the adapter's `hook_files(home)` when it has one
    (Claude Code: one per config dir), else each rendered file that runs the launcher."""
    own = getattr(adapter(harness), "hook_files", None)
    if own is not None:
        return own(home)
    return [home / path for path, (_, content) in adapter(harness).render(root, home).items() if HOOK_REGISTRATION.search(content)]


def hooks_dir(checkout: Path | None = None) -> Path:
    """The hook rules: the checkout's when rendering, else the copy install wrote (`~/.agent/hooks`)."""
    return checkout / "hooks" if checkout else RuntimePaths.default().hooks


PYTHON_RULES = "harness.runtime."  # a rule's `python` module lives here: `contract.json` never names other code


def contract(hooks: Path) -> dict:
    """The hook rules. Each names exactly one of `run` (a script under `hooks`) and `python` (a module under
    `harness.runtime` with `run(event, env, hooks, errors)`); a rule that names neither or both, or a module elsewhere,
    is a ValueError."""
    rules = json.loads((hooks / "contract.json").read_text(encoding="utf-8"))
    for rule in rules.get("rules", []):
        script, module = rule.get("run"), rule.get("python")
        if (script is None) == (module is None) or (module is not None and not str(module).startswith(PYTHON_RULES)):
            raise ValueError(f"hook rule {rule.get('name')}: name one script (`run`) or one module under {PYTHON_RULES} (`python`)")
    return rules


def natives(spec: dict) -> list[str]:
    native = spec.get("native")
    return [native] if isinstance(native, str) else list(native or [])


def events_for(spec: dict, native: str, tool: str) -> list[str]:
    """The canonical events one native call serves: those mapped to `native` whose matcher accepts the tool."""
    found = []
    for event, mapped in spec["events"].items():
        matcher = mapped.get("matcher")
        if native in natives(mapped) and (not matcher or re.fullmatch(matcher, tool or "")):
            found.append(event)
    return found


def deny_rules(spec: dict, mode: str | None) -> bool:
    """Whether a deny rule holds in this mode: the demoted rules run in the dispatcher where it does not."""
    modes = spec["deny"]["modes"]
    return bool(modes.get(mode or "", modes["*"]))


def registrations(harness: str, hooks: Path) -> list[dict]:
    """One registration per native event (and matcher): the rules it serves, its fail mode and timeout.

    A registration fails closed when any of its rules does; its timeout covers the slowest canonical event it serves,
    whose rules run one after another, plus 5 s, so `elcap hook` answers before the harness stops it.
    """
    spec, rules = manifest(harness), contract(hooks)["rules"]
    found: dict[str, dict] = {}
    for event, mapped in spec["events"].items():
        served = [rule for rule in rules if rule["event"] == event]
        if not served:
            continue
        for native in natives(mapped):
            entry = found.setdefault(native, {"event": native, "matchers": [], "rules": [], "closed": False, "timeout": 0})
            entry["matchers"].append(mapped.get("matcher"))
            entry["rules"] += [rule["name"] for rule in served]
            entry["closed"] = entry["closed"] or any(rule["fail"] == "closed" for rule in served)
            entry["timeout"] = max(entry["timeout"], sum(rule["timeout"] for rule in served))
    for entry in found.values():
        matchers = entry.pop("matchers")
        entry["matcher"] = None if None in matchers else "|".join(dict.fromkeys("|".join(matchers).split("|")))
        entry["command"], entry["timeout"] = f"{ENTRY} {harness} {entry['event']}", entry["timeout"] + 5
    return list(found.values())


def enabled(home: Path, answer: bool | None = None) -> bool:
    """Whether the add-ons install: `answer`, else what the install manifest records (`addon`, or the `addons` list of
    an earlier install)."""
    if answer is not None:
        return answer
    recorded = read_object(RuntimePaths.default(home).install_manifest)
    legacy = recorded.get("addons")
    return bool(recorded.get("addon", isinstance(legacy, list) and LEGACY_ADDON in legacy))


def addon_answer(argv: list[str]) -> tuple[bool | None, list[str]]:
    """The user's answer in `argv` (`--addon` yes, `--no-addon` no, None when install asked nobody), and the rest."""
    given = [word == "--addon" for word in argv if word in ("--addon", "--no-addon")]
    return given[-1] if given else None, [word for word in argv if word not in ("--addon", "--no-addon")]


def addon_items(addon: Path) -> list[str]:
    """What `addon` would install, by name (`voice`, `owner`): none when it is missing or empty."""
    found = [path for pattern in ADDON_CONTENT for path in sorted(addon.glob(pattern))]
    return [path.parent.name if path.name == "SKILL.md" else path.stem for path in found]


def addon_dirs(checkout: Path, on: bool, addon: Path | None = None) -> list[Path]:
    """The add-on directory when `on`, by default the checkout's ADDON; ValueError when it holds `PROTECTED_RULE`, which
    would replace core's hard constraints."""
    path = addon or checkout / ADDON
    if on and (path / PROTECTED_RULE).exists():
        raise ValueError(f"an add-on may not replace {PROTECTED_RULE}: {path / PROTECTED_RULE}")
    return [path] if on else []


def layered(checkout: Path, addons: Sequence[Path], pattern: str) -> list[Path]:
    """Each file matching `pattern` in the checkout and each add-on, sorted by its path inside them; an add-on's file
    replaces a core one (or an earlier add-on's) of the same path."""
    found = {str(path.relative_to(base)): path for base in (checkout, *addons) for path in base.glob(pattern)}
    return [found[key] for key in sorted(found)]


def rules(checkout: Path, addons: Sequence[Path] = ()) -> list[Path]:
    return layered(checkout, addons, "rules/*.mdc")


def always_on(checkout: Path, addons: Sequence[Path] = ()) -> list[str]:
    """The rule stems every session loads (`alwaysApply: true`): `PROTECTED_RULE` first, since it holds the precedence
    and the hard constraints, then the rest sorted."""
    on = [path.stem for path in rules(checkout, addons) if re.search(r"^alwaysApply:[ \t]*true[ \t]*$", path.read_text(encoding="utf-8"), re.M)]
    return sorted(on, key=lambda stem: (stem != Path(PROTECTED_RULE).stem, stem))


def questionnaire_context(harness: str) -> str:
    """The question guidance with `harness`'s native tool and availability, delivered at session start."""
    path = HERE / f"{harness}.json"
    questionnaire = manifest(harness).get("questionnaire")
    value = questionnaire.get("value") if isinstance(questionnaire, dict) else None
    if not isinstance(value, dict):
        raise ValueError(f"{path}: `questionnaire.value` must declare a tool and its availability")
    tool, availability = value.get("tool"), value.get("availability")
    if not isinstance(tool, str) or not tool or not isinstance(availability, str) or not availability:
        raise ValueError(f"{path}: `questionnaire.value` needs non-empty `tool` and `availability`")
    return fill(__name__, "questionnaire.md", tool=tool, availability=availability)


def skills(checkout: Path, addons: Sequence[Path] = ()) -> list[Path]:
    return [path.parent for path in layered(checkout, addons, "skills/*/SKILL.md")]


def agents(checkout: Path, addons: Sequence[Path] = ()) -> list[Path]:
    return layered(checkout, addons, "agents/*.md")


def access(agent: Path) -> str:
    """The agent's frontmatter `access:` class: `readonly` or `probe`."""
    from lib.markdown import frontmatter

    return str((frontmatter(agent.read_text(encoding="utf-8"))[0] or {}).get("access"))


def read_object(path: Path) -> dict:
    """A JSON object file, or {} when it is absent, unreadable or not an object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def names_in(entry: object, key: str) -> set[str]:
    """The names under `key`: the keys of an object (`mcpServers`) or the strings of a list (the approval lists)."""
    value = entry.get(key) if isinstance(entry, dict) else None
    if isinstance(value, dict):
        return set(value)
    return {name for name in value if isinstance(name, str)} if isinstance(value, list) else set()


def elcap_servers(home: Path, harness: str) -> str:
    """The `servers` entry `harness`'s adapter renders: el-capitan's two MCP servers, each `elcap mcp <server>`
    with the installed revision in its env, so an install of new code changes the entry and the harness restarts the
    server, and the harness id, so a dispatch records which harness's subagent_stop saves its reply."""
    paths = RuntimePaths.default(home)
    command = str(paths.bin / "elcap")
    try:
        venv = json.loads(paths.install_manifest.read_text(encoding="utf-8")).get("venv") or {}
    except (OSError, ValueError, AttributeError):
        venv = {}
    env = {REVISION_ENV: str(venv.get("revision") or ""), HARNESS_ENV: harness}
    return json.dumps({name: {"command": command, "args": ["mcp", name], "env": env} for name in ELCAP_SERVERS})


def placeholder_line(text: str) -> re.Match | None:
    """The frontmatter `tools:` line when it ends with the placeholder comment; the placeholder in prose is not one."""
    block = FRONTMATTER.match(text)
    found = TOOLS_LINE.search(text, block.start(1), block.end(1)) if block and block.group(1) else None
    return found if found and PLACEHOLDER_COMMENT.search(found.group(0)) else None


def render_agent(text: str, servers: list[str]) -> str:
    """The agent with its placeholder comment replaced by one `, mcp__<server>__*` per server (or removed)."""
    found = placeholder_line(text)
    if not found:
        return text
    line = PLACEHOLDER_COMMENT.sub("".join(f", mcp__{name}__*" for name in servers), found.group(0))
    return text[: found.start()] + line + text[found.end() :]


def with_skills(text: str, checkout: Path, addons: Sequence[Path] = ()) -> str:
    """The agent with the body of each skill its `skills:` lists appended (an add-on's when it replaces core's), for a
    harness that preloads none."""
    names = (frontmatter(text)[0] or {}).get("skills") or []
    found: dict[str, Path] = {skill.name: skill for skill in skills(checkout, addons)} if names else {}
    bodies = [skill_body((found.get(name) or checkout / "skills" / name) / "SKILL.md") for name in names]
    return text.rstrip() + "".join(f"\n\n{body}" for body in bodies) + "\n" if bodies else text


def agent_entries(checkout: Path, home: Path, directory: str, preloads: bool = True, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """Each dispatched agent under `directory` (relative to HOME): a link, or a file rendered with the MCP servers when
    its `tools:` line carries the placeholder and, unless the harness `preloads` skills, its skills' bodies; the
    contracts the review tools append are linked beside it, from the neutral home (REFERENCES)."""
    from harness.runtime import mcp_roles  # deferred: mcp_roles imports this module

    servers = ["elcap", *mcp_roles.mcp_server_names(home)[0]]
    found: dict[str, tuple[str, str]] = {}
    for agent in agents(checkout, addons):
        text = agent.read_text(encoding="utf-8")
        rendered = render_agent(text if preloads else with_skills(text, checkout, addons), servers)
        found[f"{directory}/{agent.name}"] = ("file", rendered) if rendered != text else ("link", str(agent))
    if (checkout / "agents" / "references").is_dir():
        found[f"{directory}/references"] = ("link", str(home / REFERENCES))
    return found


def skill_links(checkout: Path, home: Path, directory: str, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """One link per skill under `directory` (relative to HOME), into the neutral home (SKILLS)."""
    return {f"{directory}/{skill.name}": ("link", str(home / SKILLS / skill.name)) for skill in skills(checkout, addons)}


def shared(checkout: Path, addons: Sequence[Path] = ()) -> dict[str, tuple[str, str]]:
    """What every harness reads: the hook rules and their contract, copied into ~/.agent/hooks so they change only at
    install, with the registrations, and the always-on rules' bodies (ALWAYS_ON); the neutral home each adapter links
    from: the skills (SKILLS) and the review contracts (REFERENCES), links into the checkout or an enabled add-on."""
    hooks, references = hooks_dir(checkout), checkout / "agents" / "references"
    found = {
        f".agent/hooks/{path.relative_to(hooks)}": ("file", path.read_text(encoding="utf-8"))
        for path in sorted(hooks.rglob("*"))
        if path.is_file() and "fixtures" not in path.relative_to(hooks).parts and "__pycache__" not in path.parts
    }
    # The shell guard's open launchers beside it: the copy needs no checkout.
    catalog = json.loads((checkout / "src" / "tools.json").read_text(encoding="utf-8"))["tools"]
    found[".agent/hooks/lib/agent-shell.txt"] = ("file", "".join(f"{entry['name']}\n" for entry in catalog if entry.get("agent_shell")))
    # Each body names its file, so a prompt citing `core.mdc "Recall memory first"` finds the section.
    paths = {path.stem: path for path in rules(checkout, addons)}
    texts = {stem: paths[stem].read_text(encoding="utf-8") for stem in always_on(checkout, addons)}
    bodies = [f"<!-- {stem}.mdc -->\n" + FRONTMATTER.sub("", text, count=1).strip() for stem, text in texts.items()]
    found[ALWAYS_ON] = ("file", "\n\n".join(bodies) + "\n")
    if references.is_dir():
        found[REFERENCES] = ("link", str(references))
    found.update({f"{SKILLS}/{skill.name}": ("link", str(skill)) for skill in skills(checkout, addons)})
    return found


def subagents_dirs(parent: object) -> list[Path]:
    """`subagents/` beside a conversation transcript, whether it is `<conv>/<conv>.jsonl` or `<conv>.jsonl`."""
    if not isinstance(parent, str) or not parent.strip():
        return []
    path = Path(parent)
    return list(dict.fromkeys([path.parent / "subagents", path.parent / path.stem / "subagents"]))


def transcript_places(own: object, parents: list[object], ids: list[str], conversations: list[object], projects: Path) -> tuple[list[str], list[str]]:
    """The named transcript candidates in order, and the `subagents/` folders a nonce scan may search: `own`, then
    `<id>.jsonl` in each folder beside a parent transcript or under `projects/*/agent-transcripts/<conversation>`."""
    named = [Path(own)] if isinstance(own, str) and own.strip() else []
    folders: list[Path] = [folder for parent in parents for folder in subagents_dirs(parent)]
    for conversation in conversations:
        if isinstance(conversation, str) and conversation.strip() and "/" not in conversation:
            folders.extend(projects.glob(f"*/agent-transcripts/{conversation}/subagents"))
    folders = list(dict.fromkeys(folders))
    named.extend(folder / f"{name}.jsonl" for folder in folders for name in ids)
    return [str(path) for path in dict.fromkeys(named)], [str(folder) for folder in folders]


def dispatch_review(transcripts: list[str]) -> str:
    """The review directory a subagent's own dispatch marker names, in the raw first user line of the first readable
    candidate transcript; "" when that line carries no marker or no candidate is readable."""
    line = next((found for name in transcripts if (found := first_user_line(Path(name))) is not None), "")
    marker = MARKER_ANYWHERE.search(line)
    return marker.group(1) if marker else ""


def count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def text(value: object) -> str:
    return value if isinstance(value, str) else ""
