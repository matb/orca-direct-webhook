# Security policy

## Supported versions

Only the latest release on [PyPI](https://pypi.org/project/orca-direct-webhook/) gets security fixes.
Fixes are released as a new version; there are no backports.

| Version | Supported |
| --- | --- |
| 0.4.x (latest) | yes |
| < 0.4 | no |

## Reporting a vulnerability

Please do **not** open a public issue, pull request or discussion for a security problem.

Report it privately through GitHub: on the repository's **Security** tab, choose
**Report a vulnerability** (or open
<https://github.com/matb/orca-direct-webhook/security/advisories/new>).

Include what you can of:

- the version you tested and how it was configured (leave out your real secret);
- the request or payload that triggers the problem, and what happens;
- what an attacker gains, e.g. waking a bot or project that is not allowed, getting past the
  signature check, or getting text into the message sent to an agent outside the untrusted blocks.

This is a project maintained in spare time. You can expect a first answer within 7 days. Once a fix
is released, the advisory is published and you are credited, unless you prefer not to be.

## Scope

In scope: this package's code, i.e. signature checking, request routing and limits, event filtering,
debouncing, how messages are built, and how the Orca CLI is called.

Out of scope: Orca itself and its CLI, GitHub, your reverse proxy, and problems that need someone
who already has the webhook secret or can run commands as the service user.
