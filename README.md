# `UV-AIDE` // `uv-add-complete`

![PyPI](https://img.shields.io/pypi/v/uv-add-complete?style=flat-square&label=PYPI&labelColor=0d130e&color=5f875f)
![Python](https://img.shields.io/pypi/pyversions/uv-add-complete?style=flat-square&label=PYTHON&labelColor=0d130e&color=4a6b4a)
![Smoke](https://img.shields.io/github/actions/workflow/status/kavangajera/uv-aide/smoke.yml?branch=master&style=flat-square&label=CI%20SMOKE&labelColor=0d130e&color=73a873)
![License](https://img.shields.io/badge/LICENSE-MIT-5f875f?style=flat-square&labelColor=0d130e)
![Catalog](https://img.shields.io/badge/CATALOG-1%2C500%2B%20PKGS-87af5f?style=flat-square&labelColor=0d130e)
![Dependencies](https://img.shields.io/badge/DEPS-ZERO-87d787?style=flat-square&labelColor=0d130e)

> **Tactical dependency radar for `uv add`.** Press `Tab`, lock onto the right package, drop it straight into your command line.

![UV-AIDE Tactical Green HUD](https://raw.githubusercontent.com/kavangajera/uv-aide/master/docs/assets/completion-ui.png)

---

## `[ 01 // MISSION ]`

`uv` installs packages in milliseconds, but remembering exact dependency names breaks flow:

```console
uv add py<Tab>
uv add lan<Tab>
```

`uv-add-complete` intercepts `uv add` right in your shell and launches a **zero-dependency, offline Tactical Phosphor HUD** backed by a pre-indexed trie of **1,500+ curated Python packages** — complete with distinct per-category colors, single-column tactical icons, wrapped descriptions, and live `uv add <pkg>` / PyPI previews.

## `[ 02 // CAPABILITIES ]`

- **Direct `uv add <Tab>` HUD** — enabled by default via `uvpy init --yes` on Zsh and PowerShell (opt out with `--no-tab-ui`).
- **Bulletproof navigation** — unbuffered POSIX escape handling (`↑` / `↓`, `j` / `k`, `Tab` / `Shift+Tab`, `Home` / `End`, `Enter` to lock, `Esc` / `q` / `Ctrl-C` to abort).
- **31 color-coded categories with unique icons** — scan `data`, `ai`, `vector`, `security`, `web`, `testing`, `configuration`, and more at a glance.
- **Zero-dependency & offline** — runs on Python stdlib with a bundled JSON catalog; zero network calls on every `Tab` press.
- **Cross-shell & CI-friendly** — PowerShell, `pwsh`, Zsh, Bash, and Fish support; automatically strips ANSI codes when piped, when `TERM=dumb`, or when `NO_COLOR` is set.

## `[ 03 // FIELD DEPLOYMENT ]`

### Global install (recommended)

```console
uv tool install --force "uv-add-complete>=0.1.9"
uvpy init --yes
```

Restart your shell, then type:

```console
uv add py<Tab>
```

### Project-local install

```console
uv add "uv-add-complete>=0.1.9"
uv run uvpy init --yes
```

### Shell targeting

```console
uvpy init --shell zsh --yes
uvpy init --shell powershell --yes
uvpy init --shell pwsh --yes
uvpy init --shell bash --yes
uvpy init --shell fish --yes
```

Prefer plain native shell completion without the full HUD picker?

```console
uvpy init --yes --no-tab-ui
```

## `[ 04 // TACTICAL HUD CONTROLS ]`

| Key | Action |
|---|---|
| `↓` / `j` / `Tab` / `Ctrl-N` | Next target |
| `↑` / `k` / `Shift+Tab` / `Ctrl-P` | Previous target |
| `Home` / `End` | Jump to first / last target |
| `Enter` | Lock target and insert into `uv add` |
| `Esc` / `q` / `Ctrl-C` | Abort cleanly |

## `[ 05 // CATEGORY RADAR LEGEND ]`

Every catalog category renders with its own distinct ANSI 256-color and single-column tactical glyph (strictly aligned inside terminal box borders):

| Badge | Role | Badge | Role | Badge | Role |
|---|---|---|---|---|---|
| `[◆ ai]` | AI & LLM frameworks | `[▤ data]` | DataFrames & ETL | `[❖ security]` | Auth & crypto |
| `[◈ ml]` | Machine learning | `[≡ database]` | SQL & ORMs | `[◐ observability]` | Tracing & telemetry |
| `[✦ nlp]` | Language tooling | `[⌖ search]` | Search engines | `[✧ testing]` | Test suites |
| `[△ vector]` | Vector databases | `[◎ web]` | Web & APIs | `[▪ configuration]` | Settings & env |
| `[∆ scientific]` | Scientific compute | `[⇄ networking]` | HTTP & sockets | `[❯ cli]` | Terminal CLIs |
| `[⊕ geospatial]` | Maps & GIS | `[▲ cloud]` | Cloud SDKs | `[↻ workflow]` | Orchestration |

Plus `docs [☰]`, `evaluation [✓]`, `quality [★]`, `integration [⊞]`, `visualization [◢]`, `apps [▣]`, `packaging [▫]`, `media [▷]`, `finance [¤]`, `blockchain [◇]`, `scraping [↓]`, `utility [∙]`, and `general [○]`.

## `[ 06 // SHELL MATRIX ]`

| Shell | Default `uv add <Tab>` Experience |
|---|---|
| **Zsh** | Full Tactical Phosphor HUD via ZLE (`--no-tab-ui` uses green `complist` menu) |
| **PowerShell / `pwsh`** | Tactical green `PSReadLine` HUD with VT 256-color + PS 5.1 fallback |
| **Bash** | Native `COMPREPLY` package completion |
| **Fish** | Native described completion (`category: summary`) |

## `[ 07 // CLI COMMANDS ]`

```console
uvpy add py --list                            # Framed tactical intel table
uvpy add py                                   # Interactive picker standalone
uvpy _complete add fast --format names        # Plain names for scripts
uvpy _complete add fast --format json         # Structured JSON metadata
uv-aide suggest lang --limit 10               # Prefix query from catalog
uv-aide packages                              # List entire offline catalog
```

## `[ 08 // OFFLINE INTEL CATALOG ]`

Stored at `src/uv_aide/data/packages.json`:

```json
{
  "name": "fastapi",
  "summary": "FastAPI framework, high performance, easy to learn, fast to code, ready for production",
  "category": "web",
  "project_url": "https://pypi.org/project/fastapi/"
}
```

## `[ 09 // DEVELOPMENT & RELEASE ]`

```console
uv sync
uv run pytest
uv run ruff check .
uv build
```

Releases publish to PyPI automatically via GitHub Actions + Trusted Publishing:

```console
uv version 0.1.9
git add .
git commit -m "feat(ui): fix arrow navigation, add category icons and colors"
git push
gh release create v0.1.9 --title "v0.1.9" --notes "Release notes"
```

## `[ 10 // LINKS ]`

- **PyPI** — [pypi.org/project/uv-add-complete](https://pypi.org/project/uv-add-complete/)
- **Source** — [github.com/kavangajera/uv-aide](https://github.com/kavangajera/uv-aide)
- **Issues** — [github.com/kavangajera/uv-aide/issues](https://github.com/kavangajera/uv-aide/issues)
- **License** — MIT
