# orca-direct-webhook

Receives GitHub webhooks and wakes Orca bots or agents on the same machine, without Orca Cloud.

> This is an independent helper tool. It is not affiliated with, endorsed by or part of Orca.
> It is meant for setups where events cannot go through Orca Cloud, and the only thing it does
> with Orca is call the local `orca` CLI.

GitHub posts to `https://<host>/gh-webhook/<kind>/<name, URL-encoded>`. The service checks the
signature, keeps the events worth acting on, and sends a message with the local Orca CLI. There are two
kinds of target:

- **bot**: `/gh-webhook/bot/Release%20Bot` wakes that Orca bot:

  ```sh
  orca orchestration send --from orca-direct-webhook --to 'bot:Release Bot' \
    --type handoff --subject '...' --body-file -
  ```

- **project**: `/gh-webhook/project/web-app` mails every agent that is open in that Orca project
  (the name `orca repo list` shows) at the moment the message goes out. It looks them up with
  `orca repo list --json` and `orca worktree ps --json`, then sends each one the same message with
  `--to orca_session_id:<id>`. It never starts an agent: if none is open, the message is dropped
  and logged as `no running agents in project`.

GitHub sends events in bursts (a review brings its comments, a merge brings closed events and check
runs), so events are debounced: for each target and PR or issue, the service waits until
`DEBOUNCE_SECONDS` (10 by default) pass without a new event, then sends everything it collected as one
message. Each new event restarts the wait, up to `COALESCE_SECONDS` (60) after the first one. Any
other path gets 404.

## Quick start

```sh
python3.12 -m venv venv
venv/bin/pip install orca-direct-webhook
GH_WEBHOOK_SECRET=dev ALLOWED_BOTS='Release Bot' ALLOWED_PROJECTS=web-app venv/bin/orca-direct-webhook
curl localhost:8787/healthz   # ok
```

