"""Generate deterministic Soulseek searches from parsed Spotify rows."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace
from typing import Iterable, Iterator

try:
    from .models import GeneratedQuery, SearchOptions, TrackRow
except ImportError:  # Nicotine+ loads user plugins as loose modules.
    from models import GeneratedQuery, SearchOptions, TrackRow


_SPACE_RE = re.compile(r"\s+")
_YEAR = r"(?:19|20)\d{2}"
_REMASTER = r"re-?master(?:ed)?"
_SEPARATOR = r"[-\u2013\u2014:]"
_SEPARATOR_CHARS = " -\u2013\u2014:"
_TRAILING_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"\s*[\(\[]\s*(?:{_YEAR}\s+)?{_REMASTER}(?:\s+{_YEAR})?(?:\s+version)?\s*[\)\]]$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\s*{_SEPARATOR}\s*(?:{_YEAR}\s+)?{_REMASTER}(?:\s+{_YEAR})?(?:\s+version)?\s*$",
        re.IGNORECASE,
    ),
    re.compile(rf"\s*[\(\[]\s*{_YEAR}\s*[\)\]]$", re.IGNORECASE),
    re.compile(rf"\s*{_SEPARATOR}\s*{_YEAR}\s*$", re.IGNORECASE),
)


def normalize_query(value: str) -> str:
    """Return the NFKC/casefold key used for query deduplication."""

    return _SPACE_RE.sub(" ", unicodedata.normalize("NFKC", value).casefold()).strip()


def simplify_track_title(title: str) -> str:
    """Remove only common trailing remaster and year markers from a title."""

    original = title.strip()
    simplified = original
    for pattern in _TRAILING_MARKERS:
        candidate = pattern.sub("", simplified).rstrip(_SEPARATOR_CHARS)
        if candidate != simplified:
            simplified = candidate
            break
    return simplified or original


def _query_text(*parts: str) -> str:
    return _SPACE_RE.sub(" ", " ".join(part.strip() for part in parts if part.strip())).strip()


def _row_candidates(
    row: TrackRow, options: SearchOptions
) -> Iterator[tuple[str, str]]:
    if not row.eligible:
        return

    track_title = (
        simplify_track_title(row.track_name)
        if options.simplify_titles
        else row.track_name
    )
    if options.mode in {"track", "all"}:
        yield "track", _query_text(row.primary_artist, track_title)
    if options.mode in {"album", "all"} and row.album_name.strip():
        yield "album", _query_text(row.primary_artist, row.album_name)
    if options.mode in {"artist", "all"}:
        for artist in row.artist_names:
            yield "artist", _query_text(artist)


def generate_queries(
    rows: Iterable[TrackRow], options: SearchOptions | None = None
) -> list[GeneratedQuery]:
    """Build ordered, globally deduplicated searches for eligible rows."""

    options = options or SearchOptions()
    generated: list[GeneratedQuery] = []
    indexes: dict[str, int] = {}

    for row in rows:
        for query_type, text in _row_candidates(row, options):
            key = normalize_query(text)
            if not key:
                continue
            existing_index = indexes.get(key)
            if existing_index is None:
                indexes[key] = len(generated)
                generated.append(
                    GeneratedQuery(
                        text=text,
                        query_type=query_type,
                        source_row_numbers=(row.row_number,),
                    )
                )
                continue

            existing = generated[existing_index]
            if row.row_number not in existing.source_row_numbers:
                generated[existing_index] = replace(
                    existing,
                    source_row_numbers=existing.source_row_numbers + (row.row_number,),
                )

    return generated


def generate_query_texts(
    rows: Iterable[TrackRow], options: SearchOptions | None = None
) -> list[str]:
    """Convenience wrapper for callers that only need Nicotine search text."""

    return [query.text for query in generate_queries(rows, options)]


simplify_title = simplify_track_title
