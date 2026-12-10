"""Deterministic bounded document chunking preserving exact source provenance offsets."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from backend.app.ingestion.parsers import ParsedDocumentResult, ParsedSegment

CHUNKER_VERSION = "1.0.0"
DEFAULT_MAX_CHUNK_CHARS = 1200
DEFAULT_CHUNK_OVERLAP_CHARS = 150


@dataclass(frozen=True)
class ChunkSpec:
    """Deterministic chunk referencing an exact slice of normalized source text."""

    chunk_index: int
    content: str
    content_checksum: str
    page_number: int | None
    section_title: str | None
    row_range: str | None
    start_char: int
    end_char: int
    token_estimate: int


def _choose_split_end(text: str, start: int, hard_end: int) -> int:
    """Prefer splitting on paragraph, line, sentence, or whitespace boundaries inside window."""
    if hard_end >= len(text):
        return len(text)
    window = text[start:hard_end]
    min_progress = max(200, len(window) // 2)
    for sep in ("\n\n", "\n", ". ", "; ", " "):
        pos = window.rfind(sep, min_progress)
        if pos != -1:
            return start + pos + len(sep)
    return hard_end


def _slice_segment(
    normalized_text: str,
    seg: ParsedSegment,
    *,
    max_chars: int,
    overlap_chars: int,
    start_chunk_index: int,
) -> list[ChunkSpec]:
    chunks: list[ChunkSpec] = []
    seg_start = seg.start_char
    seg_end = seg.end_char
    idx = start_chunk_index

    if seg_end - seg_start <= max_chars:
        slice_text = normalized_text[seg_start:seg_end]
        if slice_text.strip():
            chunks.append(
                ChunkSpec(
                    chunk_index=idx,
                    content=slice_text,
                    content_checksum=hashlib.sha256(slice_text.encode("utf-8")).hexdigest(),
                    page_number=seg.page_number,
                    section_title=seg.section_title,
                    row_range=seg.row_range,
                    start_char=seg_start,
                    end_char=seg_end,
                    token_estimate=max(1, len(slice_text) // 4),
                )
            )
        return chunks

    cursor = seg_start
    while cursor < seg_end:
        hard_end = min(seg_end, cursor + max_chars)
        end = _choose_split_end(normalized_text, cursor, hard_end) if hard_end < seg_end else seg_end
        if end <= cursor:
            end = hard_end
        slice_text = normalized_text[cursor:end]
        if slice_text.strip():
            chunks.append(
                ChunkSpec(
                    chunk_index=idx,
                    content=slice_text,
                    content_checksum=hashlib.sha256(slice_text.encode("utf-8")).hexdigest(),
                    page_number=seg.page_number,
                    section_title=seg.section_title,
                    row_range=seg.row_range,
                    start_char=cursor,
                    end_char=end,
                    token_estimate=max(1, len(slice_text) // 4),
                )
            )
            idx += 1
        if end >= seg_end:
            break
        next_cursor = max(cursor + 1, end - overlap_chars)
        cursor = next_cursor
    return chunks


def build_chunks_for_parsed_document(
    parsed: ParsedDocumentResult,
    *,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_CHUNK_OVERLAP_CHARS,
) -> list[ChunkSpec]:
    """Produce bounded, reproducible chunks anchored to normalized_text character offsets."""
    if parsed.parse_status != "parsed" or not parsed.normalized_text:
        return []

    chunks: list[ChunkSpec] = []
    segments = parsed.segments or [
        ParsedSegment(
            text=parsed.normalized_text,
            start_char=0,
            end_char=len(parsed.normalized_text),
            location_label="Document",
        )
    ]
    for seg in segments:
        created = _slice_segment(
            parsed.normalized_text,
            seg,
            max_chars=max(200, max_chars),
            overlap_chars=max(0, min(overlap_chars, max_chars // 3)),
            start_chunk_index=len(chunks),
        )
        chunks.extend(created)
    return chunks
