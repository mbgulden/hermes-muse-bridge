"""skill-index — Level-1 skill index injection for every worker run.

A Hermes plugin. Registers a ``pre_llm_call`` hook (the same hook contract
``agent-checkpoint`` uses: a callback returning ``{"context": text}`` has the
text appended to the current turn's user message, prompt-cache-safe, never
the system prompt). On the first turn of a run it injects the Level-1 skill
index — frontmatter ``name`` + ``description`` for every installed skill —
so skill invocation no longer depends on the brief naming a skill.

Design constraints (epic E5.1, fleet durability program):

* **Additive only.** The index never replaces named-skill loading; a skill
  named in the brief / task ``skills`` field loads exactly as before. This
  plugin touches no dispatch cap, claim loop, or gateway code.
* **Fail-open everywhere.** Any error (missing roots, unreadable files,
  malformed frontmatter) injects nothing and never breaks a turn.
* **Once per run.** Latched per session; a fresh ``is_first_turn`` re-arms.
* **Stdlib only.** Frontmatter is parsed with a small tolerant parser (no
  YAML dependency): plain, quoted, and folded (``>`` / ``|``) scalars.
* **Bounded.** ``SKILL_INDEX_MAX_SKILLS`` / ``SKILL_INDEX_MAX_CHARS`` cap the
  injected block (defaults: all skills, 24000 chars) with an explicit
  truncation note — the epic's ~12-similar-skills caution is a curation
  question for the operator, so the cap is configurable, not hard-coded.

Configuration (environment, read at hook time):

* ``SKILL_INDEX_ENABLED`` — ``0``/``off``/``false`` disables injection.
* ``SKILL_INDEX_ROOTS`` — ``os.pathsep``-separated skill roots to scan.
  Default: ``$HERMES_HOME/skills``.
* ``SKILL_INDEX_MAX_SKILLS`` — max skills listed (0/unset = all).
* ``SKILL_INDEX_MAX_CHARS`` — max injected characters (default 24000).

The builder is also a CLI for inspection / sample output::

    python3 plugins/skill-index/__init__.py [--root PATH ...] [--max-skills N]

Loader contract: the package exposes ``register(ctx)``;
``ctx.register_hook("pre_llm_call", on_pre_llm_call)`` wires the callback.
The manifest (plugin.yaml) declares ``provides_hooks``.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import threading
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence

logger = logging.getLogger(__name__)

DEFAULT_MAX_CHARS = 24000
_HEADER = (
    "## Level-1 skill index (auto-injected, {count} skills)\n"
    "Installed skills available to this run, by name and description. "
    "When a skill below matches the work, load its SKILL.md body before "
    "starting that part of the task. This index is additive: skills named "
    "in the brief load as usual.\n"
)


@dataclass(frozen=True)
class SkillEntry:
    name: str
    description: str
    path: str  # path to the SKILL.md the entry came from


# ---------------------------------------------------------------------------
# Frontmatter parsing (tolerant, stdlib only)
# ---------------------------------------------------------------------------

def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        inner = value[1:-1]
        if value[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        else:
            inner = inner.replace("''", "'")
        return inner.strip()
    return value


def parse_frontmatter(text: str) -> Dict[str, str]:
    """Extract top-level scalar fields from a leading ``---`` block.

    Handles plain scalars, single/double-quoted scalars, folded/literal
    block scalars (``>``, ``>-``, ``|``, ``|-``) and indented continuation
    lines. Nested mappings/lists are skipped. Returns {} when there is no
    frontmatter block.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: Dict[str, str] = {}
    i = 1
    while i < len(lines):
        line = lines[i]
        if line.strip() in ("---", "..."):
            break
        match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not match:
            i += 1
            continue
        key, raw = match.group(1), match.group(2).strip()
        if raw in (">", ">-", ">+", "|", "|-", "|+"):
            block: List[str] = []
            i += 1
            while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                if lines[i].strip() == "---":
                    break
                block.append(lines[i].strip())
                i += 1
            joiner = " " if raw.startswith(">") else "\n"
            fields[key] = joiner.join(part for part in block if part).strip()
            continue
        if raw:
            # Indented continuation lines belong to this scalar.
            parts = [raw]
            i += 1
            while i < len(lines) and lines[i].startswith((" ", "\t")) and lines[i].strip():
                if re.match(r"^\s+-\s", lines[i]):  # a list under the key
                    break
                parts.append(lines[i].strip())
                i += 1
            fields[key] = _unquote(" ".join(parts))
            continue
        i += 1  # key with a nested mapping/list value: skip
    return fields


# ---------------------------------------------------------------------------
# Index building
# ---------------------------------------------------------------------------

