"""Tests for the skill-index plugin (stdlib unittest, no Hermes needed)."""

import importlib.util
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "skill_index", os.path.join(_HERE, "..", "__init__.py"))
si = importlib.util.module_from_spec(_SPEC)
sys.modules["skill_index"] = si
_SPEC.loader.exec_module(si)


def write_skill(root, rel, text):
    path = os.path.join(root, rel, "SKILL.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


class FrontmatterTests(unittest.TestCase):
    def test_plain_and_quoted(self):
        fields = si.parse_frontmatter(
            '---\nname: alpha\ndescription: "Does alpha things. Use when alpha."\n---\n# A\n')
        self.assertEqual(fields["name"], "alpha")
        self.assertEqual(fields["description"], "Does alpha things. Use when alpha.")

    def test_folded_block(self):
        fields = si.parse_frontmatter(
            "---\nname: beta\ndescription: >-\n  Folded line one\n  line two.\n---\n")
        self.assertEqual(fields["description"], "Folded line one line two.")

    def test_continuation_and_nested_list_skipped(self):
        fields = si.parse_frontmatter(
            "---\nname: gamma\ndescription: first part\n  second part\n"
            "triggers:\n  - one\n  - two\n---\n")
        self.assertEqual(fields["name"], "gamma")
        self.assertEqual(fields["description"], "first part second part")

    def test_no_frontmatter(self):
        self.assertEqual(si.parse_frontmatter("# Just a heading\n"), {})


class BuildIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        write_skill(self.root, "cat/zeta",
                    "---\nname: zeta\ndescription: Last skill.\n---\n")
        write_skill(self.root, "alpha",
                    "---\nname: alpha\ndescription: First skill.\n---\n")
        write_skill(self.root, "dup/alpha",
                    "---\nname: alpha\ndescription: Duplicate, must lose.\n---\n")
        write_skill(self.root, "noname", "---\ndescription: No name here.\n---\n")
        write_skill(self.root, "plain", "# No frontmatter at all\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_builds_sorted_deduped_index(self):
        entries = si.build_index([self.root])
        self.assertEqual([e.name for e in entries], ["alpha", "zeta"])
        self.assertEqual(entries[0].description, "First skill.")

    def test_missing_root_is_empty_not_error(self):
        self.assertEqual(si.build_index([os.path.join(self.root, "nope")]), [])

    def test_render_header_and_caps(self):
        entries = si.build_index([self.root])
        text = si.render_index(entries)
        self.assertIn("Level-1 skill index", text)
        self.assertIn("- alpha: First skill.", text)
        capped = si.render_index(entries, max_skills=1)
        self.assertIn("1 more skills not listed", capped)
        truncated = si.render_index(entries, max_chars=80)
        self.assertLessEqual(len(truncated), 80)
        self.assertIn("truncated", truncated)

    def test_render_empty(self):
        self.assertEqual(si.render_index([]), "")


class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        write_skill(self.tmp.name, "alpha",
                    "---\nname: alpha\ndescription: First skill.\n---\n")
        self._env = dict(os.environ)
        os.environ["SKILL_INDEX_ROOTS"] = self.tmp.name
        os.environ.pop("SKILL_INDEX_ENABLED", None)
        si._SEEN.clear()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        si._SEEN.clear()
        self.tmp.cleanup()

    def test_injects_once_per_run(self):
        first = si.on_pre_llm_call(session_id="s1", is_first_turn=True)
        self.assertIn("Level-1 skill index", first["context"])
        self.assertIn("- alpha: First skill.", first["context"])
        self.assertIsNone(si.on_pre_llm_call(session_id="s1", is_first_turn=False))
        # A new conversation in the same session re-arms.
        again = si.on_pre_llm_call(session_id="s1", is_first_turn=True)
        self.assertIn("Level-1 skill index", again["context"])

    def test_disabled_env(self):
        os.environ["SKILL_INDEX_ENABLED"] = "0"
        self.assertIsNone(si.on_pre_llm_call(session_id="s2", is_first_turn=True))

    def test_fail_open_on_bad_root(self):
        os.environ["SKILL_INDEX_ROOTS"] = "/nonexistent/skill-root"
        self.assertIsNone(si.on_pre_llm_call(session_id="s3", is_first_turn=True))

    def test_register_wires_hook(self):
        wired = {}

        class Ctx:
            def register_hook(self, name, fn):
                wired[name] = fn

        si.register(Ctx())
        self.assertIs(wired["pre_llm_call"], si.on_pre_llm_call)


if __name__ == "__main__":
    unittest.main()
