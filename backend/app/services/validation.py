"""Strict upload validation for PDF, DOCX, and TXT evidence files."""

from dataclasses import dataclass
import io
from pathlib import Path
import re
import zipfile

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}

CANONICAL_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}

ALLOWED_DECLARED_MIMES = {
    ".pdf": {"application/pdf", "application/octet-stream", ""},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
        "",
    },
    ".txt": {"text/plain", "text/markdown", "application/octet-stream", ""},
}

_UNSAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._\- ]+")


class EvidenceValidationError(ValueError):
    """Raised when an uploaded file fails type, magic-byte, or size validation."""


@dataclass(frozen=True)
class ValidatedUpload:
    sanitized_filename: str
    extension: str
    canonical_mime_type: str
    size_bytes: int


def sanitize_filename(raw_name: str) -> str:
    """Strip directory components and dangerous characters while preserving extension."""
    basename = Path(raw_name.replace("\\", "/")).name.strip()
    if not basename:
        raise EvidenceValidationError("Uploaded file is missing a valid filename.")
    cleaned = _UNSAFE_NAME_RE.sub("_", basename).strip(" .")
    if not cleaned:
        raise EvidenceValidationError("Uploaded filename contains no valid characters.")
    if len(cleaned) > 220:
        stem = Path(cleaned).stem[:200]
        ext = Path(cleaned).suffix[:16]
        cleaned = f"{stem}{ext}"
    return cleaned


def validate_evidence_upload(
    *,
    filename: str,
    declared_content_type: str | None,
    data: bytes,
    max_size_bytes: int,
) -> ValidatedUpload:
    """Validate extension, declared MIME, size limit, and magic-byte file signature."""
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise EvidenceValidationError(
            f"Unsupported file type '{ext or 'none'}'. Only PDF, DOCX, and TXT files are permitted."
        )

    size_bytes = len(data)
    if size_bytes == 0:
        raise EvidenceValidationError("Uploaded file is empty (0 bytes).")

    if size_bytes > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise EvidenceValidationError(
            f"File exceeds maximum allowed upload size of {max_mb:.0f} MB."
        )

    mime_clean = (declared_content_type or "").split(";", 1)[0].strip().lower()
    if mime_clean not in ALLOWED_DECLARED_MIMES[ext]:
        raise EvidenceValidationError(
            f"Declared MIME type '{mime_clean}' does not match file extension '{ext}'."
        )

    # Magic-byte content sniffing prevents renamed malicious/unsupported files
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise EvidenceValidationError("File content does not match a valid PDF header (%PDF-).")

    elif ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise EvidenceValidationError("File content does not match a valid DOCX archive header.")
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                names = set(zf.namelist())
                if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                    raise EvidenceValidationError(
                        "ZIP archive is not a valid DOCX document (missing word/document.xml)."
                    )
        except zipfile.BadZipFile as exc:
            raise EvidenceValidationError("Corrupted or invalid DOCX archive.") from exc

    elif ext == ".txt":
        if b"\x00" in data[:8192]:
            raise EvidenceValidationError("Binary content detected inside a .txt file.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                data.decode("latin-1")
            except UnicodeDecodeError as exc:
                raise EvidenceValidationError("Text file could not be decoded as UTF-8 or Latin-1.") from exc

    return ValidatedUpload(
        sanitized_filename=safe_name,
        extension=ext.lstrip("."),
        canonical_mime_type=CANONICAL_MIME[ext],
        size_bytes=size_bytes,
    )
