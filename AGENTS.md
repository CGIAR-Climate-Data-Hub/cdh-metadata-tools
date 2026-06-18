# AGENTS.md

Tools for building and converting between CDH metadata formats.

## Setup

```sh
uv sync          # install deps (incl. dev group)
prek install     # install git hooks
```

## Commands

```sh
uv run metadata-tools   # run the CLI
uv run pytest           # run tests
uv run ruff check       # lint
uv run ruff format      # format
uv run ty check         # type check
prek run --all-files    # run all pre-commit hooks
```

## Conventions

- Python >=3.12, managed with `uv` — add deps via `uv add`, never edit lockfile by hand.
- Lint/format with `ruff`, type-check with `ty`. Fix what they flag before committing.
- Source lives in `src/cdh_metadata_tools/`.
- `prek` runs hooks on commit; keep it green.
