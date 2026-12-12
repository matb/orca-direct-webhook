# orca-direct-webhook

[![CI](https://github.com/matb/orca-direct-webhook/actions/workflows/ci.yml/badge.svg)](https://github.com/matb/orca-direct-webhook/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/orca-direct-webhook)](https://pypi.org/project/orca-direct-webhook/)
[![Python](https://img.shields.io/pypi/pyversions/orca-direct-webhook)](https://pypi.org/project/orca-direct-webhook/)
[![License: MIT](https://img.shields.io/pypi/l/orca-direct-webhook)](https://github.com/matb/orca-direct-webhook/blob/main/LICENSE)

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
it. Logs are JSON lines on stdout.

The package is on PyPI as [`orca-direct-webhook`](https://pypi.org/project/orca-direct-webhook/).
It has no dependencies outside the standard library and needs Python 3.12 or newer.

## Configuration

The service is configured with environment variables. To start, you need `GH_WEBHOOK_SECRET` and
`ALLOWED_BOTS` and/or `ALLOWED_PROJECTS`. All variables, the default event filter and how to run it
as a systemd service are in
[USAGE.md](https://github.com/matb/orca-direct-webhook/blob/main/USAGE.md).

## GitHub setup

In the organization or repository settings, add a webhook:

- **Payload URL**: `https://webhooks.example.com/gh-webhook/bot/Release%20Bot` (one webhook per bot or project, e.g. `.../gh-webhook/project/web-app`)
- **Content type**: `application/json`
- **Secret**: the value of `GH_WEBHOOK_SECRET`, e.g. from `openssl rand -hex 32`
- **Events**: pull requests, pull request reviews, pull request review comments, issue comments,
  issues, check suites and workflow runs

After saving, *Recent Deliveries* should show the ping answered with `pong`.

## Security notes

To report a vulnerability, see [SECURITY.md](https://github.com/matb/orca-direct-webhook/blob/main/SECURITY.md).

- Every request must carry a valid signature for its exact body, or it gets 401.
- Only bots in `ALLOWED_BOTS` and projects in `ALLOWED_PROJECTS` can be reached. Their names are
  not secret; the webhook secret is.
- Titles, descriptions and comments come from anyone who can write on GitHub. They are shortened and
  sent inside blocks marked as untrusted, so the agent treats them as data rather than instructions.
- The CLI is run without a shell. Logs never contain the secret or payloads.
- If you keep the secret in a file, make it readable only by the user that runs the service (mode 0600).

## Development

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python -m build      # sdist and wheel in dist/
```

To try it without waking a real bot, set `ORCA_CLI` to a script that just records its input.

Contributions are welcome: see [CONTRIBUTING.md](https://github.com/matb/orca-direct-webhook/blob/main/CONTRIBUTING.md). Changes are listed
in [CHANGELOG.md](https://github.com/matb/orca-direct-webhook/blob/main/CHANGELOG.md).

## License

MIT, see [LICENSE](https://github.com/matb/orca-direct-webhook/blob/main/LICENSE).
