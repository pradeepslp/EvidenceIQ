"""Page-preserving text extraction and deterministic chunking for PDF, DOCX, and TXT."""

from dataclasses import dataclass
import io
import threading
from typing import List

from docx import Document as DocxDocument
from docx.oxml.ns import qn
import pymupdf

_MUPDF_LOCK = threading.Lock()

from app.core.security import compute_sha256_text

DEFAULT_LOGICAL_PAGE_CHARS = 3000
DEFAULT_CHUNK_SIZE = 900
DEFAULT_CHUNK_OVERLAP = 150


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text_content: str
    char_count: int
    page_hash: str


@dataclass(frozen=True)
class ExtractedChunk:
    page_number: int
    chunk_index: int
    text_content: str
    start_char: int
    end_char: int


class DocumentExtractionError(RuntimeError):
    """Raised when text cannot be safely extracted from a document."""


def _make_page(page_number: int, text: str) -> ExtractedPage:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip("\x00")
    return ExtractedPage(
        page_number=page_number,
        text_content=normalized,
        char_count=len(normalized),
        page_hash=compute_sha256_text(normalized),
    )


def _extract_pdf(data: bytes) -> List[ExtractedPage]:
    with _MUPDF_LOCK:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise DocumentExtractionError(f"Failed to open PDF: {type(exc).__name__}") from exc

        try:
            if doc.is_encrypted:
                raise DocumentExtractionError("Encrypted/password-protected PDFs cannot be automatically extracted.")
            pages: List[ExtractedPage] = []
            for idx in range(len(doc)):
                page = doc[idx]
                text = page.get_text("text") or ""
                pages.append(_make_page(idx + 1, text))
            if not pages:
                raise DocumentExtractionError("PDF contains zero pages.")
            return pages
        finally:
            doc.close()


def _paragraph_has_page_break(paragraph) -> bool:
    if paragraph.paragraph_format and paragraph.paragraph_format.page_break_before:
        return True
    xml_el = paragraph._element
    for br in xml_el.iter(qn("w:br")):
        if br.get(qn("w:type")) == "page":
            return True
    return False


def _extract_docx(data: bytes) -> List[ExtractedPage]:
    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to open DOCX: {type(exc).__name__}") from exc

    segments: List[tuple[str, bool]] = []
    # Preserve body element order across paragraphs and tables
    body = doc.element.body
    para_map = {p._element: p for p in doc.paragraphs}
    table_map = {t._element: t for t in doc.tables}

    for child in body:
        if child in para_map:
            p = para_map[child]
            has_break = _paragraph_has_page_break(p)
            text = (p.text or "").strip()
            if text or has_break:
                segments.append((text, has_break))
        elif child in table_map:
            t = table_map[child]
            rows_text = []
            for row in t.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    rows_text.append(" | ".join(cells))
            if rows_text:
                segments.append(("\n".join(rows_text), False))

    if not segments:
        return [_make_page(1, "")]

    pages: List[ExtractedPage] = []
    buf: List[str] = []
    buf_len = 0
    page_num = 1

    for text, has_break in segments:
        if has_break and buf:
            pages.append(_make_page(page_num, "\n\n".join(buf)))
            page_num += 1
            buf = []
            buf_len = 0
        if text:
            if buf and (buf_len + len(text) + 2) > DEFAULT_LOGICAL_PAGE_CHARS:
                pages.append(_make_page(page_num, "\n\n".join(buf)))
                page_num += 1
                buf = []
                buf_len = 0
            buf.append(text)
            buf_len += len(text) + 2

    if buf or not pages:
        pages.append(_make_page(page_num, "\n\n".join(buf)))

    return pages


def _extract_txt(data: bytes) -> List[ExtractedPage]:
    try:
        full_text = data.decode("utf-8")
    except UnicodeDecodeError:
        full_text = data.decode("latin-1")

    full_text = full_text.replace("\r\n", "\n").replace("\r", "\n")

    # Honor explicit form-feed page separators if present
    if "\f" in full_text:
        raw_pages = full_text.split("\f")
        pages = [_make_page(i + 1, p) for i, p in enumerate(raw_pages)]
        return pages or [_make_page(1, "")]

    # Otherwise split deterministically on paragraph/line boundaries
    blocks = full_text.split("\n\n")
    pages = []
    buf: List[str] = []
    buf_len = 0
    page_num = 1

    for block in blocks:
        if buf and (buf_len + len(block) + 2) > DEFAULT_LOGICAL_PAGE_CHARS:
            pages.append(_make_page(page_num, "\n\n".join(buf)))
            page_num += 1
            buf = []
            buf_len = 0
        buf.append(block)
        buf_len += len(block) + 2

    if buf or not pages:
        pages.append(_make_page(page_num, "\n\n".join(buf)))

    return pages


def extract_document_pages(data: bytes, mime_type: str) -> List[ExtractedPage]:
    """Dispatch extraction by verified canonical MIME type."""
    if mime_type == "application/pdf":
        return _extract_pdf(data)
    if mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        return _extract_docx(data)
    if mime_type == "text/plain":
        return _extract_txt(data)
    raise DocumentExtractionError(f"Unsupported MIME type for extraction: {mime_type}")


def chunk_extracted_pages(
    pages: List[ExtractedPage],
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> List[ExtractedChunk]:
    """Chunk extracted pages while preserving exact page numbers and character offsets."""
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be strictly smaller than chunk_size.")

    chunks: List[ExtractedChunk] = []
    global_idx = 0
    step = chunk_size - chunk_overlap

    for page in pages:
        text = page.text_content
        if not text.strip():
            continue
        length = len(text)
        start = 0
        while start < length:
            end = min(start + chunk_size, length)
            # Prefer snapping end to whitespace so words aren't sheared mid-token
            if end < length:
                ws = text.rfind(" ", start + step // 2, end)
                if ws > start:
                    end = ws
            piece = text[start:end].strip()
            if piece:
                # Re-align exact offsets of stripped piece inside page text
                actual_start = text.find(piece, start, end + 1)
                if actual_start == -1:
                    actual_start = start
                actual_end = actual_start + len(piece)
                chunks.append(
                    ExtractedChunk(
                        page_number=page.page_number,
                        chunk_index=global_idx,
                        text_content=piece,
                        start_char=actual_start,
                        end_char=actual_end,
                    )
                )
                global_idx += 1
            if end >= length:
                break
            next_start = max(end - chunk_overlap, start + 1)
            start = next_start

    return chunks
