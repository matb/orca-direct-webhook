# Using orca-direct-webhook

See the [README](README.md) for what the service does and a quick start.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `GH_WEBHOOK_SECRET` | required | The secret set on the GitHub webhook. |
| `ALLOWED_BOTS` | empty | Comma-separated bot names, matched exactly. Other bots get 404. |
| `ALLOWED_PROJECTS` | empty | Comma-separated Orca project names as `orca repo list` shows them, matched exactly. Other projects get 404. |
| `ORCA_CLI` | `orca` | Path to the Orca CLI. Use an absolute path when a service manager runs it. On Windows it must be an `.exe`: `.bat` and `.cmd` files are refused, because `cmd.exe` would re-parse text from GitHub. |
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

**Install** from PyPI into its own venv, pinned to a version. Set `v` to the release you want;
1.1.0 is current as of this writing, and [CHANGELOG.md](CHANGELOG.md) lists the latest:

```sh
v=1.1.0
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
sudo /opt/orca-direct-webhook/venv/bin/pip install 'orca-direct-webhook==<new version>'
sudo systemctl restart orca-direct-webhook
```

