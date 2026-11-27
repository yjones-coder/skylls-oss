# Contributing

Changes land through pull requests and are reviewed before they are merged.

## Work locally

1. Fork the repository and clone your fork.
2. Create a branch from the default branch.
3. Install the development extras and run the tests:

```bash
pip install -e ".[dev]"
python3 -m pytest -q
cd ui && npm install && npm run test && npm run build
```

Some tests create temporary git repositories. If git reports that the author
identity is unknown, set these environment variables for the test run only.
Do not set a global git identity for this:

```bash
export GIT_AUTHOR_NAME=skylls-tests
export GIT_AUTHOR_EMAIL=skylls-tests@example.com
export GIT_COMMITTER_NAME=skylls-tests
export GIT_COMMITTER_EMAIL=skylls-tests@example.com
python3 -m pytest -q
```

4. Open a pull request against the default branch. Say what changed and why.
5. Wait for review. Do not merge your own unreviewed change.

## Style

Public wording uses plain British English. Do not use em dashes. Keep the core
deterministic: no API key on the default path.

## Issues

Use GitHub issues for bugs and proposals. Search first. Include the command
you ran, the expected result, and what happened instead.
