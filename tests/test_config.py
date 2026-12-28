import pytest

from orca_direct_webhook.config import Config, ConfigError, check_cli


def test_requires_secret():
    with pytest.raises(ConfigError):
        Config.from_env({})
    with pytest.raises(ConfigError):
        Config.from_env({"GH_WEBHOOK_SECRET": "  "})


def test_defaults():
    cfg = Config.from_env({"GH_WEBHOOK_SECRET": "hunter2-secret"})
    assert cfg.allowed_bots == frozenset()
    assert cfg.allowed_projects == frozenset()
    assert cfg.orca_cli == "orca"
    assert cfg.orca_from == "orca-direct-webhook"
    assert (cfg.listen_host, cfg.listen_port) == ("127.0.0.1", 8787)
    assert cfg.debounce_seconds == 10
    assert cfg.coalesce_seconds == 60
    assert cfg.max_body_bytes == 10 * 1024 * 1024
    assert "pull_request" in cfg.events
    assert cfg.notify_workflows == frozenset()
    assert "hunter2" not in repr(cfg)


def test_notify_workflows_trimmed_and_lower_case():
    env = {"GH_WEBHOOK_SECRET": "x", "NOTIFY_WORKFLOWS": " Nightly , Release Build,, "}
    assert Config.from_env(env).notify_workflows == {"nightly", "release build"}


def test_parses_values():
    cfg = Config.from_env(
        {
            "GH_WEBHOOK_SECRET": "x",
            "ALLOWED_BOTS": "Release Bot, Other: Bot ,",
            "ORCA_CLI": "/opt/orca",
            "ALLOWED_PROJECTS": "web-app, api ",
            "ORCA_FROM": "github-hooks",
            "LISTEN_HOST": "::1",
            "LISTEN_PORT": "9000",
            "DEBOUNCE_SECONDS": "2",
            "COALESCE_SECONDS": "1.5",
            "IGNORE_SENDERS": "Dependabot[bot],renovate[bot]",
            "EVENTS": "issues,pull_request:opened",
            "MAX_BODY_BYTES": "1000",
        }
    )
    assert cfg.allowed_bots == {"Release Bot", "Other: Bot"}
    assert cfg.orca_cli == "/opt/orca"
    assert cfg.allowed_projects == {"web-app", "api"}
    assert cfg.orca_from == "github-hooks"
    assert cfg.listen_port == 9000
    assert cfg.max_body_bytes == 1000
    assert cfg.debounce_seconds == 2
    assert cfg.coalesce_seconds == 1.5
    assert cfg.ignore_senders == {"dependabot[bot]", "renovate[bot]"}
    assert cfg.events == {"issues": None, "pull_request": frozenset({"opened"})}


@pytest.mark.parametrize(
    "key,value",
    [
        ("LISTEN_PORT", "abc"),
        ("LISTEN_PORT", "70000"),
        ("COALESCE_SECONDS", "-1"),
        ("DEBOUNCE_SECONDS", "-1"),
        ("DEBOUNCE_SECONDS", "soon"),
        ("DEBOUNCE_SECONDS", "inf"),
        ("DEBOUNCE_SECONDS", "nan"),
        ("EVENTS", "bad token!"),
        ("MAX_BODY_BYTES", "0"),
        ("MAX_BODY_BYTES", "x"),
    ],
)
def test_rejects_bad_values(key, value):
    with pytest.raises(ConfigError):
        Config.from_env({"GH_WEBHOOK_SECRET": "x", key: value})


@pytest.mark.parametrize("cli", ["orca.cmd", r"C:\\Tools\\orca.BAT"])
def test_batch_file_cli_is_refused_on_windows(cli):
    with pytest.raises(ConfigError, match="batch file"):
        check_cli(cli, platform="nt")


@pytest.mark.parametrize("cli", ["orca", r"C:\\Tools\\orca.exe"])
def test_executable_cli_is_accepted_on_windows(cli):
    assert check_cli(cli, platform="nt") == cli


def test_batch_file_cli_is_fine_elsewhere():
    assert check_cli("orca.cmd", platform="posix") == "orca.cmd"
