# `UV-AIDE` // `uv-add-complete`

![PyPI](https://img.shields.io/pypi/v/uv-add-complete?style=flat-square&label=PYPI&labelColor=0d130e&color=5f875f)
![Python](https://img.shields.io/pypi/pyversions/uv-add-complete?style=flat-square&label=PYTHON&labelColor=0d130e&color=4a6b4a)
![Smoke](https://img.shields.io/github/actions/workflow/status/kavangajera/uv-aide/smoke.yml?branch=master&style=flat-square&label=CI%20SMOKE&labelColor=0d130e&color=73a873)
![License](https://img.shields.io/badge/LICENSE-MIT-5f875f?style=flat-square&labelColor=0d130e)
![Catalog](https://img.shields.io/badge/CATALOG-1%2C626%20PKGS-87af5f?style=flat-square&labelColor=0d130e)
![RAG](https://img.shields.io/badge/RAG-BGE--SMALL%20INT8-44d7d7?style=flat-square&labelColor=0d130e)
![Dependencies](https://img.shields.io/badge/CORE%20DEPS-ZERO-87d787?style=flat-square&labelColor=0d130e)

> **Tactical dependency radar + local AI search for `uv add`.** Press `Tab` for instant package discovery, or run **`uvpy ai search --rag`** to combine semantic cosine RAG, GitHub stars/forks, and your local `Qwen3.5-9B-MLX-4bit` model inside the same HUD.

![UV-AIDE Tactical Green HUD](https://raw.githubusercontent.com/kavangajera/uv-aide/master/docs/assets/completion-ui.png)

---

## `[ 01 // MISSION ]`

`uv` installs packages in milliseconds, but finding the *right* library breaks flow:

```console
uv add py<Tab>
uvpy ai search "for building voice agentic pipelines" --rag
```

`uv-add-complete` brings a **zero-dependency, offline Tactical Phosphor HUD** backed by **1,626 curated Python packages**, **31 color-coded categories with unique icons**, **verified GitHub stars & forks** on flagship libraries, a **610 KB `int8` semantic embedding index**, and **optional local AI reranking** via `mlx_lm.server`.

## `[ 02 // AI RADAR // v0.2.0 ]`

![UV-AIDE AI Radar HUD](https://raw.githubusercontent.com/kavangajera/uv-aide/master/docs/assets/ai-radar-ui.png)

```text
User intent → _SearchIndex (0.3ms) + optional BAAI/bge-small-en-v1.5 cosine RAG
           → RRF fusion (top 10 + ★/⑂) → Qwen3.5-9B-MLX-4bit tool-calling rerank
           → Verified catalog check (zero hallucinated names) → Top 5 HUD
```

- **In-HUD search bar (`◈ AI SEARCH ▸`)** — type smoothly with zero flicker; hit `Enter` to trigger the animated radar sweep and swap in the verified top 5.
- **Optional `--rag` semantic search** — uses `BAAI/bge-small-en-v1.5` (`fastembed` ONNX on CPU, no PyTorch) over bundled `int8` unit vectors (`610 KB`) fused via Reciprocal Rank Fusion (RRF).
- **Hardware-gated local MLX server** — `uvpy ai status` and `uvpy ai start` enforce **Apple Silicon (`Darwin/arm64`) + `≥ 16 GB` RAM + `≥ 10 GB` free disk** before offering to install `mlx-lm` or launch `mlx-community/Qwen3.5-9B-MLX-4bit`.
- **Popularity-aware ranking** — blends verified GitHub stars and forks (`log1p(stars + 2 * forks)`) so battle-tested libraries surface above obscure wrappers.
- **Zero-dependency core** — base install stays `dependencies = []`; `fastembed` is strictly opt-in via `[rag]`.

## `[ 03 // FIELD DEPLOYMENT ]`

### Global install (core, zero deps)

```console
uv tool install --force --refresh-package uv-add-complete "uv-add-complete==0.2.1"
uvpy init --yes
```

### With semantic cosine RAG (`--rag`)

```console
uv tool install --force --refresh-package uv-add-complete "uv-add-complete[rag]==0.2.1"
uvpy init --yes
```

Restart your shell, then try:

```console
uv add py<Tab>                                            # Instant Tactical HUD
uvpy ai status                                            # Check RAM/disk/MLX gate
uvpy ai start                                             # Launch local Qwen3.5 server
uvpy ai search                                            # Interactive AI search bar
uvpy ai search "for building voice agentic pipelines" --rag
uvpy ai stop                                              # Stop managed server
```

### Shell targeting

```console
uvpy init --shell zsh --yes
uvpy init --shell powershell --yes
uvpy init --shell pwsh --yes
uvpy init --shell bash --yes
uvpy init --shell fish --yes
uvpy init --yes --no-tab-ui                               # Plain native completion
```

## `[ 04 // TACTICAL HUD CONTROLS ]`

| Key | Action |
|---|---|
| `↓` / `j` / `Tab` / `Ctrl-N` | Next target |
| `↑` / `k` / `Shift+Tab` / `Ctrl-P` | Previous target |
| `Home` / `End` | Jump to first / last target |
| `/` | Focus `◈ AI SEARCH ▸` bar (no table flicker while typing) |
| `Ctrl-A` | Toggle **`[ AI:ON ]`** / **`[ AI:OFF ]`** live inside the HUD |
| `Ctrl-G` | Toggle **`[ RAG:ON ]`** / **`[ RAG:OFF ]`** (`bge-small`) live inside the HUD |
| `Enter` | Run search (when editing) or lock `uv add <pkg>` |
| `Esc` / `q` / `Ctrl-C` | Unfocus search bar or abort cleanly |

## `[ 05 // CATEGORY RADAR LEGEND ]`

Every catalog category renders with its own distinct ANSI 256-color and single-column tactical glyph (strictly aligned inside terminal box borders):

| Badge | Role | Badge | Role | Badge | Role |
|---|---|---|---|---|---|
| `[◆ ai]` | AI, agents & voice | `[▤ data]` | DataFrames & ETL | `[❖ security]` | Auth & crypto |
| `[◈ ml]` | Machine learning | `[≡ database]` | SQL & ORMs | `[◐ observability]` | Tracing & telemetry |
| `[✦ nlp]` | Language tooling | `[⌖ search]` | Search engines | `[✧ testing]` | Test suites |
| `[△ vector]` | Vector DBs & RAG | `[◎ web]` | Web & APIs | `[▪ configuration]` | Settings & env |
| `[∆ scientific]` | Scientific compute | `[⇄ networking]` | WebRTC & sockets | `[❯ cli]` | Terminal CLIs |
| `[⊕ geospatial]` | Maps & GIS | `[▲ cloud]` | Cloud & sandboxes | `[↻ workflow]` | Orchestration |

Plus `docs [☰]`, `evaluation [✓]`, `quality [★]`, `integration [⊞]`, `visualization [◢]`, `apps [▣]`, `packaging [▫]`, `media [▷]`, `finance [¤]`, `blockchain [◇]`, `scraping [↓]`, `utility [∙]`, and `general [○]`.

## `[ 06 // SHELL MATRIX ]`

| Shell | Default `uv add <Tab>` Experience |
|---|---|
| **Zsh** | Full Tactical Phosphor HUD via ZLE (`--no-tab-ui` uses green `complist` menu) |
| **PowerShell / `pwsh`** | Tactical green `PSReadLine` HUD with VT 256-color category icons + PS 5.1 fallback |
| **Bash** | Native `COMPREPLY` package completion |
| **Fish** | Native described completion (`category: summary`) |

## `[ 07 // CLI COMMANDS ]`

```console
uvpy ai status                                # Hardware specs & 16GB RAM gate
uvpy ai start                                 # Start managed mlx_lm.server
uvpy ai stop                                  # Stop managed mlx_lm.server
uvpy ai search                                # Open interactive AI search HUD
uvpy rag                                      # Shortcut: AI:ON + RAG:ON HUD
uvpy rag "voice agents"                       # Shortcut: ai search --rag
uvpy rag "voice agents" --no-ai               # Instant 0.4s offline RAG + RRF
uvpy ai search -r "pdf parsing for rag"       # Short flags: -r (--rag), -t (--think), -l (--list)
uvpy ai search "pdf ocr" -t                   # Enable Qwen thinking mode
uvpy add py --list                            # Framed tactical intel table
uvpy _complete add fast --format names        # Plain names for scripts
uv-aide packages                              # List entire offline catalog
```

## `[ 08 // OFFLINE INTEL CATALOG ]`

Bundled inside `src/uv_aide/data/`:
- `packages.json` — **1,626** curated records including modern voice agents (`pipecat-ai`, `livekit-agents`, `vocode`, `sarvamai`, `cartesia`, `fastrtc`, `silero-vad`, `bolna`), agentic frameworks (`langgraph`, `pydantic-ai`, `google-adk`, `strands-agents`, `claude-agent-sdk`, `browser-use`, `crawl4ai`, `e2b`), PDF/OCR (`pymupdf`, `docling`, `markitdown`, `marker-pdf`, `surya-ocr`, `paddleocr`, `kreuzberg`), and RAG/vector DBs (`lancedb`, `chromadb`, `qdrant-client`, `milvus-lite`, `sqlite-vec`, `fastembed`, `flashrank`).
- `embeddings.bin` (`610 KB`) + `embeddings_meta.json` (`47 KB`) — quantized `int8` unit vectors built with `BAAI/bge-small-en-v1.5`.

Regenerate embeddings after editing `packages.json`:

```console
uv sync --extra rag
.venv/bin/python scripts/build_embeddings.py
```

## `[ 09 // DEVELOPMENT & RELEASE ]`

```console
uv sync
uv run pytest
uv run ruff check .
uv build
```

Releases publish to PyPI automatically via GitHub Actions + Trusted Publishing.

## `[ 10 // LINKS ]`

- **PyPI** — [pypi.org/project/uv-add-complete](https://pypi.org/project/uv-add-complete/)
- **Source** — [github.com/kavangajera/uv-aide](https://github.com/kavangajera/uv-aide)
- **Issues** — [github.com/kavangajera/uv-aide/issues](https://github.com/kavangajera/uv-aide/issues)
- **License** — MIT
