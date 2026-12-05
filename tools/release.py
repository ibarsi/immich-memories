#!/usr/bin/env python3
"""Cut a semver release from conventional commits on main. Standard library only.

  release.py --check-title "<subject>"   exit 1 if the subject is not conventional
  release.py --dry-run                   show the next version and changelog section
  release.py --ci                        commit CHANGELOG.md, tag, push (GitHub Actions)
  release.py --notes <version>           print one version's section of CHANGELOG.md
"""
import datetime
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"

TYPES = ["feat", "fix", "perf", "refactor", "docs", "test", "build", "ci", "chore", "revert"]

# Anchored and restricted to TYPES on purpose. A permissive `\w+` would let
# "wip: ..." pass the PR-title check and then vanish from the changelog.
SUBJECT = re.compile(rf"^({'|'.join(TYPES)})(?:\(([^)]+)\))?(!)?: (.+)$")

# Ordered most to least interesting to someone who reads a release note.
SECTIONS = [
    ("feat", "Features"), ("fix", "Fixes"), ("perf", "Performance"),
    ("refactor", "Refactoring"), ("docs", "Documentation"), ("build", "Build"),
    ("ci", "CI"), ("test", "Tests"), ("chore", "Chores"), ("revert", "Reverts"),
]


def parse_subject(subject):
    m = SUBJECT.match(subject.strip())
    if not m:
        return None
    type_, scope, bang, description = m.groups()
    return {"type": type_, "scope": scope, "description": description, "breaking": bool(bang)}


def parse_commits(raw):
    """Parse `git log --format=%s%x00%b%x1e`. Return (commits, unparsed subjects)."""
    commits, unparsed = [], []
    for record in raw.split("\x1e"):
        if not record.strip():
            continue
        subject, _, body = record.partition("\x00")
        parsed = parse_subject(subject)
        if not parsed:
            unparsed.append(subject.strip())
            continue
        parsed["breaking"] = parsed["breaking"] or bool(re.search(r"^BREAKING[ -]CHANGE:", body, re.M))
        commits.append(parsed)
    return commits, unparsed


def bump_level(commits):
    if any(c["breaking"] for c in commits):
        return "major"
    if any(c["type"] == "feat" for c in commits):
        return "minor"
    if any(c["type"] == "fix" for c in commits):
        return "patch"
    return None


def next_version(current, level):
    major, minor, patch = (int(n) for n in current.split("."))
    # 0.x makes no compatibility promise, so a breaking change bumps the minor.
    # Reaching 1.0.0 stays a deliberate act: tag v1.0.0 by hand.
    if major == 0:
        return f"0.{minor}.{patch + 1}" if level == "patch" else f"0.{minor + 1}.0"
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def render_changelog(version, date, commits):
    def line(c):
        return f"- {'**' + c['scope'] + ':** ' if c['scope'] else ''}{c['description']}"

    out = [f"## {version} ({date})", ""]
    breaking = [c for c in commits if c["breaking"]]
    if breaking:
        out += ["### Breaking changes", "", *map(line, breaking), ""]
    for type_, heading in SECTIONS:
        group = [c for c in commits if c["type"] == type_]
        if group:
            out += [f"### {heading}", "", *map(line, group), ""]
    return "\n".join(out)


def read_notes(changelog, version):
    """Return one version's body from CHANGELOG.md, or None."""
    lines = changelog.split("\n")
    start = next((i for i, l in enumerate(lines) if l.startswith(f"## {version} ")), None)
    if start is None:
        return None
    rest = lines[start + 1:]
    end = next((i for i, l in enumerate(rest) if l.startswith("## ")), len(rest))
    return "\n".join(rest[:end]).strip()


def git(*args):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def fail(message):
    sys.exit(f"release: {message}")


def fetch_main():
    try:
        git("fetch", "--tags", "origin", "main")
    except RuntimeError:
        fail("cannot reach origin")


def prepare_ci():
    """Actions checks out a detached HEAD. Only the tip of main may cut a release."""
    if git("status", "--porcelain"):
        fail("working tree is not clean")
    if git("rev-parse", "--abbrev-ref", "HEAD") == "HEAD":
        git("checkout", "-B", "main")
    fetch_main()
    if git("rev-parse", "HEAD") != git("rev-parse", "origin/main"):
        print("release: main has moved; a later run will cut the release")
        return False
    return True


def last_tag():
    try:
        return git("describe", "--tags", "--abbrev=0", "--match", "v*")
    except RuntimeError:
        return None  # no release yet: the range is the whole history


def main(args):
    if args[:1] == ["--check-title"]:
        title = args[1] if len(args) > 1 else ""
        if parse_subject(title):
            return print("ok")
        sys.exit(f'Not a conventional commit subject: "{title}"\n'
                 'Expected "<type>: <description>" or "<type>(<scope>)!: <description>".\n'
                 f"Types: {', '.join(TYPES)}")

    if args[:1] == ["--notes"]:
        version = args[1] if len(args) > 1 else ""
        changelog = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.exists() else ""
        notes = read_notes(changelog, version)
        if notes is None:
            fail(f"no changelog section for {version!r}")
        return print(notes)

    if args not in (["--dry-run"], ["--ci"]):
        sys.exit(__doc__)
    ci = args == ["--ci"]
    if ci and not prepare_ci():
        return

    tag = last_tag()
    commits, unparsed = parse_commits(
        git("log", f"{tag}..HEAD" if tag else "HEAD", "--no-merges", "--format=%s%x00%b%x1e"))
    if unparsed:
        print("\nNot conventional commits. These will NOT appear in the changelog:", file=sys.stderr)
        for subject in unparsed:
            print(f"  {subject}", file=sys.stderr)
        print(file=sys.stderr)

    level = bump_level(commits)
    if not level:
        return print(f"Nothing to release since {tag or 'the first commit'}.")

    current = tag[1:] if tag else "0.0.0"
    version = next_version(current, level)
    date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    section = render_changelog(version, date, commits)
    if not ci:
        return print(f"{current} -> {version}  ({level})\n\n{section}")

    previous = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.exists() else "# Changelog\n"
    older = previous.split("\n", 1)[1].strip()
    entries = f"{section}\n{older}\n" if older else section
    CHANGELOG.write_text(f"# Changelog\n\n{entries}", encoding="utf-8")
    git("add", "CHANGELOG.md")
    git("commit", "-m", f"chore(release): {version}")
    git("tag", f"v{version}")
    fetch_main()
    # A merge landed after we decided we were the tip. Pushing would be rejected,
    # and that merge's run includes the commits we just tagged.
    if git("rev-parse", "HEAD~1") != git("rev-parse", "origin/main"):
        return print("release: main moved while cutting; not pushing")
    # The tag is lightweight, so name it: --follow-tags pushes annotated tags only.
    git("push", "origin", "main", f"v{version}")
    print(f"\nReleased v{version}. Follow the build with: gh run watch")


if __name__ == "__main__":
    main(sys.argv[1:])
