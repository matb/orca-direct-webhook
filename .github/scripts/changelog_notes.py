"""Print the CHANGELOG.md section for a version, for use as GitHub release notes.

Fails if the section is missing or not dated, so a release cannot go out before its
changelog entry is finished.
"""

import re
import sys
from pathlib import Path


def section(text: str, version: str) -> str:
    heading = re.compile(rf"^## \[{re.escape(version)}\] - (\d{{4}}-\d{{2}}-\d{{2}})\s*$", re.M)
    match = heading.search(text)
    if match is None:
        raise SystemExit(
            f"CHANGELOG.md has no dated section '## [{version}] - YYYY-MM-DD'. "
            "Date the entry before releasing."
        )
    rest = text[match.end() :]
    end = re.search(r"^## \[|^\[[^\]]+\]: ", rest, re.M)
    body = (rest[: end.start()] if end else rest).strip()
    if not body:
        raise SystemExit(f"The CHANGELOG.md section for {version} is empty.")
    return body


if __name__ == "__main__":
    version, path = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "CHANGELOG.md"
    print(section(Path(path).read_text(encoding="utf-8"), version))
