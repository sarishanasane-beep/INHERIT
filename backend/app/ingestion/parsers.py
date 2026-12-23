"""Resource-bounded document parsers with structural provenance and fail-safe handling.

Supported document formats:
- PDF (.pdf) via pypdf with page-level provenance
- DOCX (.docx) via defusedxml XML safety preflight + python-docx
- CSV (.csv) via Python stdlib csv preserving row and column identity
- Markdown (.md) preserving heading sections
- Plain text / structured text (.txt, .json, .yaml, .yml, .py, .ts, .tsx)

Security guarantees:
- Zero macro/script/JavaScript execution
- Zero external network requests or XML entity expansion (XXE)
- Zip-bomb / entry-count / ratio checks on DOCX
- Page, row, character, and wall-clock time bounds
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from defusedxml import ElementTree as DefusedET
from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from pypdf import PdfReader

PARSER_VERSION = "1.0.0"

MAX_PDF_PAGES = 200
MAX_EXTRACTED_CHARS = 500_000
MAX_CSV_ROWS = 10_000
MAX_CSV_COLS = 200
CSV_ROWS_PER_SEGMENT = 25
MAX_DOCX_ENTRIES = 512
MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 50.0
DEFAULT_PARSE_TIMEOUT_SECONDS = 15.0
MIN_MEANINGFUL_CHARS = 8
MIN_MEANINGFUL_ALNUM = 3

_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass(frozen=True)
class ParsedSegment:
    """Normalized structural segment retaining original page, section, or row provenance."""

    text: str
    page_number: int | None = None
    section_title: str | None = None
    row_range: str | None = None
    location_label: str = "Document"
    start_char: int = 0
    end_char: int = 0


@dataclass(frozen=True)
class ParsedDocumentResult:
    """Structured outcome from parsing and normalizing an uploaded document."""

    parser_name: str
    parser_version: str
    parse_status: Literal["parsed", "no_meaningful_text", "failed"]
    normalized_text: str
    content_checksum: str
    page_count: int | None = None
    segments: list[ParsedSegment] = field(default_factory=list)
    error_message: str | None = None
    warnings: list[str] = field(default_factory=list)


def normalize_text(raw: str) -> str:
    """Normalize line endings and strip unsafe control bytes while preserving layout meaning."""
    cleaned = _CTRL_RE.sub("", raw.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [line.rstrip() for line in cleaned.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def has_meaningful_text(text: str) -> bool:
    """Return True when extracted text contains sufficient readable content."""
    stripped = text.strip()
    if len(stripped) < MIN_MEANINGFUL_CHARS:
        return False
    return len(_ALNUM_RE.findall(stripped)) >= MIN_MEANINGFUL_ALNUM


def _assemble_segments(segments: list[ParsedSegment]) -> tuple[str, list[ParsedSegment]]:
    """Join segments with deterministic spacing and attach exact [start_char, end_char] offsets."""
    if not segments:
        return "", []
    parts: list[str] = []
    anchored: list[ParsedSegment] = []
    cursor = 0
    for idx, seg in enumerate(segments):
        seg_text = normalize_text(seg.text)
        if not seg_text:
            continue
        if parts:
            parts.append("\n\n")
            cursor += 2
        start = cursor
        parts.append(seg_text)
        cursor += len(seg_text)
        anchored.append(
            ParsedSegment(
                text=seg_text,
                page_number=seg.page_number,
                section_title=seg.section_title,
                row_range=seg.row_range,
                location_label=seg.location_label,
                start_char=start,
                end_char=cursor,
            )
        )
    return "".join(parts), anchored


def _result(
    parser_name: str,
    parse_status: Literal["parsed", "no_meaningful_text", "failed"],
    raw_segments: list[ParsedSegment],
    *,
    page_count: int | None = None,
    error_message: str | None = None,
    warnings: list[str] | None = None,
) -> ParsedDocumentResult:
    normalized, anchored = _assemble_segments(raw_segments)
    if parse_status == "parsed" and not has_meaningful_text(normalized):
        parse_status = "no_meaningful_text"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest() if normalized else ""
    return ParsedDocumentResult(
        parser_name=parser_name,
        parser_version=PARSER_VERSION,
        parse_status=parse_status,
        normalized_text=normalized,
        content_checksum=digest,
        page_count=page_count,
        segments=anchored,
        error_message=error_message,
        warnings=list(warnings or []),
    )


def parse_pdf_bytes(
    data: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    max_chars: int = MAX_EXTRACTED_CHARS,
    timeout_seconds: float = DEFAULT_PARSE_TIMEOUT_SECONDS,
) -> ParsedDocumentResult:
    """Safely extract per-page text from PDF bytes without executing embedded scripts."""
    if not data.lstrip().startswith(b"%PDF-"):
        return _result("pdf_pypdf", "failed", [], error_message="Missing %PDF- file signature.")

    deadline = time.monotonic() + timeout_seconds
    warnings: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            return _result(
                "pdf_pypdf",
                "failed",
                [],
                error_message="Encrypted or password-protected PDF documents are not supported.",
            )
        total_pages = len(reader.pages)
        if total_pages == 0:
            return _result("pdf_pypdf", "no_meaningful_text", [], page_count=0)

        pages_to_read = min(total_pages, max_pages)
        if total_pages > max_pages:
            warnings.append(f"PDF page limit reached ({max_pages} of {total_pages} pages parsed).")

        segments: list[ParsedSegment] = []
        accumulated_chars = 0
        for idx in range(pages_to_read):
            if time.monotonic() > deadline:
                return _result(
                    "pdf_pypdf",
                    "failed",
                    segments,
                    page_count=total_pages,
                    error_message="PDF parsing exceeded bounded time limit.",
                )
            page_text = normalize_text(reader.pages[idx].extract_text() or "")
            if not page_text:
                continue
            page_num = idx + 1
            block = f"[Page {page_num}]\n{page_text}"
            if accumulated_chars + len(block) > max_chars:
                remaining = max(0, max_chars - accumulated_chars)
                if remaining > 32:
                    segments.append(
                        ParsedSegment(
                            text=block[:remaining],
                            page_number=page_num,
                            location_label=f"Page {page_num}",
                        )
                    )
                warnings.append(f"Extracted text truncated at {max_chars} character limit.")
                break
            accumulated_chars += len(block)
            segments.append(
                ParsedSegment(
                    text=block,
                    page_number=page_num,
                    location_label=f"Page {page_num}",
                )
            )
    except Exception as exc:
        return _result(
            "pdf_pypdf",
            "failed",
            [],
            error_message=f"Malformed or unreadable PDF ({type(exc).__name__}).",
        )

    return _result(
        "pdf_pypdf",
        "parsed" if segments else "no_meaningful_text",
        segments,
        page_count=total_pages,
        warnings=warnings,
    )


_NUMBERED_HEADING_RE = re.compile(r"^\d{1,3}(?:\.\d{1,2}){0,2}\.?\s+([A-Z][A-Za-z0-9 &/,()\-—–:]{2,90})$")


def _is_numbered_section_heading(text: str) -> bool:
    """Detect standalone numbered headings like '25. AI FEASIBILITY SPIKE' without matching list sentences."""
    if len(text) > 100 or text.endswith((".", ";", ",")):
        return False
    m = _NUMBERED_HEADING_RE.match(text)
    if not m:
        return False
    title_part = m.group(1).strip()
    words = [w for w in title_part.split() if any(c.isalpha() for c in w)]
    if not words:
        return False
    # Accept ALL CAPS headings or short Title Case headings
    if title_part.isupper():
        return True
    if len(words) <= 6 and sum(1 for w in words if w[0].isupper()) >= max(1, len(words) - 1):
        return True
    return False


def parse_docx_bytes(
    data: bytes,
    *,
    max_chars: int = MAX_EXTRACTED_CHARS,
    timeout_seconds: float = DEFAULT_PARSE_TIMEOUT_SECONDS,
) -> ParsedDocumentResult:
    """Safely extract headings, paragraphs, and tables from DOCX with ZIP and XXE guards."""
    if not data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _result("docx_python_docx", "failed", [], error_message="Missing DOCX ZIP signature.")

    deadline = time.monotonic() + timeout_seconds
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                return _result(
                    "docx_python_docx",
                    "failed",
                    [],
                    error_message="DOCX archive exceeds safe entry bound.",
                )
            total_uncompressed = 0
            actual_xml_bytes = 0
            for info in infos:
                if info.filename.startswith(("/", "\\")) or ".." in Path(info.filename).parts:
                    return _result(
                        "docx_python_docx",
                        "failed",
                        [],
                        error_message="DOCX archive contains unsafe entry paths.",
                    )
                if info.file_size > 0 and info.compress_size <= 0:
                    return _result(
                        "docx_python_docx",
                        "failed",
                        [],
                        error_message="DOCX archive entry has invalid compressed size metadata.",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                    return _result(
                        "docx_python_docx",
                        "failed",
                        [],
                        error_message="DOCX archive exceeds safe uncompressed size bound.",
                    )
                if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_DOCX_COMPRESSION_RATIO:
                    return _result(
                        "docx_python_docx",
                        "failed",
                        [],
                        error_message="DOCX archive compression ratio exceeds safe bound.",
                    )
                if info.filename.lower().endswith(".xml"):
                    if time.monotonic() > deadline:
                        return _result(
                            "docx_python_docx",
                            "failed",
                            [],
                            error_message="DOCX XML security preflight timed out.",
                        )
                    remaining_budget = MAX_DOCX_UNCOMPRESSED_BYTES - actual_xml_bytes
                    with zf.open(info, "r") as stream:
                        xml_bytes = stream.read(remaining_budget + 1)
                    if len(xml_bytes) > remaining_budget:
                        return _result(
                            "docx_python_docx",
                            "failed",
                            [],
                            error_message="DOCX archive XML exceeds safe decompressed size bound.",
                        )
                    actual_xml_bytes += len(xml_bytes)
                    # DefusedXML rejects XXE/DTD entity expansion payloads before python-docx touches XML.
                    DefusedET.fromstring(xml_bytes)
            if "word/document.xml" not in {i.filename for i in infos}:
                return _result(
                    "docx_python_docx",
                    "failed",
                    [],
                    error_message="DOCX archive is missing word/document.xml.",
                )

        doc = DocxDocument(io.BytesIO(data))
        buckets: list[tuple[str | None, list[str]]] = []
        current_section: str | None = None
        current_lines: list[str] = []
        total_chars = 0
        table_idx = 0
        warnings: list[str] = []

        # Walk body children in true XML document order so tables stay attached to their owning section.
        for child in doc.element.body.iterchildren():
            if time.monotonic() > deadline:
                return _result(
                    "docx_python_docx",
                    "failed",
                    [],
                    error_message="DOCX parsing exceeded bounded time limit.",
                )
            if child.tag == qn("w:p"):
                para = DocxParagraph(child, doc)
                text = normalize_text(para.text or "")
                if not text:
                    continue
                style_name = (para.style.name or "") if para.style is not None else ""
                if style_name.lower().startswith("heading") or _is_numbered_section_heading(text):
                    if current_lines:
                        buckets.append((current_section, current_lines))
                        current_lines = []
                    current_section = text[:300]
                    current_lines.append(f"[Section: {current_section}]")
                else:
                    current_lines.append(text)
                total_chars += len(text)
                if total_chars >= max_chars:
                    warnings.append(f"DOCX extracted text truncated at {max_chars} characters.")
                    break
            elif child.tag == qn("w:tbl"):
                table_idx += 1
                table = DocxTable(child, doc)
                table_lines: list[str] = []
                header_cells: list[str] = []
                for r_idx, row in enumerate(table.rows, start=1):
                    cells = [normalize_text(cell.text).replace("\n", " ") for cell in row.cells]
                    if not any(cells):
                        continue
                    if r_idx == 1 and not header_cells:
                        header_cells = cells
                        table_lines.append(f"Table {table_idx} Header: " + " | ".join(cells))
                    elif header_cells and len(cells) == len(header_cells):
                        pairs = [
                            f"{hdr}={val}" if hdr else val
                            for hdr, val in zip(header_cells, cells, strict=False)
                        ]
                        table_lines.append(f"Table {table_idx} Row {r_idx}: " + " | ".join(pairs))
                    else:
                        table_lines.append(f"Table {table_idx} Row {r_idx}: " + " | ".join(cells))
                if table_lines:
                    if current_section is not None:
                        current_lines.extend(table_lines)
                    else:
                        if current_lines:
                            buckets.append((None, current_lines))
                            current_lines = []
                        buckets.append((f"Table {table_idx}", table_lines))
                    total_chars += sum(len(line) for line in table_lines)
                    if total_chars >= max_chars:
                        warnings.append(f"DOCX extracted text truncated at {max_chars} characters.")
                        break

        if current_lines:
            buckets.append((current_section, current_lines))

        segments: list[ParsedSegment] = []
        for section, lines in buckets:
            body = "\n".join(lines).strip()
            if not body:
                continue
            segments.append(
                ParsedSegment(
                    text=body,
                    section_title=section,
                    location_label=f"Section: {section}" if section else "Document",
                )
            )
    except Exception as exc:
        return _result(
            "docx_python_docx",
            "failed",
            [],
            error_message=f"Malformed or unsafe DOCX ({type(exc).__name__}).",
        )

    return _result(
        "docx_python_docx",
        "parsed" if segments else "no_meaningful_text",
        segments,
        warnings=warnings,
    )


def parse_csv_bytes(
    data: bytes,
    *,
    max_rows: int = MAX_CSV_ROWS,
    max_chars: int = MAX_EXTRACTED_CHARS,
) -> ParsedDocumentResult:
    """Parse CSV preserving explicit row numbers and column header associations."""
    if b"\x00" in data:
        return _result("csv_stdlib", "failed", [], error_message="CSV payload contains null bytes.")
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _result("csv_stdlib", "failed", [], error_message="CSV must be valid UTF-8 text.")

    try:
        rows = list(csv.reader(io.StringIO(decoded)))
    except csv.Error as exc:
        return _result("csv_stdlib", "failed", [], error_message=f"Malformed CSV ({exc}).")

    non_empty_rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not non_empty_rows:
        return _result("csv_stdlib", "no_meaningful_text", [])

    headers = [normalize_text(h)[:120] or f"col_{idx + 1}" for idx, h in enumerate(non_empty_rows[0][:MAX_CSV_COLS])]
    data_rows = non_empty_rows[1:]
    if not data_rows:
        header_line = "CSV Columns: " + ", ".join(headers)
        return _result(
            "csv_stdlib",
            "no_meaningful_text" if not has_meaningful_text(header_line) else "parsed",
            [ParsedSegment(text=header_line, row_range="header", location_label="Header Row")],
        )

    warnings: list[str] = []
    if len(data_rows) > max_rows:
        warnings.append(f"CSV row limit reached ({max_rows} of {len(data_rows)} rows parsed).")
        data_rows = data_rows[:max_rows]

    segments: list[ParsedSegment] = []
    total_chars = 0
    for batch_start in range(0, len(data_rows), CSV_ROWS_PER_SEGMENT):
        batch = data_rows[batch_start : batch_start + CSV_ROWS_PER_SEGMENT]
        first_row_num = batch_start + 1
        last_row_num = batch_start + len(batch)
        row_range = f"rows {first_row_num}-{last_row_num}; cols: {', '.join(headers[:8])}"
        lines: list[str] = []
        for offset, row in enumerate(batch):
            row_num = first_row_num + offset
            pairs = []
            for c_idx, header in enumerate(headers):
                val = normalize_text(row[c_idx]) if c_idx < len(row) else ""
                if val:
                    pairs.append(f"{header}={val}")
            if pairs:
                lines.append(f"Row {row_num}: " + " | ".join(pairs))
        if not lines:
            continue
        seg_text = "\n".join(lines)
        if total_chars + len(seg_text) > max_chars:
            warnings.append(f"CSV extracted text truncated at {max_chars} characters.")
            break
        total_chars += len(seg_text)
        segments.append(
            ParsedSegment(
                text=seg_text,
                row_range=row_range[:120],
                location_label=f"Rows {first_row_num}-{last_row_num}",
            )
        )

    return _result(
        "csv_stdlib",
        "parsed" if segments else "no_meaningful_text",
        segments,
        warnings=warnings,
    )


def parse_text_or_markdown_bytes(
    data: bytes,
    ext: str,
    *,
    max_chars: int = MAX_EXTRACTED_CHARS,
) -> ParsedDocumentResult:
    """Parse UTF-8 TXT, Markdown, JSON, YAML, or code source files safely."""
    parser_name = "markdown_structural" if ext == ".md" else "plain_text"
    if b"\x00" in data:
        return _result(parser_name, "failed", [], error_message="Text payload contains null bytes.")
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _result(parser_name, "failed", [], error_message="Document must be valid UTF-8 text.")

    normalized = normalize_text(decoded)
    if not has_meaningful_text(normalized):
        return _result(parser_name, "no_meaningful_text", [])

    warnings: list[str] = []
    if len(normalized) > max_chars:
        normalized = normalized[:max_chars]
        warnings.append(f"Extracted text truncated at {max_chars} characters.")

    if ext != ".md":
        return _result(
            parser_name,
            "parsed",
            [ParsedSegment(text=normalized, location_label="Full Document")],
            warnings=warnings,
        )

    buckets: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_lines: list[str] = []
    for line in normalized.split("\n"):
        heading_match = _MD_HEADING_RE.match(line)
        if heading_match:
            if current_lines:
                buckets.append((current_heading, current_lines))
                current_lines = []
            current_heading = heading_match.group(2)[:300]
            current_lines.append(line)
        else:
            current_lines.append(line)
    if current_lines:
        buckets.append((current_heading, current_lines))

    segments = [
        ParsedSegment(
            text="\n".join(lines),
            section_title=heading,
            location_label=f"Section: {heading}" if heading else "Document",
        )
        for heading, lines in buckets
        if "\n".join(lines).strip()
    ]
    return _result(parser_name, "parsed", segments, warnings=warnings)


def parse_document_bytes(
    filename: str,
    data: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    max_chars: int = MAX_EXTRACTED_CHARS,
    timeout_seconds: float = DEFAULT_PARSE_TIMEOUT_SECONDS,
) -> ParsedDocumentResult:
    """Dispatch uploaded raw bytes to the verified bounded parser by normalized extension."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return parse_pdf_bytes(
            data, max_pages=max_pages, max_chars=max_chars, timeout_seconds=timeout_seconds
        )
    if ext == ".docx":
        return parse_docx_bytes(data, max_chars=max_chars, timeout_seconds=timeout_seconds)
    if ext == ".csv":
        return parse_csv_bytes(data, max_chars=max_chars)
    if ext in {".txt", ".md", ".json", ".yaml", ".yml", ".py", ".ts", ".tsx"}:
        return parse_text_or_markdown_bytes(data, ext, max_chars=max_chars)
    return _result("unsupported", "failed", [], error_message=f"Unsupported extension '{ext}'.")