def discover_skill_files(roots: Iterable[str]) -> List[str]:
    """All SKILL.md paths under the roots, sorted for determinism."""
    found: List[str] = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            if "SKILL.md" in filenames:
                found.append(os.path.join(dirpath, "SKILL.md"))
    return sorted(found)


def build_index(roots: Iterable[str]) -> List[SkillEntry]:
    """Level-1 entries for every installed skill under ``roots``.

    Skills without a frontmatter ``name`` are skipped; duplicate names keep
    the first occurrence in sorted path order. Sorted by name.
    """
    entries: Dict[str, SkillEntry] = {}
    for path in discover_skill_files(roots):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                fields = parse_frontmatter(fh.read(65536))
        except OSError:
            continue
        name = (fields.get("name") or "").strip()
        if not name or name in entries:
            continue
        description = " ".join((fields.get("description") or "").split())
        entries[name] = SkillEntry(name=name, description=description, path=path)
    return [entries[name] for name in sorted(entries)]


def render_index(
    entries: Sequence[SkillEntry],
    max_skills: int = 0,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """Render the injectable Level-1 block (empty string when no skills)."""
    if not entries:
        return ""
    listed = list(entries[:max_skills]) if max_skills > 0 else list(entries)
    lines = [_HEADER.format(count=len(listed))]
    for entry in listed:
        line = f"- {entry.name}: {entry.description}" if entry.description else f"- {entry.name}"
        lines.append(line)
    omitted = len(entries) - len(listed)
    if omitted > 0:
        lines.append(f"- …and {omitted} more skills not listed (SKILL_INDEX_MAX_SKILLS cap).")
    text = "\n".join(lines)
    if max_chars > 0 and len(text) > max_chars:
        note = "\n- …index truncated (SKILL_INDEX_MAX_CHARS cap)."
        text = text[: max(0, max_chars - len(note))].rstrip() + note
    return text


def default_roots() -> List[str]:
    raw = os.environ.get("SKILL_INDEX_ROOTS", "")
    if raw.strip():
        return [part for part in raw.split(os.pathsep) if part.strip()]
    home = os.environ.get("HERMES_HOME", "")
    return [os.path.join(home, "skills")] if home else []


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def build_injection() -> str:
    """The full index block for this process's configuration ('' if none)."""
    entries = build_index(default_roots())
    return render_index(
        entries,
        max_skills=_env_int("SKILL_INDEX_MAX_SKILLS", 0),
        max_chars=_env_int("SKILL_INDEX_MAX_CHARS", DEFAULT_MAX_CHARS),
    )


# ---------------------------------------------------------------------------
# Hook
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_SEEN: set = set()


def _enabled() -> bool:
    return os.environ.get("SKILL_INDEX_ENABLED", "1").strip().lower() not in (
        "0", "off", "false", "no",
    )


def on_pre_llm_call(
    session_id: str = "",
    task_id: str = "",
    is_first_turn: bool = False,
    **_kw: Any,
) -> Optional[Dict[str, str]]:
    """``pre_llm_call`` entry point. Fail-open: returns None on any error.

    Injects the Level-1 index once per run (first turn seen for the
    session; a new ``is_first_turn`` re-arms for the next conversation).
    """
    try:
        if not _enabled():
            return None
        key = session_id or task_id or "default"
        with _LOCK:
            if key in _SEEN and not is_first_turn:
                return None
            _SEEN.add(key)
        text = build_injection()
        if not text:
            return None
        logger.info("skill-index: injected Level-1 index (%d chars) for %s",
                    len(text), key)
        return {"context": text}
    except Exception as exc:  # fail-open, always
        logger.warning("skill-index: hook failed (%s); injecting nothing", exc)
        return None


def register(ctx: Any) -> None:
    ctx.register_hook("pre_llm_call", on_pre_llm_call)


# ---------------------------------------------------------------------------
# CLI (inspection / sample output)
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build and print the Level-1 skill index.")
    parser.add_argument("--root", action="append", default=[],
                        help="skill root to scan (repeatable; default: "
                             "$SKILL_INDEX_ROOTS or $HERMES_HOME/skills)")
    parser.add_argument("--max-skills", type=int, default=0,
                        help="list at most N skills (0 = all)")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                        help="cap the rendered block at N chars")
    args = parser.parse_args(argv)
    roots = args.root or default_roots()
    entries = build_index(roots)
    print(render_index(entries, max_skills=args.max_skills,
                       max_chars=args.max_chars))
    print(f"# {len(entries)} skills indexed from {len(roots)} root(s): "
          + ", ".join(roots), file=sys.stderr)
    return 0 if entries else 1


if __name__ == "__main__":
    raise SystemExit(main())
