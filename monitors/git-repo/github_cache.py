#!/usr/bin/env python3
"""Batch-fetch GitHub repo metadata (CI, release, stars, forks, PRs, issues) via `gh api graphql`."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

CACHE_DIR = Path("/tmp/genmox-repo-cache")
CACHE_FILE = CACHE_DIR / "github.json"
LOCK_FILE = CACHE_DIR / "github.lock"

_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def build_graphql_query(slugs: list[str]) -> str:
    """Build a single GraphQL query fetching metadata for all valid `owner/repo` slugs."""
    fragments: list[str] = []
    for idx, slug in enumerate(slugs):
        if not _SLUG_RE.match(slug):
            continue
        owner, name = slug.split("/", 1)
        fragments.append(
            f'r{idx}: repository(owner: "{owner}", name: "{name}") {{\n'
            "  nameWithOwner\n"
            "  url\n"
            "  stargazerCount\n"
            "  forkCount\n"
            "  latestRelease { tagName name publishedAt url }\n"
            "  issues(states: OPEN, first: 3, orderBy: {field: UPDATED_AT, direction: DESC}) {\n"
            "    totalCount\n"
            "    nodes { number title url }\n"
            "  }\n"
            "  pullRequests(states: OPEN, first: 3, orderBy: {field: UPDATED_AT, direction: DESC}) {\n"
            "    totalCount\n"
            "    nodes { number title url isDraft }\n"
            "  }\n"
            "  defaultBranchRef {\n"
            "    target {\n"
            "      ... on Commit {\n"
            "        statusCheckRollup {\n"
            "          state\n"
            "          contexts(first: 10) {\n"
            "            nodes {\n"
            "              ... on CheckRun { name status conclusion detailsUrl }\n"
            "              ... on StatusContext { context state targetUrl }\n"
            "            }\n"
            "          }\n"
            "        }\n"
            "      }\n"
            "    }\n"
            "  }\n"
            "}"
        )
    return "query {\n" + "\n".join(fragments) + "\n}"


def normalize_repo_node(node: dict[str, Any]) -> dict[str, Any]:
    """Flatten a GraphQL `repository` node into a compact JSON dict for `repo-status.sh`."""
    url = str(node.get("url") or "")
    rel = node.get("latestRelease")
    release: dict[str, str] | None = None
    if isinstance(rel, dict) and rel.get("tagName"):
        pub = str(rel.get("publishedAt") or "")[:10]
        release = {
            "tag": str(rel["tagName"]),
            "date": pub,
            "url": str(rel.get("url") or f"{url}/releases"),
        }

    issues_obj = node.get("issues") or {}
    issues = [
        {"number": int(n["number"]), "title": str(n["title"]), "url": str(n["url"])}
        for n in (issues_obj.get("nodes") or [])
        if isinstance(n, dict) and n.get("number") and n.get("url")
    ]

    prs_obj = node.get("pullRequests") or {}
    prs = [
        {
            "number": int(n["number"]),
            "title": str(n["title"]),
            "url": str(n["url"]),
            "draft": bool(n.get("isDraft")),
        }
        for n in (prs_obj.get("nodes") or [])
        if isinstance(n, dict) and n.get("number") and n.get("url")
    ]

    ci: dict[str, str] | None = None
    rollup = (((node.get("defaultBranchRef") or {}).get("target") or {}).get("statusCheckRollup"))
    if isinstance(rollup, dict) and rollup.get("state"):
        state = str(rollup["state"]).upper()
        contexts = ((rollup.get("contexts") or {}).get("nodes")) or []
        check_name = ""
        check_url = f"{url}/actions"
        # Prefer showing a failing check if state is FAILURE/ERROR, else the first check
        for ctx in contexts:
            if not isinstance(ctx, dict):
                continue
            c_name = str(ctx.get("name") or ctx.get("context") or "")
            c_url = str(ctx.get("detailsUrl") or ctx.get("targetUrl") or "")
            c_conc = str(ctx.get("conclusion") or ctx.get("state") or "").upper()
            if not check_name and c_name:
                check_name = c_name
                if c_url:
                    check_url = c_url
            if c_conc in ("FAILURE", "ERROR", "TIMED_OUT"):
                check_name = c_name or check_name
                if c_url:
                    check_url = c_url
                break
        ci = {
            "state": state,
            "name": check_name,
            "url": check_url,
        }

    return {
        "stars": int(node.get("stargazerCount") or 0),
        "forks": int(node.get("forkCount") or 0),
        "release": release,
        "issue_count": int(issues_obj.get("totalCount") or 0),
        "issues": issues,
        "pr_count": int(prs_obj.get("totalCount") or 0),
        "prs": prs,
        "ci": ci,
    }


def fetch_github_metadata(slugs: list[str]) -> dict[str, dict[str, Any]]:
    valid = sorted({s.lower(): s for s in slugs if _SLUG_RE.match(s)}.values())
    if not valid:
        return {}
    query = build_graphql_query(valid)
    proc = subprocess.run(
        ["gh", "api", "graphql", "-f", f"query={query}"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if not proc.stdout:
        return {}
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {}

    data = payload.get("data")
    if not isinstance(data, dict):
        return {}

    result: dict[str, dict[str, Any]] = {}
    for node in data.values():
        if isinstance(node, dict) and node.get("nameWithOwner"):
            key = str(node["nameWithOwner"]).lower()
            result[key] = normalize_repo_node(node)
    return result


def main() -> None:
    slugs = [a.strip() for a in sys.argv[1:] if a.strip()]
    if not slugs:
        return

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # Simple lockfile to prevent overlapping background refreshes
    try:
        if LOCK_FILE.exists() and (time.time() - LOCK_FILE.stat().st_mtime) < 30:
            return
        LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        return

    try:
        repos = fetch_github_metadata(slugs)
        if repos:
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"fetched_at": int(time.time()), "repos": repos}),
                encoding="utf-8",
            )
            tmp.replace(CACHE_FILE)
    finally:
        try:
            LOCK_FILE.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    main()
