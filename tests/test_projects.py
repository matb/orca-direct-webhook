import json
import logging
import stat
import sys

import pytest
from conftest import pr_payload

from orca_direct_webhook.events import extract
from orca_direct_webhook.projects import ProjectLookupError, agent_addresses, project_repo_ids
from orca_direct_webhook.wake import OrcaSender, build_wake

REPOS = {
    "ok": True,
    "result": {
        "repos": [
            {"id": "r-web", "displayName": "web-app"},
            {"id": "r-api", "displayName": "api"},
        ]
    },
}


def agent(session, parent=None):
    return {"address": f"orca_session_id:{session}", "state": "done", "parentPaneKey": parent}


PS = {
    "ok": True,
    "result": {
        "worktrees": [
            {"repoId": "r-web", "agents": [agent("a1"), agent("a2", parent="x")]},
            {"repoId": "r-web", "agents": [agent("a1"), {"state": "working"}]},
            {"repoId": "r-api", "agents": [agent("b1")]},
            {"repoId": "folder-workspace:1", "repo": "web-app", "agents": [agent("c1")]},
        ],
        "truncated": False,
    },
}


def test_project_repo_ids():
    assert project_repo_ids(json.dumps(REPOS), "web-app") == {"r-web"}
    assert project_repo_ids(json.dumps(REPOS), "Web-App") == set()


def test_agent_addresses_dedupes_and_skips_agents_without_address():
    addresses, truncated = agent_addresses(json.dumps(PS), {"r-web"})
    assert addresses == ["orca_session_id:a1", "orca_session_id:a2"]
    assert truncated is False


@pytest.mark.parametrize("raw", ["not json", '{"ok": false}', "[]"])
def test_bad_cli_output(raw):
    with pytest.raises(ProjectLookupError):
        project_repo_ids(raw, "web-app")


FAKE = """
import json, os, sys
args = sys.argv[1:]
log = os.environ["FAKE_ORCA_LOG"]
with open(log, "a") as f:
    f.write(json.dumps({"argv": args, "stdin": sys.stdin.read()}) + "\\n")
if args[:2] == ["repo", "list"]:
    print(os.environ["FAKE_REPOS"])
elif args[:2] == ["worktree", "ps"]:
    print(os.environ["FAKE_PS"])
elif args[:2] == ["orchestration", "send"]:
    if "--from" not in args:
        sys.exit(1)
    print("messageId=msg_1")
else:
    sys.exit(2)
"""


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    path = tmp_path / "fake-orca"
    path.write_text(f"#!{sys.executable}\n{FAKE}")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_ORCA_LOG", str(log))
    monkeypatch.setenv("FAKE_REPOS", json.dumps(REPOS))
    monkeypatch.setenv("FAKE_PS", json.dumps(PS))

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()]

    return str(path), calls


def project_wake(name="web-app"):
    rec = extract("pull_request", pr_payload())
    return build_wake("project", name, rec.repo, rec.number, [rec])


def test_project_wake_mails_each_open_agent(fake_cli):
    cli, calls = fake_cli
    wake = project_wake()
    assert OrcaSender(cli, "hooks", sleep=lambda s: None).send(wake)
    argvs = [c["argv"] for c in calls()]
    assert argvs[0] == ["repo", "list", "--json"]
    assert argvs[1] == ["worktree", "ps", "--json", "--limit", "1000"]
    sends = [c for c in calls() if c["argv"][:2] == ["orchestration", "send"]]
    assert [c["argv"] for c in sends] == [
        [
            "orchestration",
            "send",
            "--from",
            "hooks",
            "--to",
            f"orca_session_id:{s}",
            "--type",
            "handoff",
            "--subject",
            wake.subject,
            "--body-file",
            "-",
        ]
        for s in ("a1", "a2")
    ]
    assert all(c["stdin"] == wake.body for c in sends)


def test_project_without_agents_is_dropped(fake_cli, monkeypatch, caplog):
    cli, calls = fake_cli
    monkeypatch.setenv("FAKE_PS", json.dumps({"ok": True, "result": {"worktrees": []}}))
    with caplog.at_level(logging.INFO, logger="orca_direct_webhook.wake"):
        assert OrcaSender(cli, sleep=lambda s: None).send(project_wake())
    assert not any(c["argv"][:2] == ["orchestration", "send"] for c in calls())
    record = caplog.records[-1]
    assert (record.levelno, record.getMessage()) == (logging.INFO, "no running agents in project")


def test_project_missing_from_orca(fake_cli):
    cli, calls = fake_cli
    assert not OrcaSender(cli, sleep=lambda s: None).send(project_wake("gone"))
    assert not any(c["argv"][:2] == ["orchestration", "send"] for c in calls())


def test_project_lookup_bad_output(fake_cli, monkeypatch):
    cli, calls = fake_cli
    monkeypatch.setenv("FAKE_PS", "not json")
    assert not OrcaSender(cli, sleep=lambda s: None).send(project_wake())
    assert not any(c["argv"][:2] == ["orchestration", "send"] for c in calls())
