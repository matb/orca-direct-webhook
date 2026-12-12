# Contributing

Thanks for taking the time to help. Bug reports, fixes and small, focused features are welcome.

- **Bugs and ideas**: open an [issue](https://github.com/matb/orca-direct-webhook/issues/new/choose).
  For larger changes, please open an issue first so we can agree on the approach.
- **Security problems**: do not open an issue; follow [SECURITY.md](SECURITY.md).

## Development setup

You need Python 3.12 or newer. The package has no runtime dependencies.

```sh
git clone https://github.com/matb/orca-direct-webhook.git
cd orca-direct-webhook
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Before you push, run what CI runs:

```sh
.venv/bin/ruff check .
.venv/bin/ruff format --check .     # `ruff format .` fixes it
.venv/bin/pytest
.venv/bin/python -m build && .venv/bin/twine check --strict dist/*
```

To try the service without waking a real bot, set `ORCA_CLI` to a script that only records its
arguments and standard input. On Windows it has to be an `.exe`, because `.bat` and `.cmd` files
are refused.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep the change focused; add or update tests for any change in behavior.
3. Update `README.md` or `USAGE.md` if users will notice the change, and add a line under
   `Unreleased` in `CHANGELOG.md`.
4. Open the pull request against `main`. CI (tests on all supported Python versions and a package
   build) must pass, and pull requests are squash-merged.

New dependencies, at runtime or for development, need a good reason: the service is meant to run
with nothing but the standard library.

## Releases

Maintainers release from `main`:

1. In a pull request, set `__version__` in `src/orca_direct_webhook/__init__.py`, turn the
   `Unreleased` section of `CHANGELOG.md` into `## [<version>] - <YYYY-MM-DD>`, and add a new empty
   `## [Unreleased]` section above it. At the bottom, point
   `[Unreleased]: https://github.com/matb/orca-direct-webhook/compare/v<version>...HEAD` at the new
   version and add `[<version>]: https://github.com/matb/orca-direct-webhook/compare/v<previous>...v<version>`.
2. After merging, run the Release workflow. It refuses to run if the version is already released
   or its changelog entry has no date. It publishes to PyPI, then tags `v<version>` and creates the
   GitHub release with that version's changelog section as the notes.

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
