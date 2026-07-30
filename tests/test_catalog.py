"""Tests for catalog loading and suggestions."""

import pytest

from uv_aide.catalog import (
    Package,
    PackageTrie,
    load_catalog,
    load_package_trie,
    suggest_packages,
)


def test_catalog_contains_curated_package_metadata() -> None:
    packages = load_catalog()

    assert len(packages) >= 1500
    assert all(package.summary for package in packages)
    assert all(package.category for package in packages)
    assert all(package.project_url.startswith("https://") for package in packages)


def test_suggest_packages_matches_normalized_prefix() -> None:
    packages = load_catalog()

    suggestions = suggest_packages("PYDANTIC_", packages=packages)

    assert [package.name for package in suggestions] == [
        "pydantic-ai",
        "pydantic-settings",
    ]


def test_suggest_packages_respects_limit() -> None:
    packages = (
        Package("alpha", "First", "test", "https://example.com/alpha"),
        Package("alpine", "Second", "test", "https://example.com/alpine"),
    )

    suggestions = suggest_packages("al", packages=packages, limit=1)

    assert [package.name for package in suggestions] == ["alpha"]


def test_suggest_packages_rejects_invalid_limit() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        suggest_packages("a", packages=(), limit=0)


def test_trie_returns_all_packages_for_empty_query() -> None:
    packages = (
        Package("alpha", "First", "test", "https://example.com/alpha"),
        Package("beta", "Second", "test", "https://example.com/beta"),
    )

    suggestions = PackageTrie(packages).search("", limit=10)

    assert suggestions == packages


def test_trie_returns_no_results_for_unknown_prefix() -> None:
    packages = (
        Package("fastapi", "API framework", "web", "https://example.com/fastapi"),
    )

    suggestions = PackageTrie(packages).search("unknown", limit=10)

    assert suggestions == ()


def test_default_trie_is_cached() -> None:
    assert load_package_trie() is load_package_trie()
