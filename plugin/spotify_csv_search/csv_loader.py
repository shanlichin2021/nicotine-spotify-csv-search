"""Load Spotify Playlist Exporter CSV files without Nicotine+ dependencies."""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Mapping

try:
    from .models import TrackRow
except ImportError:  # Nicotine+ loads user plugins as loose modules.
    from models import TrackRow


SCHEMA_VERSION = "1"
REQUIRED_COLUMNS: frozenset[str] = frozenset(
    {
        "schema_version",
        "playlist_id",
        "playlist_name",
        "playlist_position",
        "item_type",
        "item_status",
        "is_local",
        "track_name",
        "artist_names",
        "album_name",
    }
)


class CsvLoadError(ValueError):
    """Raised when a CSV file cannot be decoded or parsed."""


class CsvSchemaError(CsvLoadError):
    """Raised when a CSV does not have the exporter schema."""


@dataclass(frozen=True, slots=True)
class CsvRowError:
    row_number: int
    message: str


@dataclass(frozen=True, slots=True)
class CsvLoadResult:
    path: Path
    rows: tuple[TrackRow, ...]
    errors: tuple[CsvRowError, ...] = ()

    @property
    def eligible_rows(self) -> tuple[TrackRow, ...]:
        return tuple(row for row in self.rows if row.eligible)

    @property
    def invalid_rows(self) -> tuple[TrackRow, ...]:
        return tuple(row for row in self.rows if row.errors)

    def __iter__(self) -> Iterator[TrackRow]:
        return iter(self.rows)

    def __len__(self) -> int:
        return len(self.rows)


def _cell(row: Mapping[str | None, str | list[str] | None], name: str) -> str:
    value = row.get(name)
    return value.strip() if isinstance(value, str) else ""


def _parse_position(value: str, errors: list[str]) -> int | None:
    try:
        position = int(value)
    except (TypeError, ValueError):
        errors.append("playlist_position must be a positive integer")
        return None
    if position < 1:
        errors.append("playlist_position must be a positive integer")
        return None
    return position


def _parse_boolean(value: str, errors: list[str]) -> bool:
    normalised = value.strip().casefold()
    if normalised == "true":
        return True
    if normalised == "false":
        return False
    errors.append("is_local must be true or false")
    return False


def _parse_artists(value: str, errors: list[str]) -> tuple[str, ...]:
    try:
        payload = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        errors.append("artist_names must be a JSON array of strings")
        return ()
    if not isinstance(payload, list) or any(not isinstance(item, str) for item in payload):
        errors.append("artist_names must be a JSON array of strings")
        return ()
    return tuple(item.strip() for item in payload if item.strip())


def _track_row(
    raw: Mapping[str | None, str | list[str] | None], row_number: int
) -> TrackRow:
    errors: list[str] = []
    if raw.get(None):
        errors.append("row has more values than the CSV header")

    schema_version = _cell(raw, "schema_version")
    if schema_version != SCHEMA_VERSION:
        errors.append(
            f"unsupported schema_version {schema_version!r}; expected {SCHEMA_VERSION!r}"
        )

    position = _parse_position(_cell(raw, "playlist_position"), errors)
    is_local = _parse_boolean(_cell(raw, "is_local"), errors)
    artist_names = _parse_artists(_cell(raw, "artist_names"), errors)

    return TrackRow(
        row_number=row_number,
        playlist_id=_cell(raw, "playlist_id"),
        playlist_name=_cell(raw, "playlist_name"),
        playlist_position=position,
        item_type=_cell(raw, "item_type"),
        item_status=_cell(raw, "item_status"),
        is_local=is_local,
        track_name=_cell(raw, "track_name"),
        artist_names=artist_names,
        album_name=_cell(raw, "album_name"),
        errors=tuple(errors),
    )


def load_csv(path: str | os.PathLike[str]) -> CsvLoadResult:
    """Read one UTF-8/UTF-8-BOM exporter CSV.

    File-level problems raise CsvLoadError. Malformed data rows remain in the
    result with their errors attached so a GUI can show and disable them.
    """

    csv_path = Path(path)
    rows: list[TrackRow] = []
    row_errors: list[CsvRowError] = []
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames is None:
                raise CsvSchemaError("CSV is empty or has no header row.")
            missing = sorted(REQUIRED_COLUMNS.difference(reader.fieldnames))
            if missing:
                raise CsvSchemaError(
                    "CSV is missing required columns: " + ", ".join(missing)
                )
            for row_number, raw in enumerate(reader, start=2):
                row = _track_row(raw, row_number)
                rows.append(row)
                if row.errors:
                    row_errors.append(
                        CsvRowError(row_number=row_number, message="; ".join(row.errors))
                    )
    except CsvLoadError:
        raise
    except UnicodeError as exc:
        raise CsvLoadError(f"CSV is not valid UTF-8: {exc}") from exc
    except csv.Error as exc:
        raise CsvLoadError(f"Could not parse CSV: {exc}") from exc
    except OSError as exc:
        raise CsvLoadError(f"Could not read CSV {csv_path}: {exc}") from exc

    return CsvLoadResult(path=csv_path, rows=tuple(rows), errors=tuple(row_errors))


def _default_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    roaming = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return roaming / "SpotifyPlaylistExporter" / "config.json"


def _fallback_export_directory() -> Path:
    return Path.home() / "Documents" / "Spotify Playlist Exports"


def configured_export_directory(
    *,
    config_path: str | os.PathLike[str] | None = None,
    fallback_directory: str | os.PathLike[str] | None = None,
) -> Path:
    """Return a usable configured export directory or the standard fallback."""

    fallback = (
        Path(fallback_directory)
        if fallback_directory is not None
        else _fallback_export_directory()
    )
    path = Path(config_path) if config_path is not None else _default_config_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        configured = payload.get("export_directory") if isinstance(payload, dict) else None
        if isinstance(configured, str) and configured.strip():
            candidate = Path(os.path.expandvars(configured)).expanduser()
            if candidate.is_dir():
                return candidate
    except (OSError, UnicodeError, json.JSONDecodeError):
        pass
    return fallback


def discover_recent_exports(
    *,
    config_path: str | os.PathLike[str] | None = None,
    fallback_directory: str | os.PathLike[str] | None = None,
    limit: int = 20,
) -> list[Path]:
    """Find the newest exporter CSVs recursively, newest first."""

    if limit <= 0:
        return []
    root = configured_export_directory(
        config_path=config_path, fallback_directory=fallback_directory
    )
    if not root.is_dir():
        return []

    candidates: list[tuple[int, str, Path]] = []
    try:
        for directory, _subdirectories, filenames in os.walk(root):
            for filename in filenames:
                if Path(filename).suffix.casefold() != ".csv":
                    continue
                candidate = Path(directory) / filename
                try:
                    modified = candidate.stat().st_mtime_ns
                except OSError:
                    continue
                candidates.append((modified, str(candidate).casefold(), candidate))
    except OSError:
        return []

    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [candidate for _modified, _name, candidate in candidates[:limit]]


# Explicit aliases make the public API read naturally in integrations.
load_spotify_csv = load_csv
find_recent_csv_exports = discover_recent_exports
