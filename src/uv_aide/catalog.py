"""Load and search the bundled dependency catalog."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any

CATALOG_RESOURCE = "packages.json"
DEFAULT_RESULT_LIMIT = 10


@dataclass(frozen=True, slots=True)
class Package:
    """A curated Python package suggestion."""

    name: str
    summary: str
    category: str
    project_url: str
    stars: int = 0
    forks: int = 0

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> Package:
        """Create a package after validating data loaded from the catalog."""
        required_fields = ("name", "summary", "category", "project_url")
        missing_fields = [field for field in required_fields if not value.get(field)]
        if missing_fields:
            fields = ", ".join(missing_fields)
            raise ValueError(f"Catalog entry is missing required fields: {fields}")

        return cls(
            name=str(value["name"]),
            summary=str(value["summary"]),
            category=str(value["category"]),
            project_url=str(value["project_url"]),
            stars=int(value.get("stars", 0) or 0),
            forks=int(value.get("forks", 0) or 0),
        )

    def as_dict(self) -> dict[str, str | int]:
        """Return a stable JSON-serializable representation."""
        data: dict[str, str | int] = {
            "name": self.name,
            "summary": self.summary,
            "category": self.category,
            "project_url": self.project_url,
        }
        if self.stars:
            data["stars"] = self.stars
        if self.forks:
            data["forks"] = self.forks
        return data


class _TrieNode:
    """A compact internal trie node with precomputed prefix matches."""

    __slots__ = ("children", "matches")

    def __init__(self) -> None:
        self.children: dict[str, _TrieNode] = {}
        self.matches: list[Package] = []


class PackageTrie:
    """An immutable prefix index for a package catalog."""

    __slots__ = ("_root",)

    def __init__(self, packages: tuple[Package, ...]) -> None:
        self._root = _TrieNode()
        for package in packages:
            self._insert(package)

    def _insert(self, package: Package) -> None:
        node = self._root
        node.matches.append(package)

        for character in normalize_package_name(package.name):
            child = node.children.get(character)
            if child is None:
                child = _TrieNode()
                node.children[character] = child
            node = child
            node.matches.append(package)

    def search(self, query: str, *, limit: int) -> tuple[Package, ...]:
        """Return precomputed matches for a normalized package-name prefix."""
        node = self._root
        for character in normalize_package_name(query):
            child = node.children.get(character)
            if child is None:
                return ()
            node = child

        return tuple(node.matches[:limit])


def normalize_package_name(value: str) -> str:
    """Normalize user input for prefix matching."""
    return value.strip().lower().replace("_", "-")


@cache
def load_catalog() -> tuple[Package, ...]:
    """Load the package catalog bundled inside the wheel."""
    resource = files("uv_aide.data").joinpath(CATALOG_RESOURCE)
    content = resource.read_text(encoding="utf-8")
    raw_packages = json.loads(content)

    if not isinstance(raw_packages, list):
        raise ValueError("The package catalog must contain a JSON list")

    packages = tuple(Package.from_mapping(value) for value in raw_packages)
    return tuple(sorted(packages, key=lambda package: package.name))


@cache
def load_package_trie() -> PackageTrie:
    """Build the default package trie once per process."""
    return PackageTrie(load_catalog())


def suggest_packages(
    query: str,
    *,
    packages: tuple[Package, ...] | None = None,
    limit: int = DEFAULT_RESULT_LIMIT,
) -> tuple[Package, ...]:
    """Return packages whose names start with the normalized query."""
    if limit < 1:
        raise ValueError("The suggestion limit must be at least 1")

    trie = PackageTrie(packages) if packages is not None else load_package_trie()
    return trie.search(query, limit=limit)
