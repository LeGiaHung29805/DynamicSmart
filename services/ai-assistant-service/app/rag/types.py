from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Document:
    tenant: str
    source: str
    title: str
    content: str


@dataclass(frozen=True)
class Chunk:
    tenant: str
    chunk_id: str
    source: str
    title: str
    content: str
    section: str = ""
    domain: str = "general"


@dataclass(frozen=True)
class SearchResult:
    chunk: Chunk
    score: float
    dense_score: float = 0.0
    sparse_score: float = 0.0
    lexical_score: float = 0.0
    rerank_score: float = 0.0

