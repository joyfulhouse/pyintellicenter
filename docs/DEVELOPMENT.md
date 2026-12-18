# Development

How to set up a development environment for pyintellicenter.

## Prerequisites

- Python 3.13+ and [`uv`](https://docs.astral.sh/uv/).

## Setup

```bash
git clone https://github.com/joyfulhouse/pyintellicenter.git
cd pyintellicenter
uv sync --extra dev
```

## Quality Checks

```bash
uv run pytest                              # tests
uv run pytest --cov=src/pyintellicenter   # tests with coverage
uv run ruff check                          # lint
uv run ruff format                         # format
uv run mypy src/pyintellicenter            # type check
```

Full validation (run before every pull request):

```bash
uv run ruff check --fix . && uv run ruff format . && uv run mypy src/pyintellicenter && uv run pytest tests/
```

See
[CONTRIBUTING](https://github.com/joyfulhouse/.github/blob/main/CONTRIBUTING.md)
for the contribution workflow.

## Access and permission evidence

See [Access capabilities](ACCESS_CAPABILITIES.md) before collecting permission or
remote-inventory evidence. Synthetic tests verify scoped diagnostic protection;
they do not validate device authorization or access-management support.

## Testing Against Real Hardware

A live integration test helper lives in `scripts/test_discovery_live.py`. Set
your controller's IP in the script (or pass it as an argument) and run:

```bash
uv run python scripts/test_discovery_live.py
```

## Releasing

1. Bump the version in `pyproject.toml`, `src/pyintellicenter/__init__.py` and
   `uv.lock` (`uv lock`).
2. Update `CHANGELOG.md` — move `[Unreleased]` items under a new versioned section,
   add the date, and update the compare links footer.
3. Merge the release PR, then publish a GitHub release whose tag is exactly
   `v<version>` on the merge commit (mark betas such as `0.5.0b2` as a pre-release).
4. Publishing the release runs `publish.yml`: it first runs
   `scripts/check_release_version.py -- "$RELEASE_TAG"`, which fails the run unless the
   tag is `v` + `project.version` and `__version__` agrees, then builds and publishes
   to TestPyPI and PyPI with attestations.
