"""Find the agents open in an Orca project from the CLI's JSON output."""

from __future__ import annotations

import json
from typing import Any


class ProjectLookupError(ValueError):
    pass


def _result(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProjectLookupError(f"not JSON: {exc}") from exc
    if not isinstance(data, dict) or not data.get("ok") or not isinstance(data.get("result"), dict):
        raise ProjectLookupError("unexpected response")
    return data["result"]


def project_repo_ids(repo_list_json: str, project: str) -> set[str]:
    """Ids of repos whose display name (as `orca repo list` shows it) is project."""
    repos = _result(repo_list_json).get("repos") or []
    return {
        r["id"]
        for r in repos
        if isinstance(r, dict) and r.get("displayName") == project and isinstance(r.get("id"), str)
    }


def agent_addresses(worktree_ps_json: str, repo_ids: set[str]) -> tuple[list[str], bool]:
    """Addresses of open agents in worktrees of repo_ids, and whether the listing was cut short.

    `orca worktree ps` lists only open agents; one without an address yet cannot be mailed.
    """
    result = _result(worktree_ps_json)
    addresses: list[str] = []
    for wt in result.get("worktrees") or []:
        if not isinstance(wt, dict) or wt.get("repoId") not in repo_ids:
            continue
        for agent in wt.get("agents") or []:
            address = agent.get("address") if isinstance(agent, dict) else None
            if isinstance(address, str) and address and address not in addresses:
                addresses.append(address)
    return addresses, bool(result.get("truncated"))
