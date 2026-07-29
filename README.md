# uv-add-complete

`uv-add-complete` provides fast, curated Python dependency suggestions and shell
completion for `uv add`.

This initial release includes a small offline package catalog and a CLI suitable
for both developers and future shell-completion adapters. Suggestions use a
cached prefix trie with precomputed matches at each node.

## Install

```console
uv tool install uv-add-complete
uvpy init --yes
```

Restart your shell, then complete dependencies while writing `uv add` commands:

```console
uv add fast<Tab> py<Tab>
```

## Development

```console
uv sync
uv run uv-aide suggest al
uv run uvpy init --shell powershell --dry-run
uv run pytest
uv run ruff check .
```

## CLI

Show rich suggestions:

```console
uv-aide suggest fast
```

Return package names for shell integrations:

```console
uv-aide suggest fast --format names
```

Return structured output:

```console
uv-aide suggest fast --format json
```

List the complete curated catalog:

```console
uv-aide packages
```
