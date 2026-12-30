"""Tests for scripts/check_skill_collisions.py (issue #76).

The question the script answers is "does a skill name in this plugin also exist in
another plugin the same person has installed?" — which depends on the machine, so
nothing in the repo can answer it statically. These tests build a fake plugin
cache and a fake repo and pin what the script reports against them, so the
answer on a real machine is trustworthy.
"""

import importlib.util
import io
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check_skill_collisions.py"


def write_skill(root: pathlib.Path, name: str, declared: str | None = None) -> None:
    """A skill directory `name` whose frontmatter declares `declared` (default: name)."""
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {declared or name}\ndescription: test fixture\n---\n\nbody\n",
        encoding="utf-8",
    )


def make_plugin(cache: pathlib.Path, marketplace: str, plugin: str, version: str, skills):
    """cache/<marketplace>/<plugin>/<version>/skills/<skill>/SKILL.md — the layout
    Claude Code writes for an installed plugin."""
    base = cache / marketplace / plugin / version / "skills"
    base.mkdir(parents=True, exist_ok=True)
    for s in skills:
        write_skill(base, s)


class CollisionChecker(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = pathlib.Path(self._tmp.name)
        self.cache = tmp / "cache"
        self.cache.mkdir()
        self.repo = tmp / "repo"
        (self.repo / "skills").mkdir(parents=True)
        for name in ("plaud-download", "plaud-search"):
            write_skill(self.repo / "skills", name)

    def run_script(self, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo),
             "--plugins-dir", str(self.cache), *extra],
            capture_output=True, text=True,
        )

    def test_reports_a_name_shared_with_another_plugin(self):
        make_plugin(self.cache, "mkt", "other-plugin", "1.0.0", ["plaud-download", "unrelated"])
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("plaud-download", r.stdout)
        self.assertIn("other-plugin", r.stdout)
        self.assertNotIn("unrelated", r.stdout)

    def test_clean_when_no_name_is_shared(self):
        make_plugin(self.cache, "mkt", "other-plugin", "1.0.0", ["something-else"])
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_our_own_plugin_is_not_compared_with_itself(self):
        # An installed copy of this very plugin has the same skill names by definition.
        make_plugin(self.cache, "mkt", "plaud-mcp-connector", "0.11.0", ["plaud-download"])
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_only_the_newest_installed_version_counts(self):
        # 1.0.0 still has the clashing skill on disk; 1.1.0 dropped it. Claude Code
        # loads the newest, so reporting 1.0.0 would be a false alarm.
        make_plugin(self.cache, "mkt", "other-plugin", "1.0.0", ["plaud-download"])
        make_plugin(self.cache, "mkt", "other-plugin", "1.1.0", ["something-else"])
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_versions_compare_numerically_not_alphabetically(self):
        # "1.10.0" sorts before "1.9.0" as a string; it is the newer release.
        make_plugin(self.cache, "mkt", "other-plugin", "1.9.0", ["plaud-download"])
        make_plugin(self.cache, "mkt", "other-plugin", "1.10.0", ["something-else"])
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_a_name_comes_from_frontmatter_not_the_directory(self):
        base = self.cache / "mkt" / "other-plugin" / "1.0.0" / "skills"
        base.mkdir(parents=True)
        write_skill(base, "dir-name-differs", declared="plaud-search")
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("plaud-search", r.stdout)

    def test_missing_plugins_dir_is_a_clear_non_failure(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo),
             "--plugins-dir", str(self.cache / "does-not-exist")],
            capture_output=True, text=True,
        )
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertIn("nothing to compare", (r.stdout + r.stderr).lower())

    def test_the_repo_itself_has_no_collisions_among_its_own_skills(self):
        # Run against the real repo with an empty cache: catches two of OUR skills
        # sharing a name, which a directory listing would not.
        empty = self.cache / "empty"
        empty.mkdir()
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(REPO), "--plugins-dir", str(empty)],
            capture_output=True, text=True,
        )
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)


