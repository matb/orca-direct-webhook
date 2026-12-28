import http.client
import json
import threading
from urllib.parse import quote

import pytest
from conftest import SECRET, pr_payload, workflow_run_payload

from orca_direct_webhook.config import Config
from orca_direct_webhook.server import WebhookServer
from orca_direct_webhook.signature import sign

BOT = "Release Bot"


class RecordingCoalescer:
    def __init__(self):
        self.added = []

    def add(self, kind, target, record):
        self.added.append((kind, target, record))


@pytest.fixture
def server(request):
    env = {
        "GH_WEBHOOK_SECRET": SECRET,
        "ALLOWED_BOTS": f"{BOT},Second: Bot",
        "ALLOWED_PROJECTS": "web-app",
        "LISTEN_PORT": "0",
        "IGNORE_SENDERS": "dependabot[bot]",
        "MAX_BODY_BYTES": "100000",
    }
    env.update(getattr(request, "param", {}))
    cfg = Config.from_env(env)
    coalescer = RecordingCoalescer()
    srv = WebhookServer(cfg, coalescer)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, body=b"", headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read().decode()
    conn.close()
    return resp.status, data


def post(
    srv,
    payload,
    event="pull_request",
    bot=BOT,
    delivery="d-1",
    secret=SECRET,
    raw=None,
    extra_headers=None,
    path=None,
):
    body = raw if raw is not None else json.dumps(payload).encode()
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": sign(secret.encode(), body),
    }
    headers.update(extra_headers or {})
    return request(srv, "POST", path or "/gh-webhook/bot/" + quote(bot), body, headers)


def test_healthz(server):
    assert request(server, "GET", "/healthz") == (200, "ok\n")


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/"),
        ("GET", "/gh-webhook/x"),
        ("POST", "/other"),
        ("PUT", "/healthz"),
        ("POST", "/gh-webhook/"),
        ("POST", "/gh-webhook/%FF"),
        ("POST", "/gh-webhook/bot/"),
        ("POST", "/gh-webhook/bot/%FF"),
    ],
)
def test_other_routes_404(server, method, path):
    assert request(server, method, path)[0] == 404


def test_valid_event_accepted_with_url_encoded_bot(server):
    status, _ = post(server, pr_payload())
    assert status == 202
    ((kind, bot, rec),) = server.coalescer.added
    assert kind == "bot"
    assert bot == BOT and rec.number == 7


def test_bot_name_with_colon(server):
    assert post(server, pr_payload(), bot="Second: Bot")[0] == 202


def test_unknown_bot_404(server):
    assert post(server, pr_payload(), bot="Someone Else")[0] == 404
    assert post(server, pr_payload(), bot="release bot")[0] == 404
    assert server.coalescer.added == []


