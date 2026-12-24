"""Fast hybrid retrieval and tool-calling AI search over the offline catalog."""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from typing import Any

from uv_aide.catalog import Package, load_catalog, normalize_package_name
from uv_aide.rag import (
    has_bundled_embeddings,
    has_fastembed,
    rrf_fuse,
    semantic_search,
)
from uv_aide.system_check import DEFAULT_AI_BASE_URL, DEFAULT_AI_MODEL

DEFAULT_AI_LIMIT = 5
MAX_TOOL_ROUNDS = 5
WORD_RE = re.compile(r"[a-z0-9]+")
THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
TOOL_CALL_RE = re.compile(
    r"<tool_call>\s*(\{.*?\})\s*</tool_call>",
    re.DOTALL | re.IGNORECASE,
)

STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "best",
        "build",
        "for",
        "find",
        "give",
        "i",
        "in",
        "is",
        "library",
        "libraries",
        "me",
        "need",
        "of",
        "or",
        "package",
        "packages",
        "python",
        "recommend",
        "search",
        "show",
        "the",
        "to",
        "tool",
        "tools",
        "top",
        "use",
        "want",
        "with",
    }
)

def _tool_schema(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    """Build a strict OpenAI-compatible function tool schema."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(properties) if required is None else required,
                "additionalProperties": False,
            },
        },
    }


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    _tool_schema(
        "search_catalog",
        (
            "Fast offline search across 1,500+ curated Python packages by "
            "keywords and optional category."
        ),
        {
            "query": {
                "type": "string",
                "description": "Short keyword query, e.g. 'vector rag db'.",
            },
            "category": {
                "type": "string",
                "description": "Optional exact category filter (e.g. 'ai' or '').",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum packages to return (1-20).",
            },
        },
        required=["query"],
    ),
    _tool_schema(
        "list_categories",
        "List all available catalog categories with package counts.",
        {},
    ),
    _tool_schema(
        "get_package_details",
        "Fetch exact verified metadata for one package name.",
        {
            "name": {
                "type": "string",
                "description": "Exact package name, e.g. 'lancedb'.",
            },
        },
    ),
]

SYSTEM_PROMPT = (
    "You are UV-AIDE, a concise Python dependency radar. "
    "Use the provided tools (search_catalog, list_categories, get_package_details) "
    "to find the top 5 most relevant packages from the offline catalog for the user's "
    "intent. NEVER invent package names—only select exact names returned by tools. "
    "When ready, respond ONLY with a JSON array of up to 5 objects: "
    '[{"name": "<pkg>", "reason": "<under 10 words>"}].'
)


@dataclass(frozen=True, slots=True)
class AISearchResult:
    """Result returned by AI-assisted or hybrid offline dependency search."""

    query: str
    packages: tuple[Package, ...]
    mode: str  # "ai" | "hybrid"
    elapsed_ms: int
    tool_calls: tuple[str, ...]
    reasons: dict[str, str]
    note: str = ""


QUERY_ALIASES: dict[str, tuple[str, ...]] = {
    "db": ("database", "store", "sql", "vectorstore"),
    "rag": ("retrieval", "vector", "embedding", "rerank"),
    "llm": ("agent", "genai", "model", "language"),
    "pdf": ("document", "parse", "extract", "markdown"),
    "auth": ("authentication", "jwt", "oauth", "password", "security"),
    "viz": ("visualization", "plot", "chart", "diagram"),
    "tts": ("speech", "voice", "audio"),
    "stt": ("whisper", "transcribe", "speech", "audio"),
    "scrape": ("scraping", "crawl", "crawler", "html"),
    "ui": ("dashboard", "gui", "tui", "interface", "web"),
    "async": ("asyncio", "concurrency", "coroutine"),
    "test": ("testing", "pytest", "mock", "coverage"),
    "config": ("configuration", "settings", "env", "toml", "yaml"),
    "api": ("web", "rest", "http", "fastapi", "asgi"),
    "fast": ("speed", "rust", "high-performance"),
    "voice": ("speech", "audio", "realtime", "webrtc", "tts", "stt", "pipecat"),
    "agentic": ("agent", "agents", "workflow", "orchestration", "pipeline"),
    "pipeline": ("pipelines", "orchestration", "workflow", "agent"),
}


class _SearchIndex:
    """Cached inverted token index for sub-millisecond catalog retrieval."""

    __slots__ = ("packages", "name_tokens", "cat_tokens", "desc_tokens", "inverted")

    def __init__(self, packages: tuple[Package, ...]) -> None:
        self.packages = packages
        self.name_tokens: list[frozenset[str]] = []
        self.cat_tokens: list[frozenset[str]] = []
        self.desc_tokens: list[frozenset[str]] = []
        inverted: dict[str, set[int]] = defaultdict(set)

        for idx, pkg in enumerate(packages):
            n_toks = frozenset(WORD_RE.findall(pkg.name.lower()))
            c_toks = frozenset(WORD_RE.findall(pkg.category.lower()))
            d_toks = frozenset(WORD_RE.findall(pkg.summary.lower()))
            self.name_tokens.append(n_toks)
            self.cat_tokens.append(c_toks)
            self.desc_tokens.append(d_toks)
            for tok in n_toks | c_toks | d_toks:
                inverted[tok].add(idx)

        self.inverted: dict[str, frozenset[int]] = {
            tok: frozenset(ids) for tok, ids in inverted.items()
        }


@cache
def load_search_index() -> _SearchIndex:
    """Build the default inverted search index once per process."""
    return _SearchIndex(load_catalog())


def tokenize_query(text: str) -> list[str]:
    """Extract lowercase alphanumeric keywords minus filler stop words."""
    tokens = WORD_RE.findall(text.lower())
    filtered = [token for token in tokens if token not in STOP_WORDS]
    return filtered or tokens


def search_catalog(
    query: str,
    *,
    category: str = "",
    limit: int = 12,
    packages: tuple[Package, ...] | None = None,
) -> list[dict[str, str]]:
    """Fast indexed hybrid keyword + alias + category scorer over the catalog."""
    index = _SearchIndex(packages) if packages is not None else load_search_index()
    catalog = index.packages
    cat_filter = category.strip().lower()
    norm_query = normalize_package_name(query)
    tokens = tokenize_query(query)
    wants_langchain = "langchain" in tokens or "langgraph" in tokens

    expanded_tokens: list[tuple[str, float]] = []
    seen_tokens: set[str] = set()
    for token in tokens:
        if token not in seen_tokens:
            expanded_tokens.append((token, 1.0))
            seen_tokens.add(token)
        for alias in QUERY_ALIASES.get(token, ()):
            if alias not in seen_tokens:
                expanded_tokens.append((alias, 0.55))
                seen_tokens.add(alias)

    candidate_ids: set[int] = set()
    if not expanded_tokens and cat_filter:
        candidate_ids = {
            i for i, pkg in enumerate(catalog) if pkg.category.lower() == cat_filter
        }
    else:
        for tok, _ in expanded_tokens:
            candidate_ids.update(index.inverted.get(tok, ()))
        if norm_query:
            for i, pkg in enumerate(catalog):
                if norm_query in normalize_package_name(pkg.name):
                    candidate_ids.add(i)

    scored: list[tuple[float, str, Package]] = []
    for idx in candidate_ids:
        pkg = catalog[idx]
        if cat_filter and pkg.category.lower() != cat_filter:
            continue

        name_norm = normalize_package_name(pkg.name)
        n_toks = index.name_tokens[idx]
        c_toks = index.cat_tokens[idx]
        d_toks = index.desc_tokens[idx]
        score = 0.0

        if norm_query and name_norm == norm_query:
            score += 120.0
        elif norm_query and name_norm.startswith(norm_query):
            score += 45.0
        elif norm_query and norm_query in name_norm:
            score += 18.0

        for tok, weight in expanded_tokens:
            if tok == name_norm:
                score += 50.0 * weight
            elif tok in n_toks:
                score += 22.0 * weight
            elif weight == 1.0 and tok in name_norm:
                score += 9.0
            if tok in c_toks:
                score += 16.0 * weight
            if tok in d_toks:
                score += 9.0 * weight

        # Prefer standalone canonical libraries unless user asked for LangChain
        if not wants_langchain and name_norm.startswith("langchain-"):
            score *= 0.62

        # Gentle logarithmic popularity boost from verified GitHub stars & forks
        if pkg.stars > 0 or pkg.forks > 0:
            pop = math.log1p(pkg.stars + (2 * pkg.forks))
            score += min(pop * 1.4, 18.0)

        if score > 0 or (cat_filter and not expanded_tokens):
            scored.append((score, pkg.name, pkg))

    scored.sort(key=lambda item: (-item[0], -item[2].stars, len(item[1]), item[1]))
    safe_limit = max(1, min(limit, 30))
    return [item[2].as_dict() for item in scored[:safe_limit]]


def list_categories(
    *,
    packages: tuple[Package, ...] | None = None,
) -> list[dict[str, Any]]:
    """Return all catalog categories sorted by package count descending."""
    catalog = load_catalog() if packages is None else packages
    counts = Counter(pkg.category for pkg in catalog)
    return [
        {"category": name, "count": count}
        for name, count in counts.most_common()
    ]


def get_package_details(
    name: str,
    *,
    packages: tuple[Package, ...] | None = None,
) -> dict[str, str] | None:
    """Return verified catalog metadata for an exact normalized package name."""
    catalog = load_catalog() if packages is None else packages
    target = normalize_package_name(name)
    for pkg in catalog:
        if normalize_package_name(pkg.name) == target:
            return pkg.as_dict()
    return None


def execute_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    packages: tuple[Package, ...] | None = None,
) -> Any:
    """Execute one whitelisted deterministic catalog tool."""
    if tool_name == "search_catalog":
        query = str(arguments.get("query", ""))
        category = str(arguments.get("category", ""))
        raw_limit = arguments.get("limit", 12)
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            limit = 12
        return search_catalog(
            query,
            category=category,
            limit=limit,
            packages=packages,
        )

    if tool_name == "list_categories":
        return list_categories(packages=packages)

    if tool_name == "get_package_details":
        name = str(arguments.get("name", ""))
        return get_package_details(name, packages=packages) or {
            "error": f"Package '{name}' not found in catalog."
        }

    return {"error": f"Unknown tool: {tool_name}"}


def strip_thinking(text: str) -> str:
    """Remove Qwen <think>...</think> blocks from final model output."""
    return THINK_RE.sub("", text).strip()


def extract_inline_tool_calls(content: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse fallback <tool_call>{...}</tool_call> JSON emitted in content."""
    calls: list[tuple[str, dict[str, Any]]] = []
    for match in TOOL_CALL_RE.finditer(content):
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        name = payload.get("name")
        args = payload.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if isinstance(name, str) and isinstance(args, dict):
            calls.append((name, args))
    return calls


def parse_ranked_recommendations(content: str) -> list[tuple[str, str]]:
    """Extract verified (name, reason) pairs from model JSON output."""
    cleaned = strip_thinking(content)
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        raw_items = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(raw_items, list):
        return []

    parsed: list[tuple[str, str]] = []
    for item in raw_items:
        if isinstance(item, str):
            parsed.append((item.strip(), ""))
        elif isinstance(item, dict) and item.get("name"):
            parsed.append(
                (str(item["name"]).strip(), str(item.get("reason", "")).strip())
            )
    return parsed


def call_chat_completion(
    messages: list[dict[str, Any]],
    *,
    base_url: str = DEFAULT_AI_BASE_URL,
    model: str = DEFAULT_AI_MODEL,
    enable_thinking: bool = False,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Call an OpenAI-compatible chat completions endpoint via stdlib."""
    url = f"{base_url.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "tools": TOOL_DEFINITIONS,
        "chat_template_kwargs": {"enable_thinking": enable_thinking},
        "temperature": 0.6 if enable_thinking else 0.1,
        "max_tokens": 2048 if enable_thinking else 512,
    }
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def format_popularity(pkg: Package) -> str:
    """Format compact verified GitHub stars/forks hint for prompts and UI."""
    if pkg.stars <= 0 and pkg.forks <= 0:
        return ""
    stars_s = f"{pkg.stars / 1000:.1f}k" if pkg.stars >= 1000 else str(pkg.stars)
    if pkg.forks > 0:
        forks_s = f"{pkg.forks / 1000:.1f}k" if pkg.forks >= 1000 else str(pkg.forks)
        return f"★{stars_s} ⑂{forks_s}"
    return f"★{stars_s}"


def ai_search_packages(
    query: str,
    *,
    limit: int = DEFAULT_AI_LIMIT,
    base_url: str = DEFAULT_AI_BASE_URL,
    model: str = DEFAULT_AI_MODEL,
    enable_thinking: bool = False,
    allow_ai: bool = True,
    use_rag: bool = False,
    rag_top_k: int = 10,
    timeout: float = 20.0,
    packages: tuple[Package, ...] | None = None,
    completion_fn: Any = None,
    on_progress: Callable[[str], None] | None = None,
) -> AISearchResult:
    """Find top relevant packages using optional RAG + local AI + tools."""
    def report(stage: str) -> None:
        if on_progress is not None:
            on_progress(stage)

    start_time = time.monotonic()
    catalog = load_catalog() if packages is None else packages
    catalog_map = {normalize_package_name(pkg.name): pkg for pkg in catalog}
    tool_trace: list[str] = []
    reasons: dict[str, str] = {}
    rag_note = ""

    # Pre-seed compact local candidates (optionally fused with cosine RAG via RRF)
    report("SCANNING OFFLINE INDEX")
    keyword_hits = search_catalog(query, limit=max(rag_top_k, 12), packages=catalog)
    tool_trace.append("search_catalog")

    if use_rag:
        if has_bundled_embeddings() and has_fastembed():
            report("EMBEDDING QUERY (bge-small)")
            rag_hits = semantic_search(query, limit=rag_top_k)
            if rag_hits:
                tool_trace.append("cosine_rag")
                fused_names = rrf_fuse(
                    [
                        [item["name"] for item in keyword_hits[:rag_top_k]],
                        [name for name, _ in rag_hits],
                    ],
                    limit=rag_top_k,
                )
                initial_hits = [
                    catalog_map[normalize_package_name(name)].as_dict()
                    for name in fused_names
                    if normalize_package_name(name) in catalog_map
                ]
            else:
                initial_hits = keyword_hits[:rag_top_k]
        else:
            missing = (
                "fastembed"
                if not has_fastembed()
                else "embeddings.bin"
            )
            rag_note = f"RAG unavailable ({missing}); used hybrid index"
            initial_hits = keyword_hits[:rag_top_k]
    else:
        initial_hits = keyword_hits[:12]

    if not allow_ai:
        pkgs = tuple(
            catalog_map[normalize_package_name(item["name"])]
            for item in initial_hits[:limit]
            if normalize_package_name(item["name"]) in catalog_map
        )
        elapsed_ms = int((time.monotonic() - start_time) * 1000)
        mode = "rag" if "cosine_rag" in tool_trace else "hybrid"
        note = rag_note or (
            "offline RAG + popularity"
            if mode == "rag"
            else "offline hybrid mode"
        )
        return AISearchResult(
            query=query,
            packages=pkgs,
            mode=mode,
            elapsed_ms=elapsed_ms,
            tool_calls=tuple(tool_trace),
            reasons={},
            note=note,
        )

    seed_lines = []
    for item in initial_hits:
        pkg_obj = catalog_map.get(normalize_package_name(item["name"]))
        pop = f" ({format_popularity(pkg_obj)})" if pkg_obj else ""
        pop_part = pop if pop != " ()" else ""
        seed_lines.append(
            f"- {item['name']} [{item['category']}]{pop_part}: {item['summary'][:100]}"
        )
    user_content = f"Intent: {query}\n"
    if seed_lines:
        user_content += (
            "Top retrieved candidates (rank the best 5 in order; prioritize "
            "direct relevance and real community adoption/stars/forks; call "
            "tools only if a better library is missing):\n"
            + "\n".join(seed_lines)
        )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    sender = completion_fn or (
        lambda msgs: call_chat_completion(
            msgs,
            base_url=base_url,
            model=model,
            enable_thinking=enable_thinking,
            timeout=timeout,
        )
    )

    verified: list[Package] = []
    seen_names: set[str] = set()
    note = rag_note

    try:
        short_model = model.split("/")[-1]
        for round_idx in range(MAX_TOOL_ROUNDS):
            mode_label = "THINKING" if enable_thinking else "QUERYING"
            report(f"{mode_label} {short_model} (R{round_idx + 1})")
            response = sender(messages)
            choice = response["choices"][0]
            if choice.get("finish_reason") == "length":
                note = "AI response hit token limit; filled remaining via hybrid search"
                break
            message = choice["message"]
            content = str(message.get("content") or "")
            raw_tool_calls = message.get("tool_calls") or []

            parsed_calls: list[tuple[str, str, dict[str, Any]]] = []
            if raw_tool_calls:
                for idx, tc in enumerate(raw_tool_calls):
                    fn = tc.get("function", {})
                    t_name = str(fn.get("name", ""))
                    t_args_raw = fn.get("arguments", "{}")
                    if isinstance(t_args_raw, str):
                        try:
                            t_args = json.loads(t_args_raw)
                        except json.JSONDecodeError:
                            t_args = {}
                    else:
                        t_args = dict(t_args_raw)
                    tc_id = str(tc.get("id", f"call_{idx}"))
                    parsed_calls.append((tc_id, t_name, t_args))
            else:
                inline = extract_inline_tool_calls(content)
                for idx, (t_name, t_args) in enumerate(inline):
                    parsed_calls.append((f"inline_{idx}", t_name, t_args))

            if parsed_calls:
                if raw_tool_calls:
                    messages.append(message)
                else:
                    messages.append(
                        {
                            "role": "assistant",
                            "content": content,
                            "tool_calls": [
                                {
                                    "id": tc_id,
                                    "type": "function",
                                    "function": {
                                        "name": t_name,
                                        "arguments": json.dumps(t_args),
                                    },
                                }
                                for tc_id, t_name, t_args in parsed_calls
                            ],
                        }
                    )
                for tc_id, t_name, t_args in parsed_calls:
                    tool_trace.append(t_name)
                    arg_hint = (
                        t_args.get("query") or t_args.get("name") or ""
                    )
                    label = (
                        f"TOOL ▸ {t_name}({arg_hint})"
                        if arg_hint
                        else f"TOOL ▸ {t_name}()"
                    )
                    report(label)
                    output = execute_tool(t_name, t_args, packages=catalog)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "content": json.dumps(output),
                        }
                    )
                continue

            report("VERIFYING TARGETS")
            for pkg_name, reason in parse_ranked_recommendations(content):
                key = normalize_package_name(pkg_name)
                if key in catalog_map and key not in seen_names:
                    verified.append(catalog_map[key])
                    seen_names.add(key)
                    if reason:
                        reasons[catalog_map[key].name] = reason
            break
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        KeyError,
        IndexError,
        ValueError,
    ) as error:
        note = f"AI offline ({type(error).__name__}); used hybrid search"

    # Guarantee grounded top-N results even if model omitted items or was offline
    mode = "ai" if verified else "hybrid"
    for item in initial_hits:
        if len(verified) >= limit:
            break
        key = normalize_package_name(item["name"])
        if key not in seen_names and key in catalog_map:
            verified.append(catalog_map[key])
            seen_names.add(key)

    elapsed_ms = int((time.monotonic() - start_time) * 1000)
    return AISearchResult(
        query=query,
        packages=tuple(verified[:limit]),
        mode=mode,
        elapsed_ms=elapsed_ms,
        tool_calls=tuple(tool_trace),
        reasons=reasons,
        note=note,
    )
