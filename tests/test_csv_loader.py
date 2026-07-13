from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "plugin"))

from spotify_csv_search.csv_loader import (  # noqa: E402
    CsvLoadError,
    CsvSchemaError,
    configured_export_directory,
    discover_recent_exports,
    load_csv,
)


FIXTURES = Path(__file__).with_name("fixtures")


def test_core_modules_support_nicotine_loose_imports() -> None:
    module_directory = PROJECT_ROOT / "plugin" / "spotify_csv_search"
    script = (
        "import csv_loader, query_builder; "
        "assert csv_loader.TrackRow is query_builder.TrackRow; "
        "assert query_builder.generate_query_texts([]) == []"
    )

    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=module_directory,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr


def test_loads_utf8_bom_export_and_parses_json_artists() -> None:
    path = FIXTURES / "valid_export.csv"
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")

    result = load_csv(path)

    assert len(result) == 4
    assert result.errors == ()
    first, local, episode, unavailable = result.rows
    assert first.playlist_name == "Café Focus"
    assert first.artist_names == ("Artist One", "Guest Artist")
    assert first.primary_artist == "Artist One"
    assert first.eligible
    assert local.is_local and local.eligible
    assert not episode.eligible
    assert episode.disabled_reason == "Episodes are not supported."
    assert not unavailable.eligible
    assert unavailable.disabled_reason == "Unavailable or removed items are not searchable."
    assert result.eligible_rows == (first, local)


def test_malformed_rows_are_retained_and_do_not_stop_later_rows() -> None:
    result = load_csv(FIXTURES / "malformed_rows.csv")

    assert len(result.rows) == 3
    assert len(result.errors) == 2
    assert result.errors[0].row_number == 2
    assert "playlist_position" in result.errors[0].message
    assert "is_local" in result.errors[0].message
    assert "artist_names" in result.errors[0].message
    assert "unsupported schema_version" in result.errors[1].message
    assert not result.rows[0].eligible
    assert result.rows[2].eligible
    assert result.invalid_rows == result.rows[:2]


def test_rejects_missing_required_columns() -> None:
    with pytest.raises(CsvSchemaError, match="artist_names"):
        load_csv(FIXTURES / "missing_columns.csv")


def test_rejects_empty_and_non_utf8_files(tmp_path: Path) -> None:
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    with pytest.raises(CsvSchemaError, match="empty"):
        load_csv(empty)

    binary = tmp_path / "binary.csv"
    binary.write_bytes(b"\xff\xfe\x00\x00")
    with pytest.raises(CsvLoadError, match="valid UTF-8"):
        load_csv(binary)


def test_non_array_and_non_string_artist_metadata_are_row_errors(
    tmp_path: Path,
) -> None:
    header = (
        "schema_version,playlist_id,playlist_name,playlist_position,item_type,"
        "item_status,is_local,track_name,artist_names,album_name\n"
    )
    path = tmp_path / "artists.csv"
    path.write_text(
        header
        + '1,p,List,1,track,available,false,Song,"{""name"": ""Artist""}",Album\n'
        + '1,p,List,2,track,available,false,Song,"[""Artist"", 7]",Album\n',
        encoding="utf-8-sig",
    )

    result = load_csv(path)

    assert len(result.errors) == 2
    assert all("JSON array of strings" in error.message for error in result.errors)


def test_configured_export_directory_reads_exporter_config(tmp_path: Path) -> None:
    export_root = tmp_path / "chosen"
    export_root.mkdir()
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"schema_version": 1, "export_directory": str(export_root)}),
        encoding="utf-8",
    )

    assert configured_export_directory(
        config_path=config, fallback_directory=tmp_path / "fallback"
    ) == export_root


def test_recent_export_discovery_is_recursive_newest_first_and_limited(
    tmp_path: Path,
) -> None:
    export_root = tmp_path / "exports"
    nested = export_root / "run" / "playlists"
    nested.mkdir(parents=True)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"export_directory": str(export_root)}), encoding="utf-8"
    )
    paths: list[Path] = []
    for index in range(25):
        path = nested / f"{index:02d}.CSV"
        path.write_text("x", encoding="utf-8")
        timestamp_ns = 1_700_000_000_000_000_000 + (index * 1_000_000_000)
        os.utime(path, ns=(timestamp_ns, timestamp_ns))
        paths.append(path)
    (nested / "ignore.txt").write_text("x", encoding="utf-8")

    discovered = discover_recent_exports(config_path=config)

    assert len(discovered) == 20
    assert discovered[0] == paths[-1]
    assert discovered[-1] == paths[5]


def test_invalid_or_missing_config_uses_fallback(tmp_path: Path) -> None:
    fallback = tmp_path / "Spotify Playlist Exports"
    fallback.mkdir()
    expected = fallback / "latest.csv"
    expected.write_text("x", encoding="utf-8")
    config = tmp_path / "bad-config.json"
    config.write_text("{bad", encoding="utf-8")

    assert configured_export_directory(
        config_path=config, fallback_directory=fallback
    ) == fallback
    assert discover_recent_exports(
        config_path=config, fallback_directory=fallback
    ) == [expected]
    assert discover_recent_exports(
        config_path=config, fallback_directory=fallback, limit=0
    ) == []
