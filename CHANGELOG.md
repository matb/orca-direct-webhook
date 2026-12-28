# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html): from 1.0.0 on, the configuration
variables and the webhook URL paths only change incompatibly in a new major version.

## [Unreleased]

## [1.3.1] - 2026-12-28

### Fixed

- A GitHub delivery reaches every target it is sent to. GitHub gives one event the same
  `X-GitHub-Delivery` id for every hook it goes to, so with an organization hook to one bot and a
  repository hook to another, the second used to get `200 duplicate` and was never woken. Duplicate
  detection now counts per target (kind and decoded name); a redelivery to the same target is
  still sent once.

## [1.3.0] - 2026-12-28

### Added

- Custom sources: `CUSTOM_<NAME>_SIGNATURE_PREFIX` sets the text expected before the hex
  signature (default `sha256=`, unchanged). An empty value accepts a plain hex HMAC-SHA256, as
  Grafana Alerting sends it; `USAGE.md` has a Grafana contact-point example.
- `NOTIFY_WORKFLOWS`: comma-separated workflow names (case-insensitive) whose completed
  `workflow_run` always sends a message, whatever its conclusion and whether or not it belongs to
  a PR, e.g. a nightly workflow on `main`. Empty by default, so nothing changes; `check_suite` is
  not affected.

### Changed

- Docs: the package, README and repository descriptions now mention custom sources.
  `SECURITY.md` no longer names a version and covers custom-source signatures, payload files
  and delivery dedupe. `USAGE.md` no longer names a version in the install example, explains
  that a captured custom-source request can be replayed, recommends `PAYLOAD_DIR_MAX_BYTES`
  and adds a request body limit to the Caddy example.
- The `main` ruleset also requires the `test (3.15)` check.

### Fixed

- The test for a too-large request body no longer fails at random with a connection reset (seen
  on macOS): it sends only the headers, so the server's early 413 cannot cut off the upload.

## [1.2.0] - 2026-12-18

### Added

- Custom sources: services other than GitHub can wake bots and projects at
  `/hook/<source>/<kind>/<name>`, signed with their own secret (`CUSTOM_SOURCES` and
  `CUSTOM_<NAME>_*`). Each delivery is one message; large payloads are saved to a file only the
  service user can read (`PAYLOAD_INLINE_MAX_BYTES`, `PAYLOAD_DIR`), and retries with the same
  delivery id are sent once (`DEDUPE_SECONDS`). Saved payload files are deleted after
  `PAYLOAD_RETENTION_SECONDS` (default 7 days), and optionally the oldest once the folder exceeds
  `PAYLOAD_DIR_MAX_BYTES`.
- `GH_WEBHOOK_SECRET` is optional when custom sources are configured.

## [1.1.0] - 2026-12-12

### Added

- Python 3.15 is now supported, and CI now also tests Python 3.15.

## [1.0.0] - 2026-12-12

First stable release.

### Added

- Runs on any operating system with Python 3.12 or newer; CI now also tests macOS and Windows,
  and Python 3.14.
- `SECURITY.md` with private vulnerability reporting, `CONTRIBUTING.md` and this changelog.
- Configuration reference and service deployment guide in `USAGE.md`.

### Security

- On Windows, `ORCA_CLI` may not be a `.bat` or `.cmd` file: `cmd.exe` would re-parse text from
  GitHub, such as label names, in the arguments. The service refuses to start with one.

## [0.4.0] - 2026-12-11

First release on PyPI.

### Added

- Webhook endpoints `/gh-webhook/bot/<name>` (wakes an Orca bot) and
  `/gh-webhook/project/<name>` (messages every agent open in an Orca project), restricted to
  `ALLOWED_BOTS` and `ALLOWED_PROJECTS`.
- HMAC-SHA256 signature check over the exact request body, duplicate delivery detection and a
  request size limit (`MAX_BODY_BYTES`).
- Event filter (`EVENTS`) with sensible defaults, and `IGNORE_SENDERS` to drop events from bots
  such as Dependabot.
- Debouncing per target and PR or issue: one message once `DEBOUNCE_SECONDS` (default 10) pass
  without a new event, at most `COALESCE_SECONDS` (default 60) after the first one.
- Text written on GitHub is shortened and passed to the agent inside blocks marked as untrusted.
- `/healthz` endpoint, JSON line logs, and a systemd unit with an example environment file.

[Unreleased]: https://github.com/matb/orca-direct-webhook/compare/v1.3.1...HEAD
[1.3.1]: https://github.com/matb/orca-direct-webhook/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/matb/orca-direct-webhook/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/matb/orca-direct-webhook/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/matb/orca-direct-webhook/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/matb/orca-direct-webhook/compare/v0.4.0...v1.0.0
[0.4.0]: https://github.com/matb/orca-direct-webhook/releases/tag/v0.4.0
