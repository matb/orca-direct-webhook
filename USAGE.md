# Using orca-direct-webhook

See the [README](README.md) for what the service does and a quick start.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `GH_WEBHOOK_SECRET` | required | The secret set on the GitHub webhook. Optional when custom sources are set; without it `/gh-webhook/` answers 404. |
| `ALLOWED_BOTS` | empty | Comma-separated bot names, matched exactly. Other bots get 404. |
| `ALLOWED_PROJECTS` | empty | Comma-separated Orca project names as `orca repo list` shows them, matched exactly. Other projects get 404. |
| `ORCA_CLI` | `orca` | Path to the Orca CLI. Use an absolute path when a service manager runs it. On Windows it must be an `.exe`: `.bat` and `.cmd` files are refused, because `cmd.exe` would re-parse text from GitHub. |
| `ORCA_FROM` | `orca-direct-webhook` | Sender name passed as `--from`. The CLI needs it when run outside an Orca terminal. |
| `LISTEN_HOST` | `127.0.0.1` | Address to listen on. |
| `LISTEN_PORT` | `8787` | Port to listen on. |
| `DEBOUNCE_SECONDS` | `10` | Quiet time before sending: the message for a PR or issue goes out once no new event for it arrived for this long. Each event restarts the wait. `0` sends right away. |
| `COALESCE_SECONDS` | `60` | Upper limit on the wait, counted from the first event for that PR or issue, so a steady stream of events still gets through. |
| `MAX_BODY_BYTES` | 10 MiB | Larger requests get 413, before the body is read. Applies to GitHub and custom sources. |
| `IGNORE_SENDERS` | empty | GitHub logins whose events are dropped, e.g. `dependabot[bot]`. |
| `EVENTS` | see below | Event filter as `event` or `event:action`, comma-separated. |
| `NOTIFY_WORKFLOWS` | empty | Workflow names, comma-separated and case-insensitive, whose completed `workflow_run` always sends a message, see below. |
| `CUSTOM_SOURCES` | empty | Comma-separated names of [custom sources](#custom-sources). |
| `PAYLOAD_INLINE_MAX_BYTES` | 32 KiB | Custom-source payloads up to this size go into the message; larger ones are saved to a file. |
| `PAYLOAD_DIR` | see [custom sources](#custom-sources) | Where larger custom-source payloads are saved. |
| `PAYLOAD_RETENTION_SECONDS` | `604800` (7 days) | Saved payload files older than this are deleted. `0` keeps them. |
| `PAYLOAD_DIR_MAX_BYTES` | `0` (no cap) | If set, the oldest saved payload files are deleted while together they are larger than this. |
| `DEDUPE_SECONDS` | `600` | How long a custom source's delivery id is remembered, so its retries are sent once. |
| `LOG_LEVEL` | `INFO` | Log level. |

By default these send a message:

- `pull_request`: opened, reopened, closed (merged or not), ready_for_review
- `pull_request_review`: submitted
- `pull_request_review_comment` and `issue_comment`: created
- `issues`: opened, labeled, closed
- `check_suite` and `workflow_run`: completed, but only when they did not succeed or belong to a PR

To hear about every completed run of a workflow, even a successful one not tied to a PR, list its
name (as in its `name:` line) in `NOTIFY_WORKFLOWS`. For a nightly workflow on `main`:

```sh
NOTIFY_WORKFLOWS=Nightly
```

Its completed runs then send a message whatever the conclusion, including success. `workflow_run`
must still be in `EVENTS` (it is by default), and `check_suite` is not affected.

Pushes to a PR (`synchronize`) are left out because they are too frequent. Everything else gets a
200 and is ignored. `ping` gets 200 and wakes no one.

## Custom sources

Services other than GitHub can wake a bot or project too, as long as they sign their requests with
an HMAC-SHA256 of the raw body in a header: by default the way GitHub does, `sha256=<hex>` (see
[other signature formats](#other-signature-formats) for plain hex). Say a transcription
service should hand finished recordings to `Release Bot`:

```sh
CUSTOM_SOURCES=transcriber
CUSTOM_TRANSCRIBER_SECRET=change-me                          # e.g. from openssl rand -hex 32
CUSTOM_TRANSCRIBER_SIGNATURE_HEADER=X-Transcriber-Signature  # required
CUSTOM_TRANSCRIBER_EVENT_HEADER=X-Transcriber-Event          # optional, goes in the subject
CUSTOM_TRANSCRIBER_DELIVERY_HEADER=X-Transcriber-Delivery    # optional, used to drop retries
CUSTOM_TRANSCRIBER_SIGNATURE_PREFIX=sha256=                  # optional, this is the default
```

Source names use letters, digits and `-`; in the variable names they are upper case with `_`
(`meeting-notes` becomes `CUSTOM_MEETING_NOTES_...`). A source without a secret or signature header
stops the service at startup.

The service posts to `https://<host>/hook/transcriber/bot/Release%20Bot` (or
`.../hook/transcriber/project/web-app`), with the same `ALLOWED_BOTS` and `ALLOWED_PROJECTS` as
GitHub. An unknown source or target gets 404 and a missing or wrong signature 401, as for GitHub.

Each delivery becomes one message, sent right away, with the subject `transcriber: <event>`
(`webhook` without an event header). It names the source, event and delivery id and holds the
payload in a block marked as untrusted. A payload over `PAYLOAD_INLINE_MAX_BYTES`, or one that is
not UTF-8 text, is saved instead to a new file in `PAYLOAD_DIR`, readable only by the service user
(mode 0600), and the message gives its path. `PAYLOAD_DIR` defaults to
`~/.local/state/orca-direct-webhook/payloads` (`%LOCALAPPDATA%\orca-direct-webhook\payloads` on
Windows) and is created with mode 0700. With a delivery header, the same delivery id is sent only
once within `DEDUPE_SECONDS`.

Saved files are deleted after `PAYLOAD_RETENTION_SECONDS` (7 days; `0` keeps them), checked at
startup and then every hour. With `PAYLOAD_DIR_MAX_BYTES`, the oldest are also deleted whenever
the folder's saved files together get larger than that, but never the one just saved. The cleanup
only deletes regular files directly in `PAYLOAD_DIR` named the way the service names them
(`transcriber-20261218T093000Z-<16 hex digits>.json` or `.body`). It does not follow symlinks,
look into subfolders or touch any other file, so the folder can be shared with other files.
We recommend setting `PAYLOAD_DIR_MAX_BYTES` (e.g. `1073741824`, 1 GiB), so a burst of large
payloads cannot fill the disk before the retention cleanup runs.

The signature covers only the body, as with GitHub. Someone who captures a signed request can
replay it after `DEDUPE_SECONDS` or with a new delivery id, and it will be accepted again. Send
custom-source requests over TLS only, so they cannot be captured on the way.

On the sending side, sign the exact bytes you post. In Python:

```python
import hashlib, hmac, json, urllib.request

body = json.dumps({"title": "Weekly sync", "text": "..."}).encode()
signature = "sha256=" + hmac.new(b"change-me", body, hashlib.sha256).hexdigest()
request = urllib.request.Request(
    "https://webhooks.example.com/hook/transcriber/bot/Release%20Bot",
    data=body,
    headers={
        "Content-Type": "application/json",
        "X-Transcriber-Signature": signature,
        "X-Transcriber-Event": "recording.done",
        "X-Transcriber-Delivery": "rec-1234",
    },
)
urllib.request.urlopen(request)
```

### Other signature formats

`CUSTOM_<NAME>_SIGNATURE_PREFIX` is the text before the hex digest in the signature header. Left
unset it is `sha256=`. Set it to another prefix (such as `v1=`) if the sender uses one, or set it
to an empty value (`CUSTOM_<NAME>_SIGNATURE_PREFIX=`) for senders that put only the hex digest in
the header. The digest is always the lower-case hex HMAC-SHA256 of the raw body.

Grafana Alerting, for example, sends the plain hex digest in `X-Grafana-Alerting-Signature`:

```sh
CUSTOM_SOURCES=grafana
CUSTOM_GRAFANA_SECRET=change-me
CUSTOM_GRAFANA_SIGNATURE_HEADER=X-Grafana-Alerting-Signature
CUSTOM_GRAFANA_SIGNATURE_PREFIX=
```

In Grafana, add a contact point with the Webhook integration, set its URL to
`https://<host>/hook/grafana/bot/Release%20Bot` and, under the HMAC signature settings, enter the
same secret and keep the header `X-Grafana-Alerting-Signature`. Leave the timestamp header empty:
with it Grafana signs the timestamp together with the body, which this service does not check.
Grafana sends no event or delivery header, so its messages have the subject `grafana: webhook`.

## Running as a service

The service is one command, `orca-direct-webhook`, configured only through environment variables, so
any service manager can run it. Whatever you use:

- run it as the OS user that runs Orca, so the Orca CLI finds its data;
- set `ORCA_CLI` to the CLI's absolute path, since service managers use a minimal `PATH`;
- keep the secret readable only by that user;
- restart it on failure. On stop it sends the messages it is still holding, so a restart loses
  nothing it has accepted.

On **macOS**, a launchd agent in `~/Library/LaunchAgents` with `ProgramArguments`,
`EnvironmentVariables` and `KeepAlive` does this. On **Windows**, use a service wrapper such as
[NSSM](https://nssm.cc/) or a Task Scheduler task that starts at logon as the Orca user.

### Linux with systemd

A setup that has worked well on a shared host:

**Install** from PyPI into its own venv, pinned to a version. Set `v` to the latest version on
[PyPI](https://pypi.org/project/orca-direct-webhook/) (see also [CHANGELOG.md](CHANGELOG.md)):

```sh
v=<version>   # the latest on PyPI, e.g. from: pip index versions orca-direct-webhook
sudo python3.12 -m venv /opt/orca-direct-webhook/venv
sudo /opt/orca-direct-webhook/venv/bin/pip install "orca-direct-webhook==$v"
```

The systemd unit and the example environment file are not part of the package. Fetch them from the
release you installed, in the same shell so `v` is still set:

```sh
for f in orca-direct-webhook.service orca-direct-webhook.env.example; do
  curl -fsSLO "https://raw.githubusercontent.com/matb/orca-direct-webhook/v$v/deploy/$f"
done
```

**Configure** `/etc/orca-direct-webhook.env` from `orca-direct-webhook.env.example`. It holds
the secret, so make it mode 0600, owned by the service user:

```sh
sudo install -m 600 -o orca -g orca orca-direct-webhook.env.example /etc/orca-direct-webhook.env
```

**Run** with the unit file (`Restart=always`, basic hardening). It runs as the same OS user as
the Orca runtime, so the CLI finds it. systemd sets `HOME` for that user; if the user's home is not
where Orca keeps its data, add `Environment=HOME=...`. Edit `User=` and `ORCA_CLI` to match your host,
then:

```sh
sudo cp orca-direct-webhook.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now orca-direct-webhook
```

**Expose** only the webhook route. Keep the service on `127.0.0.1` and put a TLS reverse proxy in
front that forwards `POST /gh-webhook/*` (and `POST /hook/*` for custom sources) and nothing
else. With Caddy:

```caddy
webhooks.example.com {
	@hook {
		method POST
		path /gh-webhook/* /hook/*
		# remote_ip 203.0.113.10   # optional: your forwarding proxy or GitHub's hook ranges
	}
	handle @hook {
		request_body {
			max_size 10MB
		}
		reverse_proxy 127.0.0.1:8787
	}
	handle {
		respond 404
	}
}
```

The `request_body` limit (10 MB) stops oversized requests at the proxy, just under the default
`MAX_BODY_BYTES` (10 MiB). If your senders only post small payloads, lower `MAX_BODY_BYTES` (and
`max_size`) to match.

GitHub publishes its webhook source ranges under `hooks` at `https://api.github.com/meta`; they change,
so update the list if you restrict by address.

**Check** it:

```sh
curl -s 127.0.0.1:8787/healthz      # ok
journalctl -u orca-direct-webhook -f
```

**Upgrade** by installing the new version and restarting. **Roll back** the same way with the
previous version.

```sh
sudo /opt/orca-direct-webhook/venv/bin/pip install 'orca-direct-webhook==<new version>'
sudo systemctl restart orca-direct-webhook
```

