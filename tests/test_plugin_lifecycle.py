import importlib.util
import sys
from types import ModuleType
from types import SimpleNamespace
from pathlib import Path

import spotify_csv_search as plugin_module
from spotify_csv_search import Plugin


class SchedulerStub:
    def schedule(self, _delay, _callback):
        return 1

    def cancel_scheduled(self, _event_id):
        return None


def make_plugin(monkeypatch):
    monkeypatch.setattr(plugin_module, "events", SchedulerStub())
    plugin = Plugin()
    plugin.core = SimpleNamespace(search=SimpleNamespace())
    plugin.config = SimpleNamespace(
        sections={"searches": {}, "server": {"autosearch": []}},
        write_configuration=lambda: None,
    )
    plugin.init()
    return plugin


def test_settings_and_command_contract(monkeypatch):
    plugin = make_plugin(monkeypatch)

    assert plugin.settings == {
        "last_csv": "",
        "file_types": "flac mp3 m4a ogg opus",
        "min_bitrate": 0,
        "free_slot": False,
        "batch_delay": 2.0,
        "default_mode": "track",
        "simplify_titles": False,
        "open_on_start": False,
    }
    assert plugin.commands["spotme"]["callback"] == plugin.spotme_command
    assert "spotifycsv" not in plugin.commands
    assert plugin.window is None


def test_command_lazily_creates_and_reuses_window(monkeypatch):
    plugin = make_plugin(monkeypatch)
    created = []

    class WindowStub:
        def __init__(self, owner, adapter):
            created.append((owner, adapter))
            self.present_count = 0

        def present(self):
            self.present_count += 1

        def destroy(self):
            return None

    ui_module = ModuleType("spotify_csv_search.ui")
    ui_module.SpotifyCsvSearchWindow = WindowStub
    monkeypatch.setitem(sys.modules, "spotify_csv_search.ui", ui_module)

    assert plugin.spotme_command() is True
    assert plugin.spotme_command() is True
    assert len(created) == 1
    assert plugin.window.present_count == 2


def test_open_on_start_remains_closed_by_default(monkeypatch):
    plugin = make_plugin(monkeypatch)
    calls = []
    monkeypatch.setattr(plugin, "open_window", lambda **kwargs: calls.append(kwargs))

    plugin.loaded_notification()
    assert calls == []

    plugin.settings["open_on_start"] = True
    plugin.loaded_notification()
    assert calls == [{"report_errors": False}]


def test_disable_destroys_window_and_cancels_adapter(monkeypatch):
    plugin = make_plugin(monkeypatch)
    state = {"window": 0, "adapter": 0}

    plugin.window = SimpleNamespace(
        destroy=lambda: state.__setitem__("window", state["window"] + 1)
    )
    plugin.adapter = SimpleNamespace(
        destroy=lambda: state.__setitem__("adapter", state["adapter"] + 1)
    )

    plugin.disable()

    assert state == {"window": 1, "adapter": 1}
    assert plugin.window is None


def test_gui_unavailable_is_reported_without_crashing(monkeypatch):
    plugin = make_plugin(monkeypatch)
    messages = []
    monkeypatch.setattr(plugin, "output", messages.append)

    ui_module = ModuleType("spotify_csv_search.ui")

    class BrokenWindow:
        def __init__(self, *_args):
            raise RuntimeError("headless")

    ui_module.SpotifyCsvSearchWindow = BrokenWindow
    monkeypatch.setitem(sys.modules, "spotify_csv_search.ui", ui_module)

    assert plugin.open_window() is False
    assert messages == ["Spotify CSV Search GUI unavailable: headless"]


def test_nicotine_loose_module_loader_can_import_entrypoint(monkeypatch):
    plugin_dir = Path(__file__).parents[1] / "plugin" / "spotify_csv_search"
    monkeypatch.syspath_prepend(str(plugin_dir))
    spec = importlib.util.spec_from_file_location(
        "spotify_csv_search_loose_test", plugin_dir / "__init__.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    instance = module.Plugin()

    assert instance.__class__.__name__ == "Plugin"
    assert "spotme" in instance.commands
    assert "spotifycsv" not in instance.commands

    class LooseWindow:
        def __init__(self, owner, adapter):
            self.owner = owner
            self.adapter = adapter
            self.presented = False

        def present(self):
            self.presented = True

    loose_ui = ModuleType("ui")
    loose_ui.SpotifyCsvSearchWindow = LooseWindow
    monkeypatch.setitem(sys.modules, "ui", loose_ui)
    instance.adapter = object()

    assert instance.open_window() is True
    assert instance.window.presented is True
