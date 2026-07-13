"""Nicotine-independent data models for Spotify CSV searches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


DEFAULT_FILE_TYPES: tuple[str, ...] = ("flac", "mp3", "m4a", "ogg", "opus")
QUERY_MODES: frozenset[str] = frozenset({"track", "album", "artist", "all"})


def _normalise_file_types(values: str | Iterable[str]) -> tuple[str, ...]:
    if isinstance(values, str):
        values = values.replace(",", " ").split()

    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        extension = str(value).strip().lower().lstrip(".")
        if not extension or extension in seen:
            continue
        seen.add(extension)
        result.append(extension)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class TrackRow:
    """One CSV row reduced to the metadata needed by the plugin.

    Invalid rows are retained with messages in errors. Callers can display
    them while relying on eligible to prevent searches for invalid data.
    """

    row_number: int = 0
    playlist_id: str = ""
    playlist_name: str = ""
    playlist_position: int | None = None
    item_type: str = ""
    item_status: str = ""
    is_local: bool = False
    track_name: str = ""
    artist_names: tuple[str, ...] = ()
    album_name: str = ""
    errors: tuple[str, ...] = ()

    @property
    def primary_artist(self) -> str:
        return self.artist_names[0] if self.artist_names else ""

    @property
    def eligible(self) -> bool:
        item_type = self.item_type.strip().casefold()
        item_status = self.item_status.strip().casefold()
        is_track = item_type == "track" or item_type == "local" or self.is_local
        return bool(
            not self.errors
            and item_status not in {"unavailable", "removed"}
            and is_track
            and self.track_name.strip()
            and self.artist_names
        )

    @property
    def disabled_reason(self) -> str:
        if self.errors:
            return "; ".join(self.errors)
        if self.item_status.strip().casefold() in {"unavailable", "removed"}:
            return "Unavailable or removed items are not searchable."
        item_type = self.item_type.strip().casefold()
        if item_type not in {"track", "local"} and not self.is_local:
            if item_type == "episode":
                return "Episodes are not supported."
            return "This row is not a track."
        if not self.track_name.strip():
            return "Track title is missing."
        if not self.artist_names:
            return "Artist metadata is missing."
        return ""


@dataclass(frozen=True, slots=True)
class SearchOptions:
    """Query-generation and result-filter settings shared with the UI."""

    mode: str = "track"
    file_types: tuple[str, ...] = DEFAULT_FILE_TYPES
    minimum_bitrate: int = 0
    require_free_slot: bool = False
    simplify_titles: bool = False

    def __post_init__(self) -> None:
        mode = str(self.mode).strip().casefold()
        if mode not in QUERY_MODES:
            raise ValueError(
                f"Unsupported query mode {self.mode!r}; expected track, album, artist, or all."
            )
        try:
            minimum_bitrate = int(self.minimum_bitrate)
        except (TypeError, ValueError) as exc:
            raise ValueError("Minimum bitrate must be a non-negative integer.") from exc
        if minimum_bitrate < 0:
            raise ValueError("Minimum bitrate must be a non-negative integer.")

        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "file_types", _normalise_file_types(self.file_types))
        object.__setattr__(self, "minimum_bitrate", minimum_bitrate)

    @property
    def min_bitrate(self) -> int:
        """Compatibility shorthand used by some UI code."""

        return self.minimum_bitrate


@dataclass(frozen=True, slots=True)
class GeneratedQuery:
    """A deduplicated Soulseek query and the CSV rows that produced it."""

    text: str
    query_type: str
    source_row_numbers: tuple[int, ...] = ()

    @property
    def query(self) -> str:
        """Readable alias for integrations that call the search text a query."""

        return self.text
