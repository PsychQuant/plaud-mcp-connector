"""Keep skill names consistent between the directory, the frontmatter, and the docs.

Renaming a skill touches four places that have no mechanical link to each other:
the directory under skills/, the `name:` field inside its SKILL.md, and every
mention in README.md and docs/. Miss one and nothing breaks loudly — the skill
still loads, the tests still pass, and the docs quietly point at a name that no
longer exists. A reader follows the doc, finds nothing, and concludes the feature
was never built.

That is exactly what happened when plaud-audit became plaud-repo-audit: the only
thing standing between a correct rename and three dangling references was a grep
somebody remembered to run. This file replaces the remembering.
"""

import pathlib
import re
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO / "skills"

# Files that name skills in prose. A skill mentioned here must exist.
DOC_FILES = [REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]

# `plaud-<word>` in backticks — how every doc here refers to a skill. Bare
# mentions are deliberately not matched: "the plaud-search path" in a sentence is
# prose, while `plaud-search` is a claim that the thing exists.
SKILL_MENTION = re.compile(r"`(plaud-[a-z0-9-]+)`")

# Skills that ship inside Plaud's own npm package, not this repo.
# docs/official-surface.md documents them on purpose, so a mention is not a
# dangling reference — but the set is a MEASURED fact (surface audit, CLI/MCP
# 0.3.7, 2026-08-07), not a guess, and it is duplicated here deliberately.
#
# If Plaud ships an eighth skill and someone documents it, this test fails. That
# is the intended behaviour: a new official skill is an event worth noticing, and
# the failure routes it through `plaud-repo-audit` instead of letting it slide
# into the docs as though it had always been there.
OFFICIAL_SKILLS = {
    "plaud-shared",
    "plaud-find",
    "plaud-browse",
    "plaud-read",
    "plaud-followup",
    "plaud-digest",
    "plaud-export",
}

# Skills for whoever maintains this repo, not for whoever installs the plugin.
# They live under .claude/skills/ — a repo-level location a plugin install is not
# expected to load (unconfirmed until the first release that ships this) — so a user's
# `/` menu should not list them. They are still real skills, so
# docs may name them and the directory/frontmatter rule applies to them too.
MAINTAINER_SKILLS_DIR = REPO / ".claude" / "skills"
MAINTAINER_SKILLS = {"plaud-repo-audit"}


def skill_dirs():
    return sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))


def frontmatter_name(skill_md: pathlib.Path) -> str | None:
    """The `name:` value from the YAML frontmatter, or None if absent.

    Deliberately stops at the closing `---`: `name:` also appears in prose and
    in the description block further down, and matching those would report a
    mismatch that is not one.
    """
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    front = text[3:end] if end != -1 else text
    match = re.search(r"^name:\s*(\S+)\s*$", front, re.MULTILINE)
    return match.group(1) if match else None


