# Security

## Reporting a vulnerability

Do not open a public issue for a security problem.

Use GitHub's private vulnerability reporting for this repository.

We will acknowledge the report, assess the impact, and tell you when a fix is
released.

## Local operation

Skylls runs on the machine that installs it. The UI companion binds to loopback
only. The MCP server is read-only until write mode is turned on. Usage mining
is off unless you pass `--enable-usage`.

Do not commit API keys or other secrets. Put them in a local `.env` file, which
is gitignored. `.env.example` lists the names and dummy values.


## Known limitations

Skylls reads untrusted folders, so it cannot be zero-risk.

Write mode trusts the agent within the path_guard rules.

The optional fastembed extra downloads its model on first use.

The plugin trusts the GitHub repository and the release tag it is pinned to.

The threat model assumes no hostile process is running as the same user.
