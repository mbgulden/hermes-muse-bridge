# skill-index

Level-1 skill index injection for Hermes worker runs (epic E5.1, fleet
durability program).

## Why

Skills are not loaded by exhortation in briefs: measured on this fleet, 0 of
300 kanban briefs told the worker to load a skill, even though the same skill
library works in interactive sessions — because there the *harness* injects
Level-1 skill metadata (frontmatter `name` + `description`) into every run's
context automatically. A kanban brief is not a harness. This plugin is the
harness half: the runner injects the index into every worker run, by
construction, whether or not the brief names a skill.

## What it does

A Hermes plugin registering one `pre_llm_call` hook (the same contract
`agent-checkpoint` uses: returning `{"context": text}` appends the text to
the current turn's user message, prompt-cache-safe, never the system
prompt). On the first turn of a run it injects:

```
## Level-1 skill index (auto-injected, N skills)
Installed skills available to this run, by name and description. When a
skill below matches the work, load its SKILL.md body before starting that
part of the task. This index is additive: skills named in the brief load
as usual.
- skill-name: description from frontmatter
- …
```

- **Additive only.** Named-skill loading (brief / task `skills` field) is
  untouched. No dispatch-cap, claim-loop, or gateway code is modified.
- **Fail-open.** Any error injects nothing; a turn never breaks.
- **Once per run**, latched per session; a fresh first turn re-arms.
- **Stdlib only** — tolerant frontmatter parser (plain / quoted / folded).
- **Bounded** by `SKILL_INDEX_MAX_SKILLS` / `SKILL_INDEX_MAX_CHARS`, with an
  explicit truncation note. The ~12-similar-skills mis-invocation ceiling is
  an operator curation call, so the cap is configuration, not hard-coded.

## Install

Copy this directory into a profile's `plugins/` directory and add
`skill-index` to `plugins.enabled` in that profile's `config.yaml` (the same
way `agent-checkpoint` is installed).

## Configuration (environment)

| Variable | Default | Meaning |
|---|---|---|
| `SKILL_INDEX_ENABLED` | `1` | `0`/`off`/`false` disables injection |
| `SKILL_INDEX_ROOTS` | `$HERMES_HOME/skills` | `os.pathsep`-separated skill roots to scan (recursive `SKILL.md`) |
| `SKILL_INDEX_MAX_SKILLS` | `0` (all) | list at most N skills |
| `SKILL_INDEX_MAX_CHARS` | `24000` | cap the injected block |

## Inspect / sample output

```sh
python3 plugins/skill-index/__init__.py --root ~/.hermes/profiles/ned/skills
```

## Tests

```sh
python3 -m pytest plugins/skill-index/tests/ -q
# or: python3 -m unittest discover -s plugins/skill-index/tests
```