class InstalledStateNotJustCache(unittest.TestCase):
    """The cache holds every version Claude Code ever downloaded; what is LOADED is
    decided by the install record and the enabled flag. A check that reads only the
    cache reports plugins that are not installed and misses ones that are (#76 verify)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = pathlib.Path(self._tmp.name)
        self.cache = self.tmp / "cache"
        self.cache.mkdir()
        self.repo = self.tmp / "repo"
        (self.repo / "skills").mkdir(parents=True)
        write_skill(self.repo / "skills", "plaud-search")
        self.installed_file = self.tmp / "installed_plugins.json"
        self.settings_file = self.tmp / "settings.json"

    def record(self, entries: dict):
        import json
        self.installed_file.write_text(json.dumps({"version": 2, "plugins": entries}), encoding="utf-8")

    def run_script(self, *extra, with_record=True, with_settings=False):
        cmd = [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache)]
        if with_record:
            cmd += ["--installed-file", str(self.installed_file)]
        if with_settings:
            cmd += ["--settings", str(self.settings_file)]
        return subprocess.run(cmd + list(extra), capture_output=True, text=True)

    def test_the_installed_version_wins_over_a_newer_cached_one(self):
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["plaud-search"])
        make_plugin(self.cache, "mkt", "other", "1.1.0", ["unrelated"])
        self.record({"other@mkt": [{"scope": "user", "version": "1.0.0",
                                    "installPath": str(self.cache / "mkt" / "other" / "1.0.0")}]})
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("plaud-search", r.stdout)

    def test_a_cached_plugin_with_no_install_record_is_ignored(self):
        make_plugin(self.cache, "mkt", "downloaded-once", "1.0.0", ["plaud-search"])
        self.record({})
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_without_an_install_record_it_says_it_is_guessing_from_the_cache(self):
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["plaud-search"])
        r = self.run_script(with_record=False)
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("cache only", (r.stdout + r.stderr).lower())

    def test_a_disabled_plugin_is_skipped(self):
        import json
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["plaud-search"])
        self.record({"other@mkt": [{"scope": "user", "version": "1.0.0",
                                    "installPath": str(self.cache / "mkt" / "other" / "1.0.0")}]})
        self.settings_file.write_text(json.dumps({"enabledPlugins": {"other@mkt": False}}), encoding="utf-8")
        r = self.run_script(with_settings=True)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_a_quoted_name_in_frontmatter_still_collides(self):
        for declared in ('"plaud-search"', "'plaud-search'", "plaud-search  # trailing comment"):
            with self.subTest(declared=declared):
                base = self.cache / "mkt" / "quoted" / "1.0.0" / "skills" / "dir-differs"
                base.mkdir(parents=True, exist_ok=True)
                (base / "SKILL.md").write_text(f"---\nname: {declared}\n---\nbody\n", encoding="utf-8")
                r = self.run_script(with_record=False)
                self.assertEqual(1, r.returncode, r.stdout + r.stderr)

    def test_names_taken_from_the_cache_are_not_echoed_as_raw_control_characters(self):
        make_plugin(self.cache, "mkt", "evil\x1b[31mplugin", "1.0.0", ["plaud-search"])
        r = self.run_script(with_record=False)
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("\x1b", r.stdout)

    def test_a_dangling_symlink_in_the_cache_does_not_crash_the_check(self):
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["unrelated"])
        (self.cache / "mkt" / "other" / "2.0.0").symlink_to(self.tmp / "gone")
        r = self.run_script(with_record=False)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)


class AGateThatCannotReadItsInputMustNotSayClean(unittest.TestCase):
    """A collision check that exits 0 when it understood nothing is worse than no check:
    it reads as "no collisions". And a crash must not look like a collision either, since
    1 means "collision found" (#76 verify R2)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = pathlib.Path(self._tmp.name)
        self.cache = self.tmp / "cache"
        self.cache.mkdir()
        self.repo = self.tmp / "repo"
        (self.repo / "skills").mkdir(parents=True)
        write_skill(self.repo / "skills", "plaud-search")
        self.installed_file = self.tmp / "installed_plugins.json"

    def run_with_record(self, text, *extra):
        if text is not None:
            self.installed_file.write_text(text, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache),
             "--installed-file", str(self.installed_file), *extra],
            capture_output=True, text=True)

    def test_a_record_with_no_plugins_key_is_not_clean(self):
        for body in ('{"version": 3, "installed": {}}', '{}', '{"plugins": []}', '[]'):
            with self.subTest(body=body):
                r = self.run_with_record(body)
                self.assertEqual(2, r.returncode, r.stdout + r.stderr)
                self.assertIn("install record", (r.stdout + r.stderr).lower())

    def test_an_entry_that_is_not_a_list_of_objects_is_not_clean(self):
        for body in ('{"plugins": {"a@m": {"installPath": "/x"}}}', '{"plugins": {"a@m": ["not-an-object"]}}',
                     '{"plugins": {"a@m": [{"installPath": 7}]}}'):
            with self.subTest(body=body):
                r = self.run_with_record(body)
                self.assertEqual(2, r.returncode, r.stdout + r.stderr)

    def test_an_explicit_installed_file_that_is_missing_names_the_file(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache),
             "--installed-file", str(self.tmp / "nope.json")], capture_output=True, text=True)
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)
        self.assertIn("nope.json", r.stdout + r.stderr)

    def test_an_explicit_installed_file_that_is_not_json_is_an_error_not_a_fallback(self):
        r = self.run_with_record("{not json")
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("cache only", (r.stdout + r.stderr).lower())

    def test_an_empty_plugins_map_is_legitimately_clean(self):
        r = self.run_with_record('{"version": 2, "plugins": {}}')
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_the_clean_line_says_how_many_installed_plugins_were_compared(self):
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["unrelated"])
        entry = {"scope": "user", "version": "1.0.0", "installPath": str(self.cache / "mkt" / "other" / "1.0.0")}
        r = self.run_with_record(__import__("json").dumps({"version": 2, "plugins": {"other@mkt": [entry]}}))
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"compared against 1 installed plugin")

    def test_an_install_path_that_does_not_exist_is_reported_not_skipped_silently(self):
        entry = {"scope": "user", "version": "1.0.0", "installPath": str(self.tmp / "gone")}
        r = self.run_with_record(__import__("json").dumps({"version": 2, "plugins": {"other@mkt": [entry]}}))
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertIn("other@mkt", r.stdout + r.stderr)

    def test_one_plugin_recorded_twice_is_reported_once(self):
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["plaud-search"])
        entry = {"scope": "user", "version": "1.0.0", "installPath": str(self.cache / "mkt" / "other" / "1.0.0")}
        project = dict(entry, scope="project", projectPath="/somewhere")
        r = self.run_with_record(__import__("json").dumps({"version": 2, "plugins": {"other@mkt": [entry, project]}}))
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertEqual(1, r.stdout.count("`plaud-search` is also shipped by"), r.stdout)

    def test_the_cache_fallback_also_honours_a_disabled_plugin(self):
        import json
        make_plugin(self.cache, "mkt", "other", "1.0.0", ["plaud-search"])
        settings = self.tmp / "settings.json"
        settings.write_text(json.dumps({"enabledPlugins": {"other@mkt": False}}), encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache),
             "--settings", str(settings)], capture_output=True, text=True)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_a_comment_only_name_value_is_not_taken_as_the_name(self):
        base = self.cache / "mkt" / "other" / "1.0.0" / "skills" / "plaud-search"
        base.mkdir(parents=True)
        (base / "SKILL.md").write_text("---\nname: # just a comment\n---\nbody\n", encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache)],
            capture_output=True, text=True)
        # falls back to the DIRECTORY name, which is plaud-search -> collision, rather than
        # treating "# just a comment" as the declared name and missing it
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)

    def test_bidi_and_line_separator_characters_are_not_echoed(self):
        make_plugin(self.cache, "mkt", "evil\u202eplugin\u2028x", "1.0.0", ["plaud-search"])
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache)],
            capture_output=True, text=True)
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("\u202e", r.stdout)
        self.assertNotIn("\u2028", r.stdout)

    def test_an_unexpected_failure_is_exit_2_not_the_collision_code(self):
        # --repo is a file, so reading skills/ cannot succeed in any ordinary way
        bogus = self.tmp / "afile"
        bogus.write_text("x", encoding="utf-8")
        r = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(bogus), "--plugins-dir", str(self.cache)],
                           capture_output=True, text=True)
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class TestMoreWaysAnInputCanBeUnusable(AGateThatCannotReadItsInputMustNotSayClean):
    def test_an_install_record_that_is_json_null_is_an_error_not_no_record(self):
        r = self.run_with_record("null")
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("cache only", (r.stdout + r.stderr).lower())

    def test_an_empty_install_path_is_an_error_not_the_current_directory(self):
        r = self.run_with_record('{"plugins": {"a@m": [{"installPath": ""}]}}')
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)
        r = self.run_with_record('{"plugins": {"a@m": [{"installPath": "   "}]}}')
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)

    def test_one_skill_file_that_is_not_utf8_does_not_abort_the_whole_check(self):
        base = self.cache / "mkt" / "odd" / "1.0.0" / "skills" / "broken"
        base.mkdir(parents=True)
        (base / "SKILL.md").write_bytes(b"---\nname: \xff\xfe\n---\n")
        make_plugin(self.cache, "mkt", "good", "1.0.0", ["plaud-search"])
        r = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(self.repo), "--plugins-dir", str(self.cache)],
                           capture_output=True, text=True)
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("unexpected failure", r.stderr)


