# orca-direct-webhook

Receives GitHub webhooks and wakes an Orca bot on the same machine, without Orca Cloud.

> This is an independent helper tool. It is not affiliated with, endorsed by or part of Orca.
> It is meant for setups where events cannot go through Orca Cloud, and the only thing it does
> with Orca is call the local `orca` CLI.

GitHub posts to `https://<host>/gh-webhook/<bot name>`, for example `/gh-webhook/Release%20Bot`.
The service checks the signature, keeps the events worth acting on, and runs:

```sh
orca orchestration send --to 'bot:Release Bot' --type handoff --subject '...' --body-file -
```

Events about the same PR or issue that arrive close together are sent as one message.

## Quick start

```sh
python3.12 -m venv venv
venv/bin/pip install git+https://github.com/matb/orca-direct-webhook.git
GH_WEBHOOK_SECRET=dev ALLOWED_BOTS='Release Bot' venv/bin/orca-direct-webhook
curl localhost:8787/healthz   # ok
```

`python -m orca_direct_webhook` works too. Run it as the OS user that runs Orca, so the CLI can reach
it. For a server, use the systemd unit in `deploy/` with an env file based on
`deploy/orca-direct-webhook.env.example`. Logs are JSON lines on stdout.

For development: `pip install -e '.[dev]'`, then `pytest` and `ruff check .`. To try it without
waking a real bot, set `ORCA_CLI` to a script that just records its input.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `GH_WEBHOOK_SECRET` | required | The secret set on the GitHub webhook. |
| `ALLOWED_BOTS` | empty | Comma-separated bot names, matched exactly. Other names get 404; empty refuses all. |
| `ORCA_CLI` | `orca` | Path to the Orca CLI. Use an absolute path under systemd. |
| `LISTEN_HOST` | `127.0.0.1` | Address to listen on. |
| `LISTEN_PORT` | `8787` | Port to listen on. |
| `COALESCE_SECONDS` | `20` | How long to collect events for one PR or issue before waking the bot. |
| `MAX_BODY_BYTES` | 10 MiB | Larger requests get 413. |
| `IGNORE_SENDERS` | empty | GitHub logins whose events are dropped, e.g. `dependabot[bot]`. |
| `EVENTS` | see below | Event filter as `event` or `event:action`, comma-separated. |
| `LOG_LEVEL` | `INFO` | Log level. |

By default these wake the bot:

- `pull_request`: opened, reopened, closed (merged or not), ready_for_review
- `pull_request_review`: submitted
- `pull_request_review_comment` and `issue_comment`: created
- `issues`: opened, labeled, closed
- `check_suite` and `workflow_run`: completed, but only when they did not succeed or belong to a PR

Pushes to a PR (`synchronize`) are left out because they are too frequent. Everything else gets a
200 and is ignored. `ping` gets 200 and wakes no one.

## GitHub setup

In the organization or repository settings, add a webhook:

- **Payload URL**: `https://webhooks.example.com/gh-webhook/Release%20Bot` (one webhook per bot)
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
- can reach `https://<public host>/gh-webhook/<bot>` over the network.

If the proxy sends each hook to one fixed URL, set up one hook per bot.

## Security notes

- Every request must carry a valid signature for its exact body, or it gets 401.
- Only bots in `ALLOWED_BOTS` can be woken. Bot names are not secret; the webhook secret is.
- Titles, descriptions and comments come from anyone who can write on GitHub. They are shortened and
  sent inside blocks marked as untrusted, so the bot treats them as data rather than instructions.
- The CLI is run without a shell. Logs never contain the secret or payloads.
- Keep the env file readable only by root and the service user.
