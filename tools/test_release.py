import unittest

from release import bump_level, next_version, parse_commits, parse_subject, read_notes, render_changelog


class ReleaseTest(unittest.TestCase):
    def test_subject_grammar(self):
        self.assertEqual(parse_subject("feat(api)!: drop v1")["breaking"], True)
        self.assertIsNone(parse_subject("wip: stuff"))
        self.assertIsNone(parse_subject("🔧 (music): Download tracks"))

    def test_bump(self):
        raw = "fix: a\x00\x1efeat: b\x00\x1edocs: c\x00BREAKING CHANGE: x\x1ewip: d\x00\x1e"
        commits, unparsed = parse_commits(raw)
        self.assertEqual(unparsed, ["wip: d"])
        self.assertEqual(bump_level(commits), "major")  # footer on the docs commit
        self.assertEqual(bump_level([c for c in commits if c["type"] != "docs"]), "minor")
        self.assertIsNone(bump_level(parse_commits("docs: a\x00\x1e")[0]))

    def test_versions(self):
        self.assertEqual(next_version("0.0.0", "minor"), "0.1.0")
        self.assertEqual(next_version("0.3.2", "major"), "0.4.0")  # pre-1.0 breaking is a minor
        self.assertEqual(next_version("0.3.2", "patch"), "0.3.3")
        self.assertEqual(next_version("1.2.3", "major"), "2.0.0")

    def test_changelog_round_trip(self):
        commits, _ = parse_commits("feat(x): one\x00\x1efix: two\x00\x1e")
        md = "# Changelog\n\n" + render_changelog("0.1.0", "2026-12-05", commits) + "\n## 0.0.1 (old)\n\n- z\n"
        self.assertEqual(read_notes(md, "0.1.0"), "### Features\n\n- **x:** one\n\n### Fixes\n\n- two")
        self.assertIsNone(read_notes(md, "9.9.9"))


if __name__ == "__main__":
    unittest.main()