class TestSkillNames(unittest.TestCase):
    def test_every_skill_dir_has_a_skill_md(self):
        for skill in skill_dirs():
            self.assertTrue(
                (skill / "SKILL.md").is_file(),
                f"skills/{skill.name}/ has no SKILL.md — it will not load",
            )

    def test_frontmatter_name_matches_directory(self):
        """The directory name is what Claude Code shows; `name:` is what the skill calls
        itself. When they disagree, the user is told one name and the docs use the other."""
        for skill in skill_dirs():
            if not (skill / "SKILL.md").is_file():
                continue  # reported by test_every_skill_dir_has_a_skill_md
            declared = frontmatter_name(skill / "SKILL.md")
            self.assertIsNotNone(
                declared, f"skills/{skill.name}/SKILL.md has no `name:` in its frontmatter"
            )
            self.assertEqual(
                declared,
                skill.name,
                f"skills/{skill.name}/SKILL.md declares name: {declared} — "
                f"a rename updated the directory but not the frontmatter",
            )

    def test_docs_only_reference_known_skills(self):
        """A doc naming a skill that was renamed away sends the reader to nothing.

        Every mention must resolve to one of two places: a directory under
        skills/ (ours), or the official set above (Plaud's, documented on
        purpose). Anything else is either a typo, a rename that missed a file,
        or an official skill nobody has audited yet.
        """
        existing = {s.name for s in skill_dirs()}
        unresolved = []
        for doc in DOC_FILES:
            if not doc.is_file():
                continue
            for mention in sorted(set(SKILL_MENTION.findall(doc.read_text(encoding="utf-8")))):
                if mention in existing or mention in OFFICIAL_SKILLS or mention in MAINTAINER_SKILLS:
                    continue
                unresolved.append(f"{doc.relative_to(REPO)} references `{mention}`")
        self.assertEqual(
            [],
            unresolved,
            "docs name skills that are neither ours nor known-official:\n  "
            + "\n  ".join(unresolved)
            + f"\n\nours: {sorted(existing)}"
            + f"\nmaintainer-only: {sorted(MAINTAINER_SKILLS)}"
            + f"\nofficial (measured): {sorted(OFFICIAL_SKILLS)}"
            + "\n\nIf it is ours, the rename missed a file. If it is Plaud's, run"
            " plaud-repo-audit (.claude/skills/plaud-repo-audit/) and add it to"
            " OFFICIAL_SKILLS with the version you measured — do not just append"
            " the name to make this pass.",
        )

    def test_maintainer_skills_live_outside_the_shipped_surface(self):
        """A maintainer skill under skills/ is shipped to every installer; under
        .claude/skills/ it is not. The move is the whole point, so pin it."""
        shipped = {s.name for s in skill_dirs()}
        for name in sorted(MAINTAINER_SKILLS):
            self.assertNotIn(
                name, shipped, f"skills/{name}/ would ship to every user of the plugin"
            )
            skill_md = MAINTAINER_SKILLS_DIR / name / "SKILL.md"
            self.assertTrue(skill_md.is_file(), f".claude/skills/{name}/SKILL.md is missing")
            self.assertEqual(
                frontmatter_name(skill_md),
                name,
                f".claude/skills/{name}/SKILL.md declares a different name than its directory",
            )

    def test_maintainer_skills_run_only_when_named(self):
        """Inside a clone, .claude/skills/ is project-level, so the model could pick a
        maintainer skill on its own and start CLI and npm measurements in an unrelated
        session (#79). `disable-model-invocation: true` is the documented frontmatter
        key that stops that and leaves `/<name>` working
        (https://code.claude.com/docs/en/skills, "Control who invokes a skill")."""
        for name in sorted(MAINTAINER_SKILLS):
            text = (MAINTAINER_SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
            end = text.find("\n---", 3)
            front = text[3:end] if text.startswith("---") and end != -1 else ""
            self.assertRegex(
                front, re.compile(r"^disable-model-invocation:[ \t]*true[ \t]*$", re.MULTILINE),
                f".claude/skills/{name}/SKILL.md has no `disable-model-invocation: true` in its "
                f"frontmatter, so the model may run it without being asked",
            )

    def test_a_maintainer_skill_is_shown_started_by_its_name(self):
        """With model invocation off, a plain request no longer starts the skill, so
        its description and the README's example must show `/<name>` rather than
        phrases that would have triggered it before (#79 review)."""
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for name in sorted(MAINTAINER_SKILLS):
            text = (MAINTAINER_SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
            end = text.find("\n---", 3)
            front = text[3:end] if text.startswith("---") and end != -1 else ""
            self.assertIn(f"/{name}", front,
                          f".claude/skills/{name}/SKILL.md's description does not say it "
                          f"is started with /{name}")
            heading = readme.find(f"### `{name}`")
            self.assertNotEqual(-1, heading, f"README has no section for {name}")
            section = readme[heading:readme.find("\n## ", heading)]
            blocks = re.findall(r"```\n(.*?)```", section, re.DOTALL)
            self.assertTrue(blocks, f"README's {name} section shows no example")
            for block in blocks:
                self.assertEqual(f"/{name}", block.strip(),
                                 f"README's {name} example is not `/{name}`, and a plain "
                                 f"request no longer starts it")

    def test_our_skill_names_do_not_collide_with_official_ones(self):
        """Plaud's own skills and ours share one `/` menu. A shared name makes the
        user's command ambiguous, and which one wins is not under our control."""
        clashes = sorted({s.name for s in skill_dirs()} & OFFICIAL_SKILLS)
        self.assertEqual([], clashes, f"skills/ reuses official skill names: {clashes}")


class TestIntentNames(unittest.TestCase):
    """The renames of #65 and #76, pinned so they cannot quietly revert.

    `plaud-srt` named a file format and `plaud-index` named an internal mechanism;
    neither is what a person types when they want something done. #65 renamed them
    `plaud-to-srt` ("turn a recording into SRT") and `plaud-sync`; #76 then renamed
    `plaud-sync` to `plaud-download`, `plaud-grep` to `plaud-search` and
    `plaud-audio` to `plaud-download-audio`, so each intent has one verb. If any old
    name reappears as a directory, the old muscle memory and the new docs are
    pointing at two different skills.
    """

    RENAMED = {
        "plaud-srt": "plaud-to-srt",
        "plaud-index": "plaud-download",  # was plaud-sync between #65 and #76
        "plaud-sync": "plaud-download",
        "plaud-audio": "plaud-download-audio",
        "plaud-grep": "plaud-search",
    }

    def test_new_names_exist_and_old_names_are_gone(self):
        existing = {s.name for s in skill_dirs()}
        for old, new in self.RENAMED.items():
            self.assertIn(new, existing, f"skills/{new}/ is missing — the rename of {old} did not land")
            self.assertNotIn(old, existing, f"skills/{old}/ still exists beside skills/{new}/")


if __name__ == "__main__":
    unittest.main()
