# uv-aide

`uv-aide` provides fast, curated Python dependency suggestions for `uv`.

This initial release includes a small offline package catalog and a CLI suitable
for both developers and future shell-completion adapters. Suggestions use a
cached prefix trie with precomputed matches at each node.

## Development

```console
uv sync
uv run uv-aide suggest al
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