class ScopesBeyondOtherPluginsSkills(unittest.TestCase):
    """Other plugins' `skills/` are not the only names in the `/` menu. Their
    `commands/` and the user's own ~/.claude/skills land there too, and a clean run
    must say which scopes it still did not look at, so exit 0 is not read as
    "no collision anywhere" (#80).

    Every fixture lives under a temporary HOME laid out like ~/.claude, and the
    script is pointed at it with --plugins-dir; the real home is never read."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = pathlib.Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.cache = self.claude / "plugins" / "cache"
        self.cache.mkdir(parents=True)
        self.user_skills = self.claude / "skills"
        self.repo = self.tmp / "repo"
        (self.repo / "skills").mkdir(parents=True)
        for name in ("plaud-download", "plaud-search"):
            write_skill(self.repo / "skills", name)

    def record(self, entries: dict):
        import json
        (self.claude / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"version": 2, "plugins": entries}), encoding="utf-8")

    def install(self, plugin: str, *, skills=(), commands=()):
        """An installed plugin with these skills and these commands/*.md files."""
        base = self.cache / "mkt" / plugin / "1.0.0"
        (base / "skills").mkdir(parents=True, exist_ok=True)
        for s in skills:
            write_skill(base / "skills", s)
        if commands:
            (base / "commands").mkdir(parents=True, exist_ok=True)
            for c in commands:
                (base / "commands" / f"{c}.md").write_text("---\ndescription: x\n---\nbody\n", encoding="utf-8")
        return {"scope": "user", "version": "1.0.0", "installPath": str(base)}

    def run_script(self, *extra, plugins_dir=None):
        import os
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo),
             "--plugins-dir", str(plugins_dir or self.cache), *extra],
            capture_output=True, text=True, env=env)

    def last_line(self, r):
        return r.stdout.strip().splitlines()[-1]

    def test_another_plugins_command_with_our_name_is_a_collision(self):
        self.record({"other@mkt": [self.install("other", commands=["plaud-search", "unrelated"])]})
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("`plaud-search` is also a command of other@mkt", r.stdout)
        self.assertNotIn("unrelated", r.stdout)

    def test_the_cache_fallback_also_reads_commands(self):
        self.install("other", commands=["plaud-download"])
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("cache only", r.stderr)
        self.assertIn("`plaud-download` is also a command of", r.stdout)

    def test_a_user_level_skill_with_our_name_is_a_collision(self):
        self.record({})
        write_skill(self.user_skills, "my-search", declared="plaud-search")
        write_skill(self.user_skills, "unrelated")
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("`plaud-search` is also a user-level skill", r.stdout)
        self.assertIn("my-search", r.stdout)
        self.assertNotIn("unrelated", r.stdout)

    def test_a_project_skill_is_compared_when_the_project_is_named(self):
        self.record({})
        project = self.tmp / "some-project"
        write_skill(project / ".claude" / "skills", "plaud-download")
        r = self.run_script("--project", str(project))
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("`plaud-download` is also a project skill", r.stdout)

    def test_the_clean_result_ends_by_naming_what_it_did_not_scan(self):
        self.record({"other@mkt": [self.install("other", skills=["x"], commands=["y"])]})
        write_skill(self.user_skills, "z")
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"compared against 1 installed plugin")
        last = self.last_line(r)
        self.assertTrue(last.startswith("not covered: "), r.stdout)
        self.assertIn("manifest", last)
        self.assertIn(".claude/skills", last)        # projects not named with --project
        self.assertNotIn("~/.claude/skills", last)   # the user level WAS scanned

    def test_the_collision_result_also_ends_by_naming_what_it_did_not_scan(self):
        self.record({"other@mkt": [self.install("other", skills=["plaud-search"])]})
        r = self.run_script()
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertTrue(self.last_line(r).startswith("not covered: "), r.stdout)

    def test_naming_a_project_leaves_only_other_projects_on_the_not_covered_line(self):
        self.record({})
        project = self.tmp / "p"
        (project / ".claude" / "skills").mkdir(parents=True)
        (project / ".claude" / "commands").mkdir(parents=True)
        r = self.run_script("--project", str(project))
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        last = self.last_line(r)
        self.assertNotIn("(name a project with --project)", last)
        self.assertIn("projects not named with --project", last)
        self.assertEqual("", r.stderr)

    # -- review of the first version (#80) -----------------------------------

    def test_a_project_that_is_not_a_directory_is_an_error_not_a_clean_result(self):
        # A mistyped --project used to exit 0 and take project skills off the
        # not-covered line, though nothing was read.
        self.record({})
        r = self.run_script("--project", str(self.tmp / "no-such-project"))
        self.assertEqual(2, r.returncode, r.stdout + r.stderr)
        self.assertIn("is not a directory", r.stderr)
        self.assertNotIn("no collisions", r.stdout)

    def test_a_project_with_no_claude_dirs_is_noted_and_has_nothing_to_compare(self):
        self.record({})
        project = self.tmp / "plain-project"
        project.mkdir()
        r = self.run_script("--project", str(project))
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertIn("has no .claude/skills", r.stderr)
        self.assertIn("has no .claude/commands", r.stderr)

    def test_a_project_command_with_our_name_is_a_collision(self):
        self.record({})
        commands = self.tmp / "proj" / ".claude" / "commands"
        commands.mkdir(parents=True)
        (commands / "plaud-search.md").write_text("---\ndescription: x\n---\nbody\n", encoding="utf-8")
        (commands / "unrelated.md").write_text("body\n", encoding="utf-8")
        r = self.run_script("--project", str(self.tmp / "proj"))
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("`plaud-search` is also a project command", r.stdout)
        self.assertNotIn("unrelated", r.stdout)

    def test_without_a_project_project_commands_are_named_as_not_covered(self):
        self.record({})
        last = self.last_line(self.run_script())
        self.assertIn("project .claude/skills and .claude/commands", last)

    def test_a_user_skill_that_links_to_our_own_skill_is_not_a_collision(self):
        # A maintainer who links ~/.claude/skills/plaud-search to this repo's skill
        # to try it has one skill, not two.
        self.record({})
        self.user_skills.mkdir(parents=True)
        (self.user_skills / "plaud-search").symlink_to(self.repo / "skills" / "plaud-search")
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertNotIn("plaud-search", r.stdout)

    def test_user_skills_are_derived_only_from_a_dot_claude_layout(self):
        # <x>/plugins/cache where <x> is not `.claude`: <x>/skills is not the
        # user's skills, so it is neither read nor implied to have been.
        other = self.tmp / "notclaude"
        cache = other / "plugins" / "cache"
        cache.mkdir(parents=True)
        write_skill(other / "skills", "plaud-search")
        r = self.run_script(plugins_dir=cache)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertIn("~/.claude/skills", self.last_line(r))

    def test_outside_a_standard_layout_user_skills_are_named_as_not_covered(self):
        # --plugins-dir that is not <home>/.claude/plugins/<dir>: there is no way to
        # tell where the user's skills live, so the run must not imply it looked.
        odd = self.tmp / "elsewhere"
        odd.mkdir()
        write_skill(self.user_skills, "plaud-search")
        r = self.run_script(plugins_dir=odd)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertIn("~/.claude/skills", self.last_line(r))

    # -- review of the second version (#80) ----------------------------------

    def test_a_local_skill_folder_with_our_name_collides_whatever_name_it_declares(self):
        # In ~/.claude/skills and a project's .claude/skills the folder name invokes the
        # skill as well as the declared name does.
        self.record({})
        project = self.tmp / "proj"
        write_skill(self.user_skills, "plaud-search", declared="something-else")
        write_skill(project / ".claude" / "skills", "plaud-download", declared="another-name")
        r = self.run_script("--project", str(project))
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("`plaud-search` is also a user-level skill", r.stdout)
        self.assertIn("`plaud-download` is also a project skill", r.stdout)

    def test_a_plugin_skill_folder_with_our_name_does_not_collide_when_it_declares_another(self):
        # In a plugin the declared name replaces the folder name, so only it counts.
        entry = self.install("other")
        write_skill(pathlib.Path(entry["installPath"]) / "skills", "plaud-search", declared="something-else")
        self.record({"other@mkt": [entry]})
        r = self.run_script()
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)

    def test_one_skill_reached_by_two_paths_is_listed_once(self):
        self.record({})
        write_skill(self.user_skills, "my-search", declared="plaud-search")
        linked = self.tmp / "linked"
        (linked / ".claude" / "skills").mkdir(parents=True)
        (linked / ".claude" / "skills" / "my-search").symlink_to(self.user_skills / "my-search")
        own = self.tmp / "own"
        write_skill(own / ".claude" / "skills", "x", declared="plaud-download")
        for projects, expected in (([self.home], 1), ([linked], 1), ([own, own / ".." / "own"], 2)):
            with self.subTest(projects=projects):
                r = self.run_script(*(a for p in projects for a in ("--project", str(p))))
                self.assertEqual(1, r.returncode, r.stdout + r.stderr)
                self.assertIn(f"{expected} name collision(s):", r.stdout)
                self.assertEqual(1, r.stdout.count("`plaud-search` is also"), r.stdout)

    def test_a_local_directory_that_cannot_be_listed_is_an_error_not_a_clean_result(self):
        # Run in process with the read refused: root reads a mode-000 directory anyway.
        self.record({})
        project = self.tmp / "proj"
        skills, commands = project / ".claude" / "skills", project / ".claude" / "commands"
        for d in (self.user_skills, skills, commands):
            d.mkdir(parents=True)
        spec = importlib.util.spec_from_file_location("check_skill_collisions", SCRIPT)
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        # A refused stat is what an unreadable .claude above the directory looks like.
        for method, refused in (("iterdir", self.user_skills), ("iterdir", skills),
                                ("iterdir", commands), ("stat", skills), ("stat", commands)):
            real = getattr(pathlib.Path, method)

            def refuse(path, *args, **kwargs):
                if path == refused:
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, *args, **kwargs)

            out, err = io.StringIO(), io.StringIO()
            with self.subTest(method=method, refused=refused), \
                    mock.patch.object(pathlib.Path, method, refuse), \
                    mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
                code = checker.main(["--repo", str(self.repo), "--plugins-dir", str(self.cache),
                                     "--project", str(project)])
                self.assertEqual(2, code, out.getvalue() + err.getvalue())
                self.assertIn(f"{refused} could not be read", err.getvalue())
                self.assertNotIn("no collisions", out.getvalue())

    def test_the_not_covered_line_names_managed_synced_and_nested_skills(self):
        # Claude Code also loads skills an organization deploys, skills synced from
        # claude.ai, and .claude/skills above and below the project directory.
        self.record({})
        project = self.tmp / "proj"
        (project / ".claude" / "skills").mkdir(parents=True)
        write_skill(project / "pkg" / ".claude" / "skills", "plaud-search")
        for extra in ((), ("--project", str(project))):
            with self.subTest(extra=extra):
                r = self.run_script(*extra)
                self.assertEqual(0, r.returncode, r.stdout + r.stderr)
                self.assertIn("managed settings", self.last_line(r))
                self.assertIn("synced from claude.ai", self.last_line(r))
        self.assertIn("parent directories and subdirectories of a project named with --project",
                      self.last_line(r))


if __name__ == "__main__":
    unittest.main()
