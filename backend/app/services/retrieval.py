"""Hybrid case-scoped document retrieval combining lexical BM25-style scoring and vector cosine similarity.

Strictly scoped to a single authorized case_id and organization_id so cross-case
or cross-tenant evidence can never leak into retrieval results.
"""

from collections import Counter
from dataclasses import dataclass
import hashlib
import math
import re
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Document, DocumentChunk, DocumentPage

_TOKEN_RE = re.compile(r"[$€£]?\d[\d,]*(?:\.\d+)?|[a-z0-9][a-z0-9\-_]*")
_DOC_REF_TOKEN_RE = re.compile(r"\b(?:inv|wire|po|ctr|ref|txn|chk)[\s#:\-]*([a-z0-9\-]+)\b", re.IGNORECASE)
_STOP_WORDS: Set[str] = {
    "the", "and", "for", "that", "with", "this", "from", "was", "were", "have",
    "has", "had", "not", "but", "are", "been", "into", "about", "what", "when",
    "where", "which", "who", "whom", "why", "how", "did", "does", "do", "is",
    "it", "in", "on", "at", "by", "of", "to", "a", "an", "as", "or", "be",
    "can", "could", "would", "should", "will", "me", "my", "our", "your", "show",
    "tell", "find", "list", "any", "all", "there", "their", "they", "them",
}

VECTOR_DIM = 192
MIN_RELEVANCE_SCORE = 0.22


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_filename: str
    page_number: int
    start_char: int
    end_char: int
    quoted_text: str
    score: float
    lexical_score: float
    vector_score: float
    exact_ref_match: bool
    verified_in_source: bool


def _tokenize(text: str) -> List[str]:
    raw_tokens = _TOKEN_RE.findall(text.lower())
    out: List[str] = []
    for t in raw_tokens:
        cleaned = t.strip(".,;:").replace(",", "")
        if len(cleaned) >= 2 and cleaned not in _STOP_WORDS:
            out.append(cleaned)
    return out


def _extract_ref_tokens(text: str) -> Set[str]:
    refs: Set[str] = set()
    for m in _DOC_REF_TOKEN_RE.finditer(text):
        refs.add(re.sub(r"[\s#:\-]+", "-", m.group(0).lower()).strip("-"))
        refs.add(m.group(1).lower().lstrip("-"))
    return refs