def test_empty_allowlist_refuses_all():
    cfg = Config.from_env({"GH_WEBHOOK_SECRET": SECRET, "LISTEN_PORT": "0"})
    srv = WebhookServer(cfg, RecordingCoalescer())
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        assert post(srv, pr_payload())[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_bad_or_missing_signature_401(server):
    assert post(server, pr_payload(), secret="wrong")[0] == 401
    body = json.dumps(pr_payload()).encode()
    status, _ = request(
        server, "POST", "/gh-webhook/bot/" + quote(BOT), body, {"X-GitHub-Event": "pull_request"}
    )
    assert status == 401
    assert server.coalescer.added == []


def test_body_too_large_413(server):
    # Announce a body just over the limit but send only the headers: the server answers 413
    # without reading the body, and a client still sending it could get a connection reset.
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.putrequest("POST", "/gh-webhook/bot/" + quote(BOT))
    conn.putheader("Content-Type", "application/json")
    conn.putheader("X-GitHub-Event", "pull_request")
    conn.putheader("X-GitHub-Delivery", "d-big")
    conn.putheader("X-Hub-Signature-256", "sha256=" + "0" * 64)
    conn.putheader("Content-Length", "100001")
    conn.endheaders()
    resp = conn.getresponse()
    assert (resp.status, resp.read().decode()) == (413, "payload too large\n")
    conn.close()
    assert server.coalescer.added == []


def test_quiet_workflow_run_ignored_by_default(server):
    run = workflow_run_payload("success")
    run["workflow_run"]["name"] = "Nightly"
    assert post(server, run, event="workflow_run") == (200, "ignored event\n")
    assert server.coalescer.added == []


@pytest.mark.parametrize("server", [{"NOTIFY_WORKFLOWS": "nightly"}], indirect=True)
def test_notify_workflows_delivers_listed_run(server):
    run = workflow_run_payload("success")
    run["workflow_run"]["name"] = "Nightly"
    assert post(server, run, event="workflow_run", delivery="n-1")[0] == 202
    other = workflow_run_payload("success")
    assert post(server, other, event="workflow_run", delivery="n-2") == (200, "ignored event\n")
    ((kind, target, record),) = server.coalescer.added
    assert (kind, target, record.event) == ("bot", BOT, "workflow_run")


def test_ping_no_wake(server):
    assert post(server, {"zen": "hi"}, event="ping") == (200, "pong\n")
    assert server.coalescer.added == []


def test_duplicate_delivery(server):
    assert post(server, pr_payload(), delivery="same")[0] == 202
    assert post(server, pr_payload(), delivery="same") == (200, "duplicate\n")
    assert len(server.coalescer.added) == 1


def test_same_delivery_to_different_targets_is_accepted_for_each(server):
    # An org hook and a repo hook get the same X-GitHub-Delivery GUID for one event.
    assert post(server, pr_payload(), delivery="shared")[0] == 202
    assert post(server, pr_payload(), bot="Second: Bot", delivery="shared")[0] == 202
    project = "/gh-webhook/project/web-app"
    assert post(server, pr_payload(), delivery="shared", path=project)[0] == 202
    assert [(kind, target) for kind, target, _ in server.coalescer.added] == [
        ("bot", BOT),
        ("bot", "Second: Bot"),
        ("project", "web-app"),
    ]
    # A redelivery to one of them is still a duplicate, however its name is encoded.
    assert post(server, pr_payload(), bot="Second: Bot", delivery="shared") == (200, "duplicate\n")
    other_spelling = "/gh-webhook/bot/Second%3A%20Bot"
    assert post(server, pr_payload(), delivery="shared", path=other_spelling) == (
        200,
        "duplicate\n",
    )
    assert len(server.coalescer.added) == 3


def test_filtered_event_and_ignored_sender(server):
    assert post(server, pr_payload("synchronize"), delivery="a") == (200, "ignored event\n")
    assert post(server, {"ref": "x"}, event="push", delivery="b")[0] == 200
    status, text = post(server, pr_payload(login="Dependabot[bot]"), delivery="c")
    assert (status, text) == (200, "ignored sender\n")
    assert server.coalescer.added == []


def test_invalid_json_400(server):
    assert post(server, None, raw=b"payload=%7B%7D")[0] == 400
    assert post(server, None, raw=b"[1]", delivery="2")[0] == 400


def test_forwarded_request_headers_are_fine(server):
    # A forwarding proxy typically adds X-Forwarded-For; that must not matter.
    status, _ = post(
        server, pr_payload(), delivery="fwd", extra_headers={"X-Forwarded-For": "140.82.115.1"}
    )
    assert status == 202


@pytest.mark.parametrize(
    "path",
    [
        "/gh-webhook/" + quote(BOT),  # old form without a kind
        "/gh-webhook/team/" + quote(BOT),  # unknown kind
        "/gh-webhook/project/" + quote(BOT),  # a bot name is not a project
        "/gh-webhook/bot/" + quote(BOT) + "/extra",
        "/gh-webhook/bot",
    ],
)
def test_old_route_and_unknown_kinds_404(server, path):
    assert post(server, pr_payload(), path=path)[0] == 404
    assert server.coalescer.added == []


def test_parse_target():
    from orca_direct_webhook.server import parse_target

    assert parse_target("/gh-webhook/bot/Release%20Bot") == ("bot", "Release Bot")
    assert parse_target("/gh-webhook/bot/a%2Fb") == ("bot", "a/b")
    assert parse_target("/gh-webhook/Release%20Bot") is None
    assert parse_target("/other/bot/x") is None


def test_project_route(server):
    assert post(server, pr_payload(), path="/gh-webhook/project/web-app")[0] == 202
    ((kind, target, rec),) = server.coalescer.added
    assert (kind, target, rec.number) == ("project", "web-app", 7)


def test_unknown_project_404(server):
    assert post(server, pr_payload(), path="/gh-webhook/project/other")[0] == 404
    assert post(server, pr_payload(), path="/gh-webhook/bot/web-app")[0] == 404
