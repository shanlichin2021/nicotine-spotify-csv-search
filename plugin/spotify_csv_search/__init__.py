"""Nicotine+ plugin entrypoint for Spotify CSV searches."""

from __future__ import annotations

try:
    from pynicotine import __version__ as NICOTINE_VERSION
    from pynicotine.events import events
    from pynicotine.pluginsystem import BasePlugin
except ImportError:
    NICOTINE_VERSION = "unknown"
    events = None

    class BasePlugin:  # type: ignore[no-redef]
        core = None
        config = None

        def output(self, _text):
            return None

        def log(self, _text):
            return None

try:
    from .nicotine_adapter import NicotineAdapter
except (ImportError, ModuleNotFoundError):
    # Nicotine+ 3.3.x executes external plugin __init__.py as a loose module
    # while placing the plugin directory itself on sys.path.
    from nicotine_adapter import NicotineAdapter


class Plugin(BasePlugin):
    """Load CSV metadata and create deliberately paced Soulseek searches."""

    DEFAULT_SETTINGS = {
        "last_csv": "",
        "file_types": "flac mp3 m4a ogg opus",
        "min_bitrate": 0,
        "free_slot": False,
        "batch_delay": 2.0,
        "default_mode": "track",
        "simplify_titles": False,
        "open_on_start": False,
    }
    META_SETTINGS = {
        "last_csv": {"description": "Last Spotify CSV", "type": "string"},
        "file_types": {"description": "Allowed file types (space-separated)", "type": "string"},
        "min_bitrate": {"description": "Minimum bitrate (kbps; 0 disables)",
                        "type": "int", "minimum": 0},
        "free_slot": {"description": "Require a free upload slot", "type": "bool"},
        "batch_delay": {"description": "Seconds between searches", "type": "float",
                        "minimum": 0.5, "maximum": 30.0, "stepsize": 0.5},
        "default_mode": {"description": "Default query mode", "type": "dropdown",
                         "options": ("track", "album", "artist", "all")},
        "simplify_titles": {"description": "Simplify remaster suffixes", "type": "bool"},
        "open_on_start": {"description": "Open the CSV search window on startup", "type": "bool"},
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.settings = self.DEFAULT_SETTINGS.copy()
        self.metasettings = {key: value.copy() for key, value in self.META_SETTINGS.items()}
        self.commands = {
            "spotme": {
                "callback": self.spotme_command,
                "description": "Open the Spotify CSV Search window",
                "parameters": [],
            }
        }
        self.adapter: NicotineAdapter | None = None
        self.window = None

    def init(self):
        if self.core is None or self.config is None or events is None:
            return
        self.adapter = NicotineAdapter(self.core, self.config, events, logger=self._log_message)
        if NICOTINE_VERSION != "unknown" and not NICOTINE_VERSION.startswith("3.3."):
            self._log_message(
                f"Spotify CSV Search targets Nicotine+ 3.3.x; running {NICOTINE_VERSION}. "
                "The GUI integration may be incompatible."
            )

    def loaded_notification(self):
        if self.settings.get("open_on_start"):
            self.open_window(report_errors=False)

    def spotme_command(self, _args="", **_kwargs):
        return self.open_window(report_errors=True)

    def open_window(self, *, report_errors: bool = True) -> bool:
        if self.adapter is None:
            if report_errors:
                self.output("Spotify CSV Search is unavailable before the plugin finishes loading.")
            return False
        try:
            if self.window is None:
                try:
                    from .ui import SpotifyCsvSearchWindow
                except (ImportError, ModuleNotFoundError):
                    from ui import SpotifyCsvSearchWindow
                self.window = SpotifyCsvSearchWindow(self, self.adapter)
            self.window.present()
            return True
        except (ImportError, RuntimeError) as error:
            if report_errors:
                self.output(f"Spotify CSV Search GUI unavailable: {error}")
            else:
                self._log_message(f"Spotify CSV Search GUI unavailable: {error}")
            return False

    def save_setting(self, key: str, value) -> None:
        if key not in self.settings:
            return
        self.settings[key] = value
        try:
            self.config.write_configuration()
        except (AttributeError, OSError):
            pass

    def _log_message(self, message: str) -> None:
        try:
            self.log(message)
        except (AttributeError, TypeError):
            pass

    def _destroy(self):
        if self.window is not None:
            try:
                self.window.destroy()
            finally:
                self.window = None
        if self.adapter is not None:
            self.adapter.destroy()

    def disable(self):
        self._destroy()

    def shutdown_notification(self):
        self._destroy()


__all__ = ["Plugin"]
