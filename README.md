# orca-direct-webhook

[![CI](https://github.com/matb/orca-direct-webhook/actions/workflows/ci.yml/badge.svg)](https://github.com/matb/orca-direct-webhook/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/orca-direct-webhook)](https://pypi.org/project/orca-direct-webhook/)
[![Python](https://img.shields.io/pypi/pyversions/orca-direct-webhook)](https://pypi.org/project/orca-direct-webhook/)
[![License: MIT](https://img.shields.io/pypi/l/orca-direct-webhook)](https://github.com/matb/orca-direct-webhook/blob/main/LICENSE)

Receives signed webhooks from GitHub and custom sources and wakes local Orca bots and agents,
without Orca Cloud. A small service with no dependencies outside the Python standard library.

*An independent project: not affiliated with, endorsed by or part of Orca. Its only contact with
Orca is calling the local `orca` CLI.*

## Requirements

- Python 3.12 or newer, on any operating system (tested on Linux, macOS and Windows)
- The Orca CLI on the same machine, used by the same OS user
- An HTTPS URL that GitHub can reach, usually a TLS reverse proxy in front of the service

## Quick start

Install it with [pipx](https://pipx.pypa.io/), or with `pip` into a virtual environment:

```sh
pipx install orca-direct-webhook
```

Start it with a secret and the bots or projects it may wake. On Linux and macOS:

```sh
GH_WEBHOOK_SECRET=dev ALLOWED_BOTS='Release Bot' ALLOWED_PROJECTS=web-app orca-direct-webhook
```

On Windows (PowerShell):

```powershell
$env:GH_WEBHOOK_SECRET = 'dev'; $env:ALLOWED_BOTS = 'Release Bot'; $env:ALLOWED_PROJECTS = 'web-app'
orca-direct-webhook
```

`curl http://localhost:8787/healthz` answers `ok`. `python -m orca_direct_webhook` works too, and
logs are JSON lines on stdout. Run it as the OS user that runs Orca, so the CLI can reach it, then
point a GitHub webhook at it as described under GitHub setup below. To keep it running as a
service, see [USAGE.md](https://github.com/matb/orca-direct-webhook/blob/main/USAGE.md#running-as-a-service).

## How it works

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

Other services can wake the same bots and projects too: a custom source such as a transcription
service posts to `/hook/<source>/<kind>/<name>`, signed with its own secret, and each delivery
becomes one message with its payload. See
[USAGE.md](https://github.com/matb/orca-direct-webhook/blob/main/USAGE.md#custom-sources).

Any other path gets 404.

GitHub sends events in bursts (a review brings its comments, a merge brings closed events and check
runs), so events are debounced: for each target and PR or issue, the service waits until
`DEBOUNCE_SECONDS` (10 by default) pass without a new event, then sends everything it collected as one
message. Each new event restarts the wait, up to `COALESCE_SECONDS` (60) after the first one.

## Configuration

The service is configured with environment variables. To start, you need `GH_WEBHOOK_SECRET` and
`ALLOWED_BOTS` and/or `ALLOWED_PROJECTS`. All variables, the default event filter and how to run it
as a service are in
[USAGE.md](https://github.com/matb/orca-direct-webhook/blob/main/USAGE.md).

## GitHub setup

In the organization or repository settings, add a webhook:

- **Payload URL**: `https://webhooks.example.com/gh-webhook/bot/Release%20Bot` (one webhook per bot or project, e.g. `.../gh-webhook/project/web-app`)
- **Content type**: `application/json`
- **Secret**: the value of `GH_WEBHOOK_SECRET`, e.g. from `openssl rand -hex 32`
- **Events**: pull requests, pull request reviews, pull request review comments, issue comments,
  issues, check suites and workflow runs

After saving, *Recent Deliveries* should show the ping answered with `pong`.

## Security

To report a vulnerability, see [SECURITY.md](https://github.com/matb/orca-direct-webhook/blob/main/SECURITY.md).

- Every request must carry a valid signature for its exact body, or it gets 401.
- Only bots in `ALLOWED_BOTS` and projects in `ALLOWED_PROJECTS` can be reached. Their names are
  not secret; the webhook secret is.
- Titles, descriptions and comments come from anyone who can write on GitHub. They are shortened and
  sent inside blocks marked as untrusted, so the agent treats them as data rather than instructions.
- The CLI is run without a shell. Logs never contain the secret or payloads.
- If you keep the secret in a file, make it readable only by the user that runs the service (mode 0600).

## Contributing

Bug reports and pull requests are welcome. [CONTRIBUTING.md](https://github.com/matb/orca-direct-webhook/blob/main/CONTRIBUTING.md)
has the development setup, and [CHANGELOG.md](https://github.com/matb/orca-direct-webhook/blob/main/CHANGELOG.md)
lists the changes in each release.

## License

MIT, see [LICENSE](https://github.com/matb/orca-direct-webhook/blob/main/LICENSE).
