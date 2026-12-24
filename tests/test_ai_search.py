"""Tests for AI-assisted dependency search and tool calling."""

import json

from uv_aide.ai_search import (
    TOOL_DEFINITIONS,
    ai_search_packages,
    execute_tool,
    parse_ranked_recommendations,
    search_catalog,
)
from uv_aide.cli import (
    ANSI_ESCAPE_RE,
    TacticalLoader,
    render_package_selector,
    visible_len,
)


def test_tool_schemas_disallow_additional_properties() -> None:
    assert len(TOOL_DEFINITIONS) == 3
    for definition in TOOL_DEFINITIONS:
        params = definition["function"]["parameters"]
        assert params["type"] == "object"
        assert params["additionalProperties"] is False


def test_search_catalog_finds_vector_databases() -> None:
    results = search_catalog("vector database", limit=5)

    assert len(results) == 5
    assert any(
        item["category"] == "vector" or "vector" in item["summary"].lower()
        for item in results
    )


def test_execute_tool_handles_all_whitelisted_tools() -> None:
    cats = execute_tool("list_categories", {})
    assert any(item["category"] == "ai" for item in cats)

    details = execute_tool("get_package_details", {"name": "fastapi"})
    assert details["name"] == "fastapi"
    assert details["category"] == "web"

    missing = execute_tool("unknown_tool", {})
    assert "error" in missing


def test_parse_ranked_recommendations_strips_thinking_block() -> None:
    raw = (
        "<think>Comparing vector DBs for local RAG.</think>\n"
        '[{"name": "lancedb", "reason": "Fast embedded vector DB"}, '
        '{"name": "qdrant-client", "reason": "Production vector search"}]'
    )

    parsed = parse_ranked_recommendations(raw)

    assert parsed == [
        ("lancedb", "Fast embedded vector DB"),
        ("qdrant-client", "Production vector search"),
    ]


def test_ai_search_executes_tool_calls_and_filters_hallucinations() -> None:
    seen_roles: list[str] = []
    call_count = 0

    def fake_completion(messages):
        nonlocal call_count
        call_count += 1
        seen_roles.extend(msg["role"] for msg in messages)
        if call_count == 1:
            return {
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_catalog",
                                        "arguments": json.dumps(
                                            {"query": "vector", "category": "vector"}
                                        ),
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": (
                            "<think>Picked verified packages.</think>"
                            '[{"name": "lancedb", "reason": "Embedded vector DB"}, '
                            '{"name": "totally-fake-pkg-xyz", "reason": "Fake"}, '
                            '{"name": "pydantic", "reason": "Schema validation"}]'
                        ),
                    },
                }
            ]
        }

    result = ai_search_packages(
        "vector db for rag",
        limit=5,
        completion_fn=fake_completion,
    )

    names = [pkg.name for pkg in result.packages]
    assert result.mode == "ai"
    assert call_count == 2
    assert "tool" in seen_roles
    assert "lancedb" in names
    assert "pydantic" in names
    assert "totally-fake-pkg-xyz" not in names
    assert len(result.packages) == 5
    assert result.reasons["lancedb"] == "Embedded vector DB"


def test_ai_search_handles_length_finish_reason_gracefully() -> None:
    def truncated_completion(messages):
        return {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"role": "assistant", "content": "<think>long..."},
                }
            ]
        }

    result = ai_search_packages(
        "fast api web framework",
        limit=5,
        completion_fn=truncated_completion,
    )

    assert result.mode == "hybrid"
    assert "token limit" in result.note
    assert len(result.packages) == 5


def test_ai_search_hud_renders_search_bar_and_fits_width() -> None:
    result = ai_search_packages("vector db for rag", limit=5, allow_ai=False)
    output = render_package_selector(
        result.packages,
        selected_index=0,
        terminal_width=92,
        ai_query="vector db for rag",
        ai_badge="◈ AI LIVE",
        meta_line="TOOLS: search_catalog  ·  0.9s",
        reasons={"lancedb": "Embedded serverless vector DB"},
        color=True,
    )

    plain = ANSI_ESCAPE_RE.sub("", output)
    assert all(visible_len(line) <= 92 for line in output.splitlines())
    assert "UV-AIDE // AI RADAR" in plain
    assert "◈ AI SEARCH ▸ vector db for rag" in plain
    assert "◈ AI LIVE" in plain


def test_ai_search_reports_progress_and_loader_formats_frame() -> None:
    stages: list[str] = []
    call_count = 0

    def fake_completion(messages):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_catalog",
                                        "arguments": json.dumps({"query": "vector"}),
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": '[{"name": "lancedb", "reason": "Fast vector DB"}]',
                    },
                }
            ]
        }

    ai_search_packages(
        "vector db",
        completion_fn=fake_completion,
        on_progress=stages.append,
    )

    assert "SCANNING OFFLINE INDEX" in stages
    assert any("TOOL ▸ search_catalog(vector)" in s for s in stages)
    assert "VERIFYING TARGETS" in stages

    loader = TacticalLoader("TOOL ▸ search_catalog(vector)", enabled=False)
    frame = loader.format_frame(frame_index=1, elapsed_s=1.4)
    assert "AI RADAR" in frame
    assert "search_catalog(vector)" in frame
    assert "01.4s" in frame


def test_selector_renders_in_hud_search_bar_and_inline_loader() -> None:
    result = ai_search_packages("vector db", limit=5, allow_ai=False)
    output = render_package_selector(
        result.packages,
        selected_index=0,
        terminal_width=92,
        search_text="vector",
        search_focused=True,
        loader_text="[ ◈ AI RADAR ] ◑ [□■■□□□] QUERYING Qwen [00.6s]",
        color=False,
    )

    assert all(visible_len(line) <= 92 for line in output.splitlines())
    assert "◈ AI SEARCH ▸ vector█" in output
    assert "QUERYING Qwen [00.6s]" in output
    assert "TYPE QUERY" in output
    assert "↵ AI SEARCH" in output


def test_selector_renders_ai_and_rag_toggle_switches() -> None:
    result = ai_search_packages("vector db", limit=5, allow_ai=False)
    output_on = render_package_selector(
        result.packages,
        selected_index=0,
        terminal_width=92,
        search_text="vector",
        search_focused=True,
        ai_enabled=True,
        rag_enabled=True,
        color=False,
    )
    output_off = render_package_selector(
        result.packages,
        selected_index=0,
        terminal_width=92,
        search_text="vector",
        search_focused=False,
        ai_enabled=False,
        rag_enabled=False,
        color=False,
    )

    assert all(visible_len(line) <= 92 for line in output_on.splitlines())
    assert "[ AI:ON ]" in output_on
    assert "[ RAG:ON ]" in output_on
    assert "^A AI" in output_on
    assert "^R RAG" in output_on
    assert "[ AI:OFF ]" in output_off
    assert "[ RAG:OFF ]" in output_off


def test_uvpy_rag_shortcut_runs_semantic_search(capsys) -> None:
    from uv_aide.cli import uvpy_main

    exit_code = uvpy_main(["rag", "voice agents", "--no-ai", "--list"])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "pipecat-ai" in output
    assert "UV-AIDE // AI RADAR" in output
