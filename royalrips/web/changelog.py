"""Release history built from git tags and commits.

The publish workflow runs ``python -m royalrips.web.changelog`` before the
image build, writing ``royalrips/web/changelog.json``. A source checkout has no
generated file, so the same data is read from ``git`` at runtime.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

CHANGELOG_FILE = Path(__file__).with_name("changelog.json")
REPO_ROOT = Path(__file__).resolve().parents[2]

LIMIT = 10
_TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+)$")
_GIT_TIMEOUT = 30.0

_git_cache: dict = {"ts": 0.0, "data": None}
_GIT_CACHE_TTL = 3600.0


def _git(*args: str) -> str | None:
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _tags() -> list[str]:
    out = _git("tag", "--list", "v*", "--sort=-v:refname")
    if not out:
        return []
    return [line.strip() for line in out.splitlines() if _TAG_RE.match(line.strip())]


def _commits(rev_range: str) -> list[dict]:
    out = _git("log", "--no-merges", "--pretty=format:%h%x1f%s", rev_range)
    if not out:
        return []
    commits: list[dict] = []
    for line in out.splitlines():
        sha, _, subject = line.partition("\x1f")
        subject = subject.strip()
        if subject:
            commits.append({"sha": sha.strip(), "subject": subject})
    return commits


def _tag_date(tag: str) -> str:
    out = _git("log", "-1", "--format=%cI", tag)
    return out.strip() if out else ""


def _generate_from_git(limit: int = LIMIT) -> list[dict]:
    tags = _tags()
    entries: list[dict] = []
    for index, tag in enumerate(tags[:limit]):
        previous = tags[index + 1] if index + 1 < len(tags) else ""
        rev_range = f"{previous}..{tag}" if previous else tag
        entries.append(
            {
                "version": tag[1:],
                "date": _tag_date(tag),
                "changes": _commits(rev_range),
            }
        )
    return entries


def _clean(raw: object) -> list[dict]:
    if not isinstance(raw, list):
        return []
    entries: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        version = str(item.get("version") or "").strip().lstrip("vV")
        if not _TAG_RE.match("v" + version):
            continue
        changes: list[dict] = []
        for change in item.get("changes") or []:
            if isinstance(change, dict):
                subject = str(change.get("subject") or "").strip()
                sha = str(change.get("sha") or "").strip()
            else:
                subject = str(change or "").strip()
                sha = ""
            if subject:
                changes.append({"sha": sha, "subject": subject})
        entries.append(
            {
                "version": version,
                "date": str(item.get("date") or "").strip(),
                "changes": changes,
            }
        )
    return entries


def _from_file(limit: int) -> list[dict] | None:
    try:
        raw = json.loads(CHANGELOG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entries = _clean(raw)
    return entries[:limit] if entries else None


def latest_releases(limit: int = LIMIT) -> list[dict]:
    now = time.time()
    cached = _git_cache["data"]
    if isinstance(cached, list) and now - float(_git_cache["ts"]) <= _GIT_CACHE_TTL:
        return cached[:limit]

    entries = _generate_from_git(limit)
    if not entries:
        entries = _from_file(limit) or []
    _git_cache["data"] = entries
    _git_cache["ts"] = now
    return entries[:limit]


def main() -> int:
    entries = _generate_from_git(LIMIT)
    if not entries:
        print("No release tags found; is the git history available?")
        return 1
    CHANGELOG_FILE.write_text(
        json.dumps(entries, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(entries)} releases to {CHANGELOG_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
