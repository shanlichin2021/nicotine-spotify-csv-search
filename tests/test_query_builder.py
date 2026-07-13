from __future__ import annotations

import sys
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "plugin"))

from spotify_csv_search.models import (  # noqa: E402
    DEFAULT_FILE_TYPES,
    SearchOptions,
    TrackRow,
)
from spotify_csv_search.query_builder import (  # noqa: E402
    generate_queries,
    generate_query_texts,
    normalize_query,
    simplify_track_title,
)


def row(
    *,
    number: int = 2,
    title: str = "Song Title",
    artists: tuple[str, ...] = ("Primary Artist", "Guest Artist"),
    album: str = "Album Title",
    item_type: str = "track",
    item_status: str | None = None,
    is_local: bool = False,
    errors: tuple[str, ...] = (),
) -> TrackRow:
    return TrackRow(
        row_number=number,
        playlist_id="playlist",
        playlist_name="Playlist",
        playlist_position=number - 1,
        item_type=item_type,
        item_status=item_status or ("local" if is_local else "available"),
        is_local=is_local,
        track_name=title,
        artist_names=artists,
        album_name=album,
        errors=errors,
    )


def test_search_option_defaults_and_normalisation() -> None:
    defaults = SearchOptions()
    assert defaults.mode == "track"
    assert defaults.file_types == DEFAULT_FILE_TYPES
    assert defaults.minimum_bitrate == defaults.min_bitrate == 0
    assert not defaults.require_free_slot
    assert not defaults.simplify_titles

    options = SearchOptions(
        mode=" ALL ",
        file_types=(" .FLAC ", "mp3", "flac", "", ".M4A"),
        minimum_bitrate="320",  # type: ignore[arg-type]
        require_free_slot=True,
    )
    assert options.mode == "all"
    assert options.file_types == ("flac", "mp3", "m4a")
    assert options.minimum_bitrate == 320
    assert options.require_free_slot


@pytest.mark.parametrize("mode", ["", "song", "everything"])
def test_rejects_unknown_query_modes(mode: str) -> None:
    with pytest.raises(ValueError, match="Unsupported query mode"):
        SearchOptions(mode=mode)


@pytest.mark.parametrize("bitrate", [-1, "fast", None])
def test_rejects_invalid_minimum_bitrate(bitrate: object) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        SearchOptions(minimum_bitrate=bitrate)  # type: ignore[arg-type]


def test_track_mode_uses_primary_artist_and_exact_title() -> None:
    source = row(title="Song (Live Version)")
    queries = generate_queries([source])

    assert generate_query_texts([source]) == ["Primary Artist Song (Live Version)"]
    assert queries[0].text == "Primary Artist Song (Live Version)"
    assert queries[0].query == queries[0].text
    assert queries[0].query_type == "track"
    assert queries[0].source_row_numbers == (2,)


def test_album_artist_and_all_modes() -> None:
    source = row()

    assert generate_query_texts(
        [source], SearchOptions(mode="album")
    ) == ["Primary Artist Album Title"]
    assert generate_query_texts(
        [source], SearchOptions(mode="artist")
    ) == ["Primary Artist", "Guest Artist"]

    all_queries = generate_queries([source], SearchOptions(mode="all"))
    assert [(query.query_type, query.text) for query in all_queries] == [
        ("track", "Primary Artist Song Title"),
        ("album", "Primary Artist Album Title"),
        ("artist", "Primary Artist"),
        ("artist", "Guest Artist"),
    ]


def test_album_mode_skips_rows_without_an_album() -> None:
    assert generate_queries([row(album="")], SearchOptions(mode="album")) == []
    assert generate_query_texts(
        [row(album="")], SearchOptions(mode="all")
    ) == [
        "Primary Artist Song Title",
        "Primary Artist",
        "Guest Artist",
    ]


def test_artist_mode_searches_every_credited_artist_and_deduplicates() -> None:
    source = row(artists=("Artist", "Guest", "artist", "Guest"))
    assert generate_query_texts(
        [source], SearchOptions(mode="artist")
    ) == ["Artist", "Guest"]


def test_nfkc_casefold_deduplication_merges_source_rows() -> None:
    first = row(
        number=2,
        title="Caf\u00e9",
        artists=("\uff21RTIST",),
    )
    duplicate = row(
        number=8,
        title="Cafe\u0301",
        artists=("artist",),
    )

    queries = generate_queries([first, duplicate])

    assert len(queries) == 1
    assert queries[0].text == "\uff21RTIST Caf\u00e9"
    assert queries[0].source_row_numbers == (2, 8)
    assert normalize_query(queries[0].text) == normalize_query("artist Cafe\u0301")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Song - Remastered 2011", "Song"),
        ("Song (2011 Remaster)", "Song"),
        ("Song [Remastered]", "Song"),
        ("Song\u20132011 Remaster", "Song"),
        ("Song\u2014 2011", "Song"),
        ("Song: Remaster Version", "Song"),
        ("Song - 1999", "Song"),
    ],
)
def test_simplifies_only_common_trailing_remaster_and_year_markers(
    title: str, expected: str
) -> None:
    assert simplify_track_title(title) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Remastered Song",
        "Song (Live 2011)",
        "Song - Radio Edit",
        "1999",
        "Song Remaster Notes",
    ],
)
def test_title_simplification_leaves_unrelated_text_unchanged(title: str) -> None:
    assert simplify_track_title(title) == title


def test_simplification_is_opt_in_and_only_changes_track_title() -> None:
    source = row(
        title="Song - 2011 Remaster",
        album="Album - 2011 Remaster",
    )
    assert generate_query_texts([source]) == [
        "Primary Artist Song - 2011 Remaster"
    ]
    assert generate_query_texts(
        [source], SearchOptions(mode="all", simplify_titles=True)
    )[:2] == [
        "Primary Artist Song",
        "Primary Artist Album - 2011 Remaster",
    ]


def test_episode_missing_metadata_and_error_rows_are_not_generated() -> None:
    inputs = [
        row(number=2, item_type="episode"),
        row(number=3, title=""),
        row(number=4, artists=()),
        row(number=5, errors=("bad CSV",)),
        row(number=6, item_status="unavailable"),
        row(number=7, item_status="removed"),
    ]
    assert generate_queries(inputs, SearchOptions(mode="all")) == []


def test_unavailable_and_removed_are_disabled_but_restricted_is_searchable() -> None:
    unavailable = row(item_status="unavailable")
    removed = row(item_status="removed")
    restricted = row(item_status="restricted")

    assert not unavailable.eligible
    assert not removed.eligible
    assert unavailable.disabled_reason == "Unavailable or removed items are not searchable."
    assert removed.disabled_reason == "Unavailable or removed items are not searchable."
    assert restricted.eligible
    assert generate_query_texts([restricted]) == ["Primary Artist Song Title"]


def test_local_rows_are_eligible_even_when_item_type_is_blank() -> None:
    local = row(item_type="", is_local=True)
    assert local.eligible
    assert generate_query_texts([local]) == ["Primary Artist Song Title"]


def test_query_text_collapses_metadata_whitespace() -> None:
    source = row(title="  Multi\n  Space ", artists=(" Artist\tName ",))
    assert generate_query_texts([source]) == ["Artist Name Multi Space"]