def compute_local_embedding(text: str, dim: int = VECTOR_DIM) -> List[float]:
    """Deterministic L2-normalized signed hashing embedding (words + char 3-grams).

    Provides offline semantic/morphological similarity compatible with cosine
    distance until external pgvector embeddings are populated under an approved DPA.
    """
    vec = [0.0] * dim
    cleaned = re.sub(r"\s+", " ", text.lower()).strip()
    if not cleaned:
        return vec

    features: List[Tuple[str, float]] = []
    for tok in _tokenize(cleaned):
        features.append((f"w:{tok}", 2.0))
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append((f"c:{tok[i:i+3]}", 0.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, dot / (na * nb))


def _bm25_score(
    query_tokens: List[str],
    doc_tokens: List[str],
    idf: Dict[str, float],
    avg_dl: float,
    k1: float = 1.2,
    b: float = 0.75,
) -> float:
    if not query_tokens or not doc_tokens or avg_dl <= 0:
        return 0.0
    counts = Counter(doc_tokens)
    dl = len(doc_tokens)
    score = 0.0
    for q in set(query_tokens):
        tf = counts.get(q, 0)
        if tf == 0:
            continue
        term_idf = idf.get(q, 0.0)
        denom = tf + k1 * (1.0 - b + b * (dl / avg_dl))
        score += term_idf * (tf * (k1 + 1.0)) / denom
    return score


def retrieve_case_evidence(
    db: Session,
    *,
    organization_id: str,
    case_id: str,
    query: str,
    top_k: int = 6,
    document_id: Optional[str] = None,
) -> List[RetrievedChunk]:
    """Retrieve highest-relevance chunks strictly scoped to the authorized case."""
    stmt = (
        select(DocumentChunk, Document)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.organization_id == organization_id,
            DocumentChunk.case_id == case_id,
            Document.organization_id == organization_id,
            Document.case_id == case_id,
        )
    )
    if document_id:
        stmt = stmt.where(DocumentChunk.document_id == document_id)

    rows = list(db.execute(stmt).all())
    if not rows:
        return []

    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    query_refs = _extract_ref_tokens(query)
    query_vec = compute_local_embedding(query)

    # Corpus stats for BM25
    doc_token_lists = [_tokenize(chunk.text_content) for chunk, _doc in rows]
    n_docs = len(rows)
    avg_dl = sum(len(tl) for tl in doc_token_lists) / max(n_docs, 1)
    df: Counter[str] = Counter()
    for tl in doc_token_lists:
        for t in set(tl):
            df[t] += 1
    idf: Dict[str, float] = {
        term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
        for term, freq in df.items()
    }

    raw_lexical: List[float] = []
    raw_vector: List[float] = []
    exact_matches: List[bool] = []
    lexical_overlaps: List[int] = []

    for (chunk, _doc), d_tokens in zip(rows, doc_token_lists):
        bm25 = _bm25_score(query_tokens, d_tokens, idf, avg_dl)
        raw_lexical.append(bm25)

        chunk_vec = chunk.embedding_json if chunk.embedding_json else compute_local_embedding(chunk.text_content)
        vscore = cosine_similarity(query_vec, chunk_vec)
        raw_vector.append(vscore)

        chunk_refs = _extract_ref_tokens(chunk.text_content)
        has_ref = bool(query_refs and (query_refs & chunk_refs))
        exact_matches.append(has_ref)

        overlap = len(set(query_tokens) & set(d_tokens))
        lexical_overlaps.append(overlap)

    max_bm25 = max(raw_lexical) if raw_lexical else 0.0

    # Batch-load referenced pages to verify verbatim source existence
    doc_ids = {doc.id for _chunk, doc in rows}
    pages = db.execute(select(DocumentPage).where(DocumentPage.document_id.in_(doc_ids))).scalars().all()
    page_text_map: Dict[Tuple[str, int], str] = {
        (p.document_id, p.page_number): p.text_content for p in pages
    }

    scored: List[RetrievedChunk] = []
    for (chunk, doc), bm25, vscore, has_ref, overlap in zip(
        rows, raw_lexical, raw_vector, exact_matches, lexical_overlaps
    ):
        # Require at least one lexical token hit OR strong vector match OR exact ref match
        if overlap == 0 and not has_ref and vscore < 0.35:
            continue

        norm_lex = (bm25 / max_bm25) if max_bm25 > 0 else 0.0
        # Weighted hybrid combination + exact forensic reference boost
        combined = 0.55 * norm_lex + 0.35 * vscore + (0.25 if has_ref else 0.0)
        # Also penalize low raw token overlap so unrelated short docs don't score 1.0 just from max_bm25
        coverage = overlap / max(len(set(query_tokens)), 1)
        combined = combined * (0.45 + 0.55 * coverage)
        if has_ref:
            combined = max(combined, 0.72)
        combined = min(1.0, combined)

        if combined < MIN_RELEVANCE_SCORE:
            continue

        page_text = page_text_map.get((doc.id, chunk.page_number), "")
        verified = bool(page_text and chunk.text_content in page_text)

        scored.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=doc.id,
                document_filename=doc.original_filename,
                page_number=chunk.page_number,
                start_char=chunk.start_char,
                end_char=chunk.end_char,
                quoted_text=chunk.text_content,
                score=round(combined, 4),
                lexical_score=round(norm_lex, 4),
                vector_score=round(vscore, 4),
                exact_ref_match=has_ref,
                verified_in_source=verified,
            )
        )

    scored.sort(key=lambda r: (-r.score, -int(r.exact_ref_match), r.document_filename, r.page_number))
    return scored[:top_k]
