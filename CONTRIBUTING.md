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
arguments and standard input.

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

Maintainers release from `main` by bumping `__version__` in `src/orca_direct_webhook/__init__.py`
and running the Release workflow, which publishes to PyPI and creates the GitHub release.

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