`python -m orca_direct_webhook` works too. Run it as the OS user that runs Orca, so the CLI can reach
it. For a server, see [Deploying as a service](#deploying-as-a-service). Logs are JSON lines on stdout.

The package is on PyPI as [`orca-direct-webhook`](https://pypi.org/project/orca-direct-webhook/).
It has no dependencies outside the standard library and needs Python 3.12 or newer.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `GH_WEBHOOK_SECRET` | required | The secret set on the GitHub webhook. |
| `ALLOWED_BOTS` | empty | Comma-separated bot names, matched exactly. Other bots get 404. |
| `ALLOWED_PROJECTS` | empty | Comma-separated Orca project names as `orca repo list` shows them, matched exactly. Other projects get 404. |
| `ORCA_CLI` | `orca` | Path to the Orca CLI. Use an absolute path under systemd. |
| `ORCA_FROM` | `orca-direct-webhook` | Sender name passed as `--from`. The CLI needs it when run outside an Orca terminal. |
| `LISTEN_HOST` | `127.0.0.1` | Address to listen on. |
| `LISTEN_PORT` | `8787` | Port to listen on. |
| `DEBOUNCE_SECONDS` | `10` | Quiet time before sending: the message for a PR or issue goes out once no new event for it arrived for this long. Each event restarts the wait. `0` sends right away. |
| `COALESCE_SECONDS` | `60` | Upper limit on the wait, counted from the first event for that PR or issue, so a steady stream of events still gets through. |
| `MAX_BODY_BYTES` | 10 MiB | Larger requests get 413. |
| `IGNORE_SENDERS` | empty | GitHub logins whose events are dropped, e.g. `dependabot[bot]`. |
| `EVENTS` | see below | Event filter as `event` or `event:action`, comma-separated. |
| `LOG_LEVEL` | `INFO` | Log level. |

By default these send a message:

- `pull_request`: opened, reopened, closed (merged or not), ready_for_review
- `pull_request_review`: submitted
- `pull_request_review_comment` and `issue_comment`: created
- `issues`: opened, labeled, closed
- `check_suite` and `workflow_run`: completed, but only when they did not succeed or belong to a PR

Pushes to a PR (`synchronize`) are left out because they are too frequent. Everything else gets a
200 and is ignored. `ping` gets 200 and wakes no one.

## GitHub setup

In the organization or repository settings, add a webhook:

- **Payload URL**: `https://webhooks.example.com/gh-webhook/bot/Release%20Bot` (one webhook per bot or project, e.g. `.../gh-webhook/project/web-app`)
- **Content type**: `application/json`
- **Secret**: the value of `GH_WEBHOOK_SECRET`, e.g. from `openssl rand -hex 32`
- **Events**: pull requests, pull request reviews, pull request review comments, issue comments,
  issues, check suites and workflow runs

After saving, *Recent Deliveries* should show the ping answered with `pong`.

## Running behind a proxy

GitHub can call the service directly if it can reach it. Usually you put a TLS reverse proxy (Caddy,
nginx) in front and keep the service on `127.0.0.1`.

It also works behind a webhook forwarding proxy, as long as that proxy:

- forwards the request body byte for byte, since the signature covers the exact bytes;
- keeps the `X-Hub-Signature-256`, `X-GitHub-Event` and `X-GitHub-Delivery` headers;
- can reach `https://<public host>/gh-webhook/<kind>/<name>` over the network.

If the proxy sends each hook to one fixed URL, set up one hook per bot or project.

## Deploying as a service

A setup that has worked well on a shared host:

**Install** from PyPI into its own venv, pinned to a version:

```sh
sudo python3.12 -m venv /opt/orca-direct-webhook/venv
sudo /opt/orca-direct-webhook/venv/bin/pip install 'orca-direct-webhook==0.1.0'
```

The unit file and env example live in [`deploy/`](deploy/) in this repository; they are not part of
the package.

**Configure** `/etc/orca-direct-webhook.env` from `deploy/orca-direct-webhook.env.example`. It holds
the secret, so make it mode 0600, owned by the service user:

```sh
sudo install -m 600 -o orca -g orca deploy/orca-direct-webhook.env.example /etc/orca-direct-webhook.env
```

**Run** with the unit in `deploy/` (`Restart=always`, basic hardening). It runs as the same OS user as
the Orca runtime, so the CLI finds it. systemd sets `HOME` for that user; if the user's home is not
where Orca keeps its data, add `Environment=HOME=...`. Edit `User=` and `ORCA_CLI` to match your host,
then:

```sh
sudo cp deploy/orca-direct-webhook.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now orca-direct-webhook
```

**Expose** only the webhook route. Keep the service on `127.0.0.1` and put a TLS reverse proxy in
front that forwards `POST /gh-webhook/*` and nothing else. With Caddy:

```caddy
webhooks.example.com {
	@hook {
		method POST
		path /gh-webhook/*
		# remote_ip 203.0.113.10   # optional: your forwarding proxy or GitHub's hook ranges
	}
	handle @hook {
		reverse_proxy 127.0.0.1:8787
	}
	handle {
		respond 404
	}
}
```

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
sudo /opt/orca-direct-webhook/venv/bin/pip install 'orca-direct-webhook==0.2.0'
sudo systemctl restart orca-direct-webhook
```

Pending wakes are sent before the service stops, so a restart loses nothing it has already accepted.

**Rotate the secret** by generating a new one (`openssl rand -hex 32`), writing it to the env file,
restarting the service and then updating the secret on every GitHub webhook that points here.
Deliveries in between fail with 401; redeliver them from *Recent Deliveries* once both sides match.

## Security notes

- Every request must carry a valid signature for its exact body, or it gets 401.
- Only bots in `ALLOWED_BOTS` and projects in `ALLOWED_PROJECTS` can be reached. Their names are
  not secret; the webhook secret is.
- Titles, descriptions and comments come from anyone who can write on GitHub. They are shortened and
  sent inside blocks marked as untrusted, so the agent treats them as data rather than instructions.
- The CLI is run without a shell. Logs never contain the secret or payloads.
- Keep the env file readable only by the service user (mode 0600).

## Development

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python -m build      # sdist and wheel in dist/
```

To try it without waking a real bot, set `ORCA_CLI` to a script that just records its input.

`main` is protected: changes go in through pull requests, and CI (tests on Python 3.12 and 3.13, plus
a package build) must pass. The ruleset is kept in
[`.github/rulesets/main.json`](.github/rulesets/main.json); to (re)apply it:

```sh
gh api -X POST repos/matb/orca-direct-webhook/rulesets --input .github/rulesets/main.json
```

## Releasing

1. In a pull request, bump `__version__` in `src/orca_direct_webhook/__init__.py` and merge it.
2. Run the **Release** workflow on `main` (*Actions → Release → Run workflow*, or
   `gh workflow run release.yml --ref main`).

The workflow runs CI, refuses a version that is already tagged or on PyPI, publishes the build to
PyPI with trusted publishing, then tags `v<version>` and creates a GitHub release with the files.

One-time setup: on PyPI, add a trusted publisher for owner `matb`, repository
`orca-direct-webhook`, workflow `release.yml`, environment `pypi` (as a *pending publisher* before the
first release). In the GitHub repository settings, create the environment `pypi`, optionally
limited to the `main` branch and with required reviewers.

## License

MIT, see [LICENSE](LICENSE).
