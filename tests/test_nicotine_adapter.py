from types import SimpleNamespace

import pytest

from spotify_csv_search.models import GeneratedQuery
from spotify_csv_search.models import SearchOptions
from spotify_csv_search.nicotine_adapter import NicotineAdapter
from spotify_csv_search.nicotine_adapter import build_default_filters


class SearchStub:
    def __init__(self):
        self.calls = []
        self.shown = []
        self.wishes = []
        self.token = 100
        self.error = None

    def do_search(self, text, mode, switch_page):
        self.calls.append((text, mode, switch_page))
        if self.error:
            raise self.error
        self.token += 1

    def show_search(self, token):
        self.shown.append(token)

    def add_wish(self, text):
        self.wishes.append(text)


class SchedulerStub:
    def __init__(self):
        self.next_id = 0
        self.callbacks = {}
        self.cancelled = []

    def schedule(self, delay, callback):
        self.next_id += 1
        self.callbacks[self.next_id] = (delay, callback)
        return self.next_id

    def cancel_scheduled(self, event_id):
        self.cancelled.append(event_id)
        self.callbacks.pop(event_id, None)

    def run_next(self):
        event_id = next(iter(self.callbacks))
        _delay, callback = self.callbacks.pop(event_id)
        callback()


@pytest.fixture
def harness():
    search = SearchStub()
    core = SimpleNamespace(search=search)
    config = SimpleNamespace(sections={
        "searches": {"enablefilters": False, "defilter": ["original"]},
        "server": {"autosearch": ["Already Here"]},
    })
    scheduler = SchedulerStub()
    logs = []
    return NicotineAdapter(core, config, scheduler, logs.append), search, config, scheduler, logs


def test_build_default_filters_normalizes_values():
    options = SearchOptions(
        file_types=("FLAC", ".mp3", "flac"),
        minimum_bitrate=320,
        require_free_slot=True,
    )
    assert build_default_filters(options) == [
        "", "", "", ">=320", True, "", "flac mp3", ""
    ]


def test_search_temporarily_applies_filters_and_restores_config(harness):
    adapter, search, config, _scheduler, _logs = harness
    options = SearchOptions(file_types=("flac",), minimum_bitrate=192)

    token = adapter.search(GeneratedQuery("Artist Song", "track"), options)

    assert token == 101
    assert search.calls == [("Artist Song", "global", False)]
    assert config.sections["searches"] == {
        "enablefilters": False,
        "defilter": ["original"],
    }


def test_search_restores_filters_when_nicotine_raises(harness):
    adapter, search, config, _scheduler, _logs = harness
    search.error = RuntimeError("offline")

    with pytest.raises(RuntimeError, match="offline"):
        adapter.search("Artist Song", SearchOptions())

    assert config.sections["searches"]["enablefilters"] is False
    assert config.sections["searches"]["defilter"] == ["original"]


def test_batch_runs_first_now_paces_rest_and_shows_last(harness):
    adapter, search, _config, scheduler, _logs = harness
    progress = []
    completed = []

    count = adapter.start_batch(
        ["one", "two", "three"],
        SearchOptions(),
        delay=2,
        progress_callback=lambda *values: progress.append(values),
        complete_callback=lambda *values: completed.append(values),
    )

    assert count == 3
    assert [call[0] for call in search.calls] == ["one"]
    assert list(scheduler.callbacks.values())[0][0] == 2
    scheduler.run_next()
    scheduler.run_next()

    assert [call[0] for call in search.calls] == ["one", "two", "three"]
    assert all(call[2] is False for call in search.calls)
    assert progress == [(1, 3, "one"), (2, 3, "two"), (3, 3, "three")]
    assert search.shown == [103]
    assert completed == [(103, False)]


def test_cancel_removes_scheduled_work_and_reports_cancelled(harness):
    adapter, search, _config, scheduler, _logs = harness
    completed = []
    adapter.start_batch(
        ["one", "two"],
        SearchOptions(),
        complete_callback=lambda *values: completed.append(values),
    )
    event_id = next(iter(scheduler.callbacks))

    assert adapter.cancel() is True
    assert scheduler.cancelled == [event_id]
    assert [call[0] for call in search.calls] == ["one"]
    assert completed == [(101, True)]
    assert search.shown == []


def test_add_wishes_deduplicates_input_and_existing_values(harness):
    adapter, search, _config, _scheduler, _logs = harness

    added, skipped = adapter.add_wishes(
        ["already here", "New Query", " new query ", "Another"]
    )

    assert (added, skipped) == (2, 2)
    assert search.wishes == ["New Query", "Another"]

