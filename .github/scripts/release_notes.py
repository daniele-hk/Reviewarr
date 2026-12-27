"""Builds the GitHub release title and notes for one version from reviewarr/CHANGELOG.md.

Usage: python release_notes.py <version> <previous tag or ""> <image digest or ""> <notes file>
Prints the release title; writes the notes (Markdown) to <notes file>.
Fails when CHANGELOG.md has no section for the version, so a release never goes out without notes.
"""
import os
import re
import sys

REPO = os.environ.get("GITHUB_REPOSITORY", "daniele-hk/reviewarr")
IMAGE = "ghcr.io/%s/reviewarr" % REPO.split("/")[0].lower()
CHANGELOG = os.path.join(os.path.dirname(__file__), "..", "..", "reviewarr", "CHANGELOG.md")


def section(text, version):
    """(heading name, body) of '## <version> · <date> · <name>' up to the next '## '."""
    m = re.search(r"^## %s · ([^\n]*)\n(.*?)(?=^## |\Z)" % re.escape(version), text, re.M | re.S)
    if not m:
        return None
    parts = [p.strip() for p in m.group(1).split("·")]
    name = parts[1] if len(parts) > 1 else ""
    return name, m.group(2).strip()


def notes(version, prev, digest, name, body):
    out = []
    if version.startswith("0."):
        out += ["> **Beta.** Reviewarr 0.x is still changing; 1.0.0 will be the first stable release.", ""]
    out += ["## What's new", "", body, "",
            "## Update", "",
            "**Unraid:** Docker › reviewarr › **Apply update** (a restart keeps the old image), then reload the page with Ctrl+F5.", "",
            "**Docker:**", "", "```sh", "docker pull %s:%s" % (IMAGE, version), "```", ""]
    if digest:
        out += ["To pin this exact build: `%s@%s`" % (IMAGE, digest), ""]
    out += ["## Checks", "",
            "Tests, Bandit and pip-audit passed on GitHub Actions for this tag before the image was built.", ""]
    if prev:
        out += ["**Full changelog:** https://github.com/%s/compare/%s...v%s" % (REPO, prev, version)]
    return "\n".join(out).rstrip() + "\n"


def main():
    sys.stdout.reconfigure(encoding="utf-8")   # the title has a "·"
    version, prev, digest, path = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    if not re.fullmatch(r"\d+\.\d+\.\d+(\.\d+)?", version) or (prev and not re.fullmatch(r"v\d+\.\d+\.\d+(\.\d+)?", prev)) \
            or (digest and not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        sys.exit("bad arguments")
    with open(CHANGELOG, encoding="utf-8") as f:
        found = section(f.read().replace("\r\n", "\n"), version)
    if not found:
        sys.exit("CHANGELOG.md has no section for %s" % version)
    name, body = found
    with open(path, "w", encoding="utf-8") as f:
        f.write(notes(version, prev, digest, name, body))
    print("Reviewarr %s%s" % (version, " · " + name if name else ""))


if __name__ == "__main__":
    main()
