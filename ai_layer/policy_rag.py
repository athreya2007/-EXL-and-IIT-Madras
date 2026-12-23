"""Embedded Policy RAG store: Local Qdrant + Gemini embeddings with BM25 fallback.

Uses:
- `qdrant-client` in embedded local disk mode (`data/qdrant_local/`, zero Docker)
- `google-genai` SDK (`client.models.embed_content`) with `GEMINI_EMBED_MODEL`
  (default `"gemini-embedding-001"`)
- Automatic pure-Python BM25/TF-IDF fallback when `GEMINI_API_KEY` is missing,
  `qdrant-client` is unavailable, or the environment is offline.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contracts.schemas import ACTIVE_QUARTER, PolicyCitation

DEFAULT_POLICIES_DIR: Path = Path("data/policies")
DEFAULT_QDRANT_PATH: Path = Path("data/qdrant_local")
DEFAULT_COLLECTION_NAME: str = "ncci_policies"
DEFAULT_GEMINI_EMBED_MODEL: str = "gemini-embedding-001"

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_FRONTMATTER_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n(.*)$", re.DOTALL)
_HEADING_RE = re.compile(r"^#{1,3}\s+(.+)$", re.MULTILINE)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "not", "can",
        "may", "when", "into", "will", "all", "its", "but", "only", "also", "been",
        "have", "has", "was", "were", "does", "per", "any", "such", "under", "more",
        "than", "use", "used", "using", "via", "each", "both", "same", "other",
    }
)


@dataclass(frozen=True, slots=True)
class PolicyChunk:
    """Single indexed policy section parsed from a Markdown file."""

    chunk_id: str
    doc_id: str
    title: str
    section: str
    text: str
    payer: str
    claim_setting: str
    effective_quarter: str
    source_file: str
    keywords: str = ""


def _tokenize(text: str) -> list[str]:
    tokens = _TOKEN_RE.findall(text.lower())
    return [t for t in tokens if len(t) > 1 and t not in _STOPWORDS]


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        return {}, raw.strip()
    meta_block, body = match.group(1), match.group(2).strip()
    meta: dict[str, str] = {}
    for line in meta_block.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        meta[key.strip().lower()] = val.strip().strip('"').strip("'")
    return meta, body


def load_policy_chunks(policies_dir: str | Path = DEFAULT_POLICIES_DIR) -> list[PolicyChunk]:
    """Load and section-chunk all curated Markdown policy files."""
    pdir = Path(policies_dir)
    if not pdir.exists():
        return []

    chunks: list[PolicyChunk] = []
    for path in sorted(pdir.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        meta, body = _parse_frontmatter(raw)
        doc_id = meta.get("doc_id", path.stem.upper())
        title = meta.get("title", path.stem.replace("_", " ").title())
        default_section = meta.get("section", "Policy Overview")
        payer = meta.get("payer", "medicare").lower()
        claim_setting = meta.get("claim_setting", "all").lower()
        effective_quarter = meta.get("effective_quarter", ACTIVE_QUARTER).upper()
        keywords = meta.get("keywords", "")

        # Split on markdown headings so citations stay crisp and targeted.
        matches = list(_HEADING_RE.finditer(body))
        if not matches:
            sections = [(default_section, body)]
        else:
            sections = []
            for idx, m in enumerate(matches):
                heading = m.group(1).strip()
                start = m.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
                sec_body = body[start:end].strip()
                if len(sec_body) >= 40:
                    sections.append((heading, sec_body))
            if not sections:
                sections = [(default_section, body)]

        for s_idx, (sec_title, sec_body) in enumerate(sections):
            cid_seed = f"{path.name}::{s_idx}::{sec_title}"
            chunk_id = hashlib.md5(cid_seed.encode("utf-8")).hexdigest()
            chunks.append(
                PolicyChunk(
                    chunk_id=chunk_id,
                    doc_id=doc_id,
                    title=title,
                    section=sec_title,
                    text=sec_body,
                    payer=payer,
                    claim_setting=claim_setting,
                    effective_quarter=effective_quarter,
                    source_file=path.name,
                    keywords=keywords,
                )
            )
    return chunks


def _matches_filters(
    chunk: PolicyChunk,
    *,
    claim_setting: str | None = None,
    payer: str | None = None,
    effective_quarter: str | None = None,
) -> bool:
    if claim_setting:
        cs = claim_setting.strip().lower()
        if cs and cs != "all" and chunk.claim_setting != "all" and chunk.claim_setting != cs:
            return False
    if payer:
        p = payer.strip().lower()
        if p and p != "all" and chunk.payer != "all" and chunk.payer != p:
            return False
    if effective_quarter:
        eq = effective_quarter.strip().upper()
        if eq and eq != "ALL" and chunk.effective_quarter > eq:
            return False
    return True


def _make_excerpt(text: str, max_chars: int = 280) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rsplit(" ", 1)[0] + "…"


class _BM25Index:
    """Lightweight pure-Python BM25 scorer with metadata filtering."""

    def __init__(self, chunks: list[PolicyChunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self._docs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        self._df: Counter[str] = Counter()

        for chunk in chunks:
            blob = f"{chunk.title} {chunk.section} {chunk.keywords} {chunk.text}"
            toks = _tokenize(blob)
            tf = Counter(toks)
            self._docs.append(tf)
            self._doc_lens.append(len(toks))
            for tok in tf:
                self._df[tok] += 1

        self._n = len(chunks)
        self._avgdl = (sum(self._doc_lens) / self._n) if self._n else 1.0

    def search(
        self,
        query: str,
        *,
        top_k: int = 4,
        claim_setting: str | None = None,
        payer: str | None = None,
        effective_quarter: str | None = None,
    ) -> list[tuple[PolicyChunk, float]]:
        q_tokens = _tokenize(query)
        if not q_tokens or not self.chunks:
            return []

        scored: list[tuple[PolicyChunk, float]] = []
        for idx, chunk in enumerate(self.chunks):
            if not _matches_filters(
                chunk,
                claim_setting=claim_setting,
                payer=payer,
                effective_quarter=effective_quarter,
            ):
                continue

            tf = self._docs[idx]
            dl = self._doc_lens[idx]
            score = 0.0
            for qt in q_tokens:
                freq = tf.get(qt, 0)
                if freq == 0:
                    continue
                df = self._df.get(qt, 0)
                idf = math.log(1.0 + (self._n - df + 0.5) / (df + 0.5))
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / self._avgdl))
                score += idf * (freq * (self.k1 + 1.0)) / denom

            if score > 0.0:
                scored.append((chunk, round(score, 4)))

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]


def _check_qdrant_available() -> bool:
    try:
        import qdrant_client  # noqa: F401
        return True
    except ImportError:
        return False


def _check_genai_available() -> bool:
    try:
        from google import genai  # noqa: F401
        return True
    except ImportError:
        return False


class PolicyRAGStore:
    """Hybrid Policy RAG store: Embedded Qdrant + Gemini embeddings with BM25 fallback."""

    def __init__(
        self,
        policies_dir: str | Path = DEFAULT_POLICIES_DIR,
        qdrant_path: str | Path = DEFAULT_QDRANT_PATH,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        embed_model: str | None = None,
    ) -> None:
        self.policies_dir = Path(policies_dir)
        self.qdrant_path = Path(qdrant_path)
        self.collection_name = collection_name
        self.embed_model = embed_model or os.getenv("GEMINI_EMBED_MODEL") or DEFAULT_GEMINI_EMBED_MODEL
        self._bm25_cache_path = self.qdrant_path / "bm25_index.json"

        self._chunks: list[PolicyChunk] = []
        self._bm25: _BM25Index | None = None
        self._backend: str = "bm25_fallback"
        self._last_indexed_at: str = ""
        self._vector_dim: int = 0

        self._ensure_loaded()

    @property
    def backend(self) -> str:
        return self._backend

    @property
    def policy_file_count(self) -> int:
        if not self.policies_dir.exists():
            return 0
        return len(list(self.policies_dir.glob("*.md")))

    @property
    def chunk_count(self) -> int:
        return len(self._chunks)

    def _gemini_ready(self) -> bool:
        return bool(os.getenv("GEMINI_API_KEY")) and _check_genai_available()

    def _qdrant_ready(self) -> bool:
        return _check_qdrant_available()

    def _ensure_loaded(self) -> None:
        if self._chunks:
            return
        self._chunks = load_policy_chunks(self.policies_dir)
        self._bm25 = _BM25Index(self._chunks)
        if self._bm25_cache_path.exists():
            try:
                meta = json.loads(self._bm25_cache_path.read_text(encoding="utf-8"))
                self._backend = str(meta.get("backend", "bm25_fallback"))
                self._last_indexed_at = str(meta.get("last_indexed_at", ""))
                self._vector_dim = int(meta.get("vector_dim", 0))
            except (OSError, ValueError):
                self._backend = "bm25_fallback"

    def _embed_texts(self, texts: list[str], task_type: str) -> list[list[float]]:
        from google import genai
        from google.genai import types

        client = genai.Client()
        response = client.models.embed_content(
            model=self.embed_model,
            contents=texts,
            config=types.EmbedContentConfig(task_type=task_type),
        )
        embeddings = getattr(response, "embeddings", None) or []
        return [list(emb.values) for emb in embeddings]

    def index_policies(self, force_recreate: bool = False) -> dict[str, Any]:
        """Validate, chunk, and index `data/policies/*.md` into Qdrant (or BM25 fallback)."""
        self._chunks = load_policy_chunks(self.policies_dir)
        self._bm25 = _BM25Index(self._chunks)
        self.qdrant_path.mkdir(parents=True, exist_ok=True)
        now_iso = datetime.now(timezone.utc).isoformat()
        backend_used = "bm25_fallback"
        vector_dim = 0
        warning = ""

        if self._chunks and self._gemini_ready() and self._qdrant_ready():
            try:
                from qdrant_client import QdrantClient
                from qdrant_client.models import Distance, PointStruct, VectorParams

                texts = [
                    f"{c.title} — {c.section}\n{c.keywords}\n{c.text}"
                    for c in self._chunks
                ]
                vectors = self._embed_texts(texts, task_type="RETRIEVAL_DOCUMENT")
                if len(vectors) == len(self._chunks) and vectors:
                    vector_dim = len(vectors[0])
                    qclient = QdrantClient(path=str(self.qdrant_path))
                    try:
                        if force_recreate or not qclient.collection_exists(self.collection_name):
                            qclient.recreate_collection(
                                collection_name=self.collection_name,
                                vectors_config=VectorParams(size=vector_dim, distance=Distance.COSINE),
                            )
                        points = [
                            PointStruct(
                                id=idx,
                                vector=vec,
                                payload=asdict(chunk),
                            )
                            for idx, (chunk, vec) in enumerate(zip(self._chunks, vectors))
                        ]
                        qclient.upsert(collection_name=self.collection_name, points=points)
                    finally:
                        qclient.close()
                    backend_used = "qdrant_gemini"
            except Exception as exc:  # pragma: no cover - network/lock graceful fallback
                warning = f"Gemini/Qdrant indexing failed ({type(exc).__name__}: {exc}); fell back to BM25."
                backend_used = "bm25_fallback"
        elif not os.getenv("GEMINI_API_KEY"):
            warning = "GEMINI_API_KEY not set; indexed with local pure-Python BM25 fallback."
        elif not self._qdrant_ready():
            warning = "qdrant-client unavailable; indexed with local pure-Python BM25 fallback."

        self._backend = backend_used
        self._last_indexed_at = now_iso
        self._vector_dim = vector_dim

        cache_payload = {
            "backend": backend_used,
            "collection_name": self.collection_name,
            "embed_model": self.embed_model,
            "policy_file_count": self.policy_file_count,
            "chunk_count": len(self._chunks),
            "vector_dim": vector_dim,
            "last_indexed_at": now_iso,
            "chunks": [asdict(c) for c in self._chunks],
        }
        self._bm25_cache_path.write_text(json.dumps(cache_payload, indent=2), encoding="utf-8")

        return {
            "status": "OK",
            "backend": backend_used,
            "policy_file_count": self.policy_file_count,
            "chunk_count": len(self._chunks),
            "vector_dim": vector_dim,
            "qdrant_path": str(self.qdrant_path),
            "collection_name": self.collection_name,
            "embed_model": self.embed_model,
            "last_indexed_at": now_iso,
            "warning": warning,
        }

    def search(
        self,
        query: str,
        *,
        top_k: int = 4,
        claim_setting: str | None = None,
        payer: str | None = None,
        effective_quarter: str | None = None,
    ) -> list[PolicyCitation]:
        """Semantic policy search with Qdrant+Gemini when available, else BM25 fallback."""
        self._ensure_loaded()
        if not query.strip() or not self._chunks:
            return []

        if self._backend == "qdrant_gemini" and self._gemini_ready() and self._qdrant_ready():
            try:
                from qdrant_client import QdrantClient

                q_vecs = self._embed_texts([query], task_type="RETRIEVAL_QUERY")
                if q_vecs:
                    qclient = QdrantClient(path=str(self.qdrant_path))
                    try:
                        # Over-fetch slightly so Python filter supports "all" and quarter <= logic
                        hits = qclient.query_points(
                            collection_name=self.collection_name,
                            query=q_vecs[0],
                            limit=max(top_k * 4, 12),
                        ).points
                    finally:
                        qclient.close()

                    citations: list[PolicyCitation] = []
                    for hit in hits:
                        payload = hit.payload or {}
                        chunk = PolicyChunk(
                            chunk_id=str(payload.get("chunk_id", "")),
                            doc_id=str(payload.get("doc_id", "")),
                            title=str(payload.get("title", "")),
                            section=str(payload.get("section", "")),
                            text=str(payload.get("text", "")),
                            payer=str(payload.get("payer", "medicare")),
                            claim_setting=str(payload.get("claim_setting", "all")),
                            effective_quarter=str(payload.get("effective_quarter", ACTIVE_QUARTER)),
                            source_file=str(payload.get("source_file", "")),
                            keywords=str(payload.get("keywords", "")),
                        )
                        if not _matches_filters(
                            chunk,
                            claim_setting=claim_setting,
                            payer=payer,
                            effective_quarter=effective_quarter,
                        ):
                            continue
                        citations.append(
                            PolicyCitation(
                                doc_id=chunk.doc_id,
                                title=chunk.title,
                                section=chunk.section,
                                excerpt=_make_excerpt(chunk.text),
                                payer=chunk.payer,
                                claim_setting=chunk.claim_setting,
                                effective_quarter=chunk.effective_quarter,
                                score=round(float(hit.score), 4),
                                source_file=chunk.source_file,
                            )
                        )
                        if len(citations) >= top_k:
                            break
                    if citations:
                        return citations
            except Exception:
                # Fall through seamlessly to pure-Python BM25
                pass

        if self._bm25 is None:
            self._bm25 = _BM25Index(self._chunks)

        bm25_hits = self._bm25.search(
            query,
            top_k=top_k,
            claim_setting=claim_setting,
            payer=payer,
            effective_quarter=effective_quarter,
        )
        return [
            PolicyCitation(
                doc_id=chunk.doc_id,
                title=chunk.title,
                section=chunk.section,
                excerpt=_make_excerpt(chunk.text),
                payer=chunk.payer,
                claim_setting=chunk.claim_setting,
                effective_quarter=chunk.effective_quarter,
                score=score,
                source_file=chunk.source_file,
            )
            for chunk, score in bm25_hits
        ]

    def get_status(self) -> dict[str, Any]:
        """Return live RAG index status for `/api/rag/status` and `/api/analytics`."""
        self._ensure_loaded()
        return {
            "backend": self._backend,
            "collection_name": self.collection_name,
            "qdrant_path": str(self.qdrant_path),
            "policies_dir": str(self.policies_dir),
            "policy_file_count": self.policy_file_count,
            "chunk_count": self.chunk_count,
            "vector_dim": self._vector_dim,
            "embed_model": self.embed_model,
            "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
            "qdrant_available": self._qdrant_ready(),
            "last_indexed_at": self._last_indexed_at,
        }


_DEFAULT_STORE: PolicyRAGStore | None = None


def get_default_rag_store() -> PolicyRAGStore:
    """Process-wide lazy singleton for the embedded PolicyRAGStore."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = PolicyRAGStore()
    return _DEFAULT_STORE
