"""Domain-scoped local business knowledge and stable citations."""

import re
import sqlite3
import tomllib
import unicodedata
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
from threading import RLock
from typing import Protocol

DOMAINS = {"retail_gold", "rides_gold"}
_TOKEN = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+")
_ID = re.compile(r"[a-z][a-z0-9_-]{1,63}")


def _terms(text: str) -> list[str]:
    segments = _TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())
    terms = []
    for segment in segments:
        if segment.isascii():
            terms.append(segment)
        else:
            terms.extend(segment[i : i + 2] for i in range(len(segment) - 1))
    return list(dict.fromkeys(terms))


@dataclass(frozen=True)
class KnowledgeChunk:
    document_id: str
    section: str
    source: str
    version: str
    domain: str
    text: str
    keywords: str

    def __post_init__(self) -> None:
        if (
            not _ID.fullmatch(self.document_id)
            or not _ID.fullmatch(self.section)
            or self.domain not in DOMAINS
            or not re.fullmatch(r"v[0-9]+", self.version)
            or not re.fullmatch(r"(?:docs|src)/[a-zA-Z0-9_./#-]{1,120}", self.source)
            or ".." in self.source
            or not 1 <= len(self.text.encode()) <= 700
            or len(self.keywords.encode()) > 700
        ):
            raise ValueError("Invalid knowledge chunk.")

    @property
    def citation_id(self) -> str:
        return f"kb:{self.document_id}:{self.section}:{self.version}"

    @property
    def content_sha256(self) -> str:
        return sha256(f"{self.text}\n{self.keywords}".encode()).hexdigest()


class Retriever(Protocol):
    def search(
        self, question: str, domain: str, *, top_k: int = 3
    ) -> tuple[KnowledgeChunk, ...]: ...


class LocalRetriever:
    def __init__(self, chunks: tuple[KnowledgeChunk, ...]):
        self._lock = RLock()
        self._connection = None
        self.replace(chunks)

    def replace(self, chunks: tuple[KnowledgeChunk, ...]) -> None:
        records = {chunk.citation_id: chunk for chunk in chunks}
        if not records or len(records) != len(chunks) or len(records) > 512:
            raise ValueError(
                "Knowledge corpus is empty, too large or contains duplicate citations."
            )
        connection = sqlite3.connect(":memory:", check_same_thread=False)
        try:
            with connection:
                connection.execute(
                    "CREATE VIRTUAL TABLE knowledge USING fts5(id UNINDEXED, domain UNINDEXED, keywords, body)"
                )
                connection.executemany(
                    "INSERT INTO knowledge VALUES (?, ?, ?, ?)",
                    [
                        (
                            chunk.citation_id,
                            chunk.domain,
                            " ".join(_terms(chunk.keywords)),
                            " ".join(_terms(chunk.text)),
                        )
                        for chunk in chunks
                    ],
                )
        except BaseException:
            connection.close()
            raise
        with self._lock:
            if self._connection is not None:
                self._connection.close()
            self._connection, self._records = connection, records

    def search(
        self, question: str, domain: str, *, top_k: int = 3
    ) -> tuple[KnowledgeChunk, ...]:
        if domain not in DOMAINS or type(top_k) is not int or not 1 <= top_k <= 5:
            raise ValueError("Invalid knowledge search scope.")
        if not 1 <= len(question.encode()) <= 768:
            raise ValueError("Invalid knowledge question length.")
        terms = _terms(question)[:48]
        if not terms:
            return ()
        match = " OR ".join(f'"{term}"' for term in terms)
        with self._lock:
            found = self._connection.execute(
                "SELECT id FROM knowledge WHERE knowledge MATCH ? AND domain = ? "
                "ORDER BY bm25(knowledge,0,0,7,1), id LIMIT ?",
                (match, domain, top_k),
            )
            return tuple(self._records[row[0]] for row in found)

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def project_retriever() -> LocalRetriever:
    document = files(__package__).joinpath("corpus.toml").read_text(encoding="utf-8")
    return LocalRetriever(
        tuple(KnowledgeChunk(**chunk) for chunk in tomllib.loads(document)["chunks"])
    )
