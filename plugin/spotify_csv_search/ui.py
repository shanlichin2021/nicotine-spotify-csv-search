"""GTK4 window for selecting Spotify CSV rows and generating Soulseek searches."""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    from gi.repository import Gio
    from gi.repository import GLib
    from gi.repository import GObject
    from gi.repository import Gtk
except ImportError as error:  # imported lazily by Plugin.open_window()
    raise RuntimeError("Nicotine+ was started without its GTK runtime") from error

from pynicotine.gtkgui.widgets.dialogs import MessageDialog
from pynicotine.gtkgui.widgets.filechooser import FileChooser

try:
    from .csv_loader import discover_recent_exports
    from .csv_loader import load_csv
    from .models import SearchOptions
    from .query_builder import generate_queries
except (ImportError, ModuleNotFoundError):
    # External plugins are loaded as loose top-level modules by Nicotine+ 3.3.x.
    from csv_loader import discover_recent_exports
    from csv_loader import load_csv
    from models import SearchOptions
    from query_builder import generate_queries


class GuiUnavailableError(RuntimeError):
    """Raised when a graphical Nicotine+ application is not active."""


class _RowItem(GObject.Object):
    def __init__(self, track):
        super().__init__()
        self.track = track


def _value(row: Any, *names: str, default=""):
    for name in names:
        value = getattr(row, name, None)
        if value is not None:
            return value
    return default


def _artist_text(row: Any) -> str:
    artists = _value(row, "artist_names", "artists", default=())
    if isinstance(artists, str):
        return artists
    return ", ".join(str(value) for value in artists)


def _row_eligible(row: Any) -> bool:
    value = getattr(row, "eligible", True)
    return bool(value() if callable(value) else value)


class SpotifyCsvSearchWindow:
    """A lazy, standalone GTK4 utility window owned by the plugin."""

    MODES = ("Track", "Album", "Artist", "All")

    def __init__(self, plugin, adapter):
        application = Gtk.Application.get_default()
        if application is None:
            raise GuiUnavailableError("no active GTK application (headless or CLI mode)")

        self.plugin = plugin
        self.adapter = adapter
        self.rows: list[Any] = []
        self._next_index = 0
        self._destroyed = False

        parent = application.get_active_window()
        self.widget = Gtk.ApplicationWindow(
            application=application,
            title="Spotify CSV Search",
            default_width=1060,
            default_height=720,
        )
        if parent is not None:
            self.widget.set_transient_for(parent)
        self.widget.connect("close-request", self._on_close_request)

        self._build_widgets()
        self._refresh_recent_files()

        last_csv = str(plugin.settings.get("last_csv", "") or "")
        if last_csv and Path(last_csv).is_file():
            self.load_file(last_csv)

    def _build_widgets(self) -> None:
        root = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8,
            margin_top=12, margin_bottom=12, margin_start=12, margin_end=12,
        )
        self.widget.set_child(root)

        file_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        file_row.append(Gtk.Label(label="Recent export:", xalign=0))
        self.recent_model = Gtk.StringList.new([])
        self.recent_dropdown = Gtk.DropDown(model=self.recent_model, hexpand=True)
        self.recent_dropdown.connect("notify::selected", self._on_recent_selected)
        file_row.append(self.recent_dropdown)
        browse = Gtk.Button(label="Browse...")
        browse.connect("clicked", self._on_browse)
        file_row.append(browse)
        root.append(file_row)

        find_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.search_entry = Gtk.SearchEntry(placeholder_text="Filter playlist rows...", hexpand=True)
        self.search_entry.connect("search-changed", self._on_filter_changed)
        find_row.append(self.search_entry)
        find_row.append(Gtk.Label(label="Query mode:"))
        self.mode_model = Gtk.StringList.new(list(self.MODES))
        self.mode_dropdown = Gtk.DropDown(model=self.mode_model)
        default_mode = str(self.plugin.settings.get("default_mode", "track")).lower()
        self.mode_dropdown.set_selected(
            {"track": 0, "album": 1, "artist": 2, "all": 3}.get(default_mode, 0)
        )
        self.mode_dropdown.connect("notify::selected", self._on_query_options_changed)
        find_row.append(self.mode_dropdown)
        root.append(find_row)

        options = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        options.append(Gtk.Label(label="Types:"))
        self.file_types_entry = Gtk.Entry(
            text=str(self.plugin.settings.get("file_types", "flac mp3 m4a ogg opus")),
            placeholder_text="flac mp3 m4a ogg opus",
            width_chars=24,
        )
        self.file_types_entry.connect("changed", self._on_query_options_changed)
        options.append(self.file_types_entry)
        options.append(Gtk.Label(label="Min kbps:"))
        self.bitrate_spinner = Gtk.SpinButton.new_with_range(0, 5000, 1)
        self.bitrate_spinner.set_value(float(self.plugin.settings.get("min_bitrate", 0) or 0))
        self.bitrate_spinner.connect("value-changed", self._on_query_options_changed)
        options.append(self.bitrate_spinner)
        self.free_slot_toggle = Gtk.CheckButton(
            label="Free slot", active=bool(self.plugin.settings.get("free_slot", False))
        )
        self.free_slot_toggle.connect("toggled", self._on_query_options_changed)
        options.append(self.free_slot_toggle)
        self.simplify_toggle = Gtk.CheckButton(
            label="Simplify titles", active=bool(self.plugin.settings.get("simplify_titles", False))
        )
        self.simplify_toggle.connect("toggled", self._on_query_options_changed)
        options.append(self.simplify_toggle)
        options.append(Gtk.Label(label="Delay:"))
        self.delay_spinner = Gtk.SpinButton.new_with_range(0.5, 30.0, 0.5)
        self.delay_spinner.set_digits(1)
        self.delay_spinner.set_value(float(self.plugin.settings.get("batch_delay", 2.0) or 2.0))
        options.append(self.delay_spinner)
        options.append(Gtk.Label(label="sec"))
        root.append(options)

        self.store = Gio.ListStore.new(_RowItem)
        self.filter = Gtk.CustomFilter.new(self._filter_row)
        self.filtered_model = Gtk.FilterListModel(model=self.store, filter=self.filter)
        self.selection = Gtk.MultiSelection(model=self.filtered_model)
        self.selection.connect("selection-changed", self._on_selection_changed)
        self.column_view = Gtk.ColumnView(model=self.selection, hexpand=True, vexpand=True)
        self._append_column("Playlist", lambda row: _value(row, "playlist_name"), expand=True)
        self._append_column("#", lambda row: _value(row, "playlist_position", "position"), width=55)
        self._append_column("Artists", _artist_text, expand=True)
        self._append_column("Track", lambda row: _value(row, "track_name", "name"), expand=True)
        self._append_column("Album", lambda row: _value(row, "album_name"), expand=True)
        self._append_column("Status", lambda row: _value(row, "item_status", "status"), width=110)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=300)
        scroller.set_child(self.column_view)
        root.append(scroller)

        self.preview_label = Gtk.Label(label="0 generated queries", xalign=0)
        root.append(self.preview_label)
        self.preview = Gtk.TextView(
            editable=False, cursor_visible=False, monospace=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
        )
        preview_scroller = Gtk.ScrolledWindow(
            hexpand=True, min_content_height=105, max_content_height=155,
        )
        preview_scroller.set_child(self.preview)
        root.append(preview_scroller)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback in (
            ("Search Next", self._on_search_next),
            ("Search Selected", self._on_search_selected),
            ("Search All", self._on_search_all),
            ("Add Selected to Wishlist", self._on_wishlist_selected),
            ("Add All to Wishlist", self._on_wishlist_all),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", callback)
            action_row.append(button)
        self.cancel_button = Gtk.Button(label="Cancel", sensitive=False)
        self.cancel_button.connect("clicked", self._on_cancel)
        action_row.append(self.cancel_button)
        root.append(action_row)

        self.progress = Gtk.ProgressBar(show_text=True)
        root.append(self.progress)
        self.status_label = Gtk.Label(label="Choose a Spotify exporter CSV.", xalign=0, wrap=True)
        root.append(self.status_label)

    def _append_column(self, title, value_callback, *, expand=False, width=None):
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup_cell)
        factory.connect("bind", self._bind_cell, value_callback)
        column = Gtk.ColumnViewColumn(title=title, factory=factory, expand=expand, resizable=True)
        if width is not None:
            column.set_fixed_width(width)
        self.column_view.append_column(column)

    @staticmethod
    def _setup_cell(_factory, list_item):
        list_item.set_child(Gtk.Label(xalign=0, ellipsize=3, margin_start=5, margin_end=5))

    @staticmethod
    def _bind_cell(_factory, list_item, value_callback):
        item = list_item.get_item()
        label = list_item.get_child()
        row = item.track
        label.set_text(str(value_callback(row) or ""))
        label.set_opacity(1.0 if _row_eligible(row) else 0.45)
        reason = str(_value(row, "disabled_reason", default="") or "")
        label.set_tooltip_text(reason or None)

    def _refresh_recent_files(self):
        recent = []
        try:
            discovered = discover_recent_exports()
            for item in discovered:
                path = getattr(item, "path", item)
                recent.append(str(path))
        except Exception as error:
            self.plugin._log_message(f"Unable to discover recent Spotify exports: {error}")

        last_csv = str(self.plugin.settings.get("last_csv", "") or "")
        if last_csv and last_csv not in recent:
            recent.insert(0, last_csv)
        self.recent_model.splice(0, self.recent_model.get_n_items(), recent[:20])
        if recent:
            self.recent_dropdown.set_selected(0)

    def _on_recent_selected(self, dropdown, _param):
        item = dropdown.get_selected_item()
        if item is not None:
            path = item.get_string()
            if Path(path).is_file() and path != self.plugin.settings.get("last_csv"):
                self.load_file(path)

    def _on_browse(self, _button):
        last_csv = str(self.plugin.settings.get("last_csv", "") or "")
        initial_folder = str(Path(last_csv).parent) if last_csv else None
        FileChooser(
            self, self._on_file_selected, title="Open Spotify Playlist CSV",
            initial_folder=initial_folder,
        ).present()

    def _on_file_selected(self, paths, _callback_data):
        if paths:
            self.load_file(paths[0])

    def load_file(self, path):
        try:
            result = load_csv(path)
        except Exception as error:
            self._notify("Unable to load CSV", str(error))
            return

        self.rows = list(getattr(result, "rows", result) or [])
        errors = list(getattr(result, "errors", ()) or ())
        self.store.remove_all()
        for row in self.rows:
            self.store.append(_RowItem(row))
        self._next_index = 0
        self.plugin.save_setting("last_csv", str(Path(path).resolve()))
        self._update_preview()

        eligible = sum(1 for row in self.rows if _row_eligible(row))
        message = f"Loaded {len(self.rows)} rows; {eligible} can be searched."
        if errors:
            message += f" {len(errors)} row warning(s) were reported."
        self.status_label.set_text(message)

    def _filter_row(self, item):
        query = self.search_entry.get_text().strip().casefold()
        if not query:
            return True
        row = item.track
        haystack = " ".join(str(value) for value in (
            _value(row, "playlist_name"),
            _value(row, "playlist_position", "position"),
            _artist_text(row),
            _value(row, "track_name", "name"),
            _value(row, "album_name"),
            _value(row, "item_status", "status"),
        )).casefold()
        return query in haystack

    def _on_filter_changed(self, _entry):
        self.filter.changed(Gtk.FilterChange.DIFFERENT)
        self._update_preview()

    def _on_selection_changed(self, selection, position, n_items):
        changed = False
        end = min(selection.get_n_items(), position + n_items)
        for index in range(position, end):
            if selection.is_selected(index) and not _row_eligible(selection.get_item(index).track):
                selection.unselect_item(index)
                changed = True
        if not changed:
            self._update_preview()

    def _selected_rows(self):
        return [
            self.selection.get_item(index).track
            for index in range(self.selection.get_n_items())
            if self.selection.is_selected(index) and _row_eligible(self.selection.get_item(index).track)
        ]

    def _all_eligible_rows(self):
        return [row for row in self.rows if _row_eligible(row)]

    def _make_options(self):
        mode_item = self.mode_dropdown.get_selected_item()
        mode = mode_item.get_string().lower() if mode_item is not None else "track"
        file_types = tuple(
            value.strip().lower().lstrip(".")
            for value in self.file_types_entry.get_text().replace(",", " ").split()
            if value.strip()
        )
        options = SearchOptions(
            mode=mode,
            file_types=file_types,
            minimum_bitrate=self.bitrate_spinner.get_value_as_int(),
            require_free_slot=self.free_slot_toggle.get_active(),
            simplify_titles=self.simplify_toggle.get_active(),
        )
        self.plugin.save_setting("file_types", " ".join(file_types))
        self.plugin.save_setting("min_bitrate", options.minimum_bitrate)
        self.plugin.save_setting("free_slot", options.require_free_slot)
        self.plugin.save_setting("default_mode", mode)
        self.plugin.save_setting("simplify_titles", options.simplify_titles)
        self.plugin.save_setting("batch_delay", self.delay_spinner.get_value())
        return options

    def _queries_for(self, rows):
        return list(generate_queries(rows, self._make_options()))

    def _update_preview(self, *_args):
        if self._destroyed:
            return
        rows = self._selected_rows() or self._all_eligible_rows()
        try:
            queries = self._queries_for(rows)
            text = "\n".join(getattr(query, "text", str(query)) for query in queries[:100])
            if len(queries) > 100:
                text += f"\n... and {len(queries) - 100} more"
            self.preview.get_buffer().set_text(text)
            self.preview_label.set_text(f"{len(queries)} generated queries")
        except Exception as error:
            self.preview.get_buffer().set_text("")
            self.preview_label.set_text("Unable to generate preview")
            self.plugin._log_message(f"Unable to generate query preview: {error}")

    def _on_query_options_changed(self, *_args):
        self._update_preview()

    def _on_search_next(self, _button):
        rows = self._all_eligible_rows()
        if not rows:
            self._notify("Nothing to search", "The CSV contains no eligible track rows.")
            return
        row = rows[self._next_index % len(rows)]
        self._next_index = (self._next_index + 1) % len(rows)
        self._confirm_batch(self._queries_for([row]))

    def _on_search_selected(self, _button):
        rows = self._selected_rows()
        if not rows:
            self._notify("Nothing selected", "Select one or more searchable rows first.")
            return
        self._confirm_batch(self._queries_for(rows))

    def _on_search_all(self, _button):
        self._confirm_batch(self._queries_for(self._all_eligible_rows()))

    def _confirm_batch(self, queries):
        if not queries:
            self._notify("Nothing to search", "No queries could be generated for these rows.")
            return
        MessageDialog(
            parent=self,
            title="Start Soulseek searches?",
            message=f"Create {len(queries)} search tab(s), paced to avoid flooding Nicotine+?",
            buttons=[("cancel", "_Cancel"), ("ok", "_Search")],
            callback=lambda _dialog, _response, data: self._begin_batch(data),
            callback_data=queries,
        ).present()

    def _begin_batch(self, queries):
        self.cancel_button.set_sensitive(True)
        self.progress.set_fraction(0.0)
        self.progress.set_text(f"Starting {len(queries)} searches...")
        options = self._make_options()
        self.adapter.start_batch(
            queries,
            options,
            delay=self.delay_spinner.get_value(),
            progress_callback=lambda done, total, text: GLib.idle_add(
                self._on_batch_progress, done, total, text
            ),
            complete_callback=lambda token, cancelled: GLib.idle_add(
                self._on_batch_complete, token, cancelled
            ),
        )

    def _on_batch_progress(self, done, total, text):
        if self._destroyed:
            return GLib.SOURCE_REMOVE
        self.progress.set_fraction(done / total if total else 0)
        self.progress.set_text(f"{done} of {total}: {text}")
        return GLib.SOURCE_REMOVE

    def _on_batch_complete(self, _token, cancelled):
        if self._destroyed:
            return GLib.SOURCE_REMOVE
        self.cancel_button.set_sensitive(False)
        self.status_label.set_text("Search batch cancelled." if cancelled else "Search batch complete.")
        return GLib.SOURCE_REMOVE

    def _on_cancel(self, _button):
        if self.adapter.cancel(show_final=False):
            self.status_label.set_text("Cancelling remaining searches...")

    def _on_wishlist_selected(self, _button):
        rows = self._selected_rows()
        if not rows:
            self._notify("Nothing selected", "Select one or more searchable rows first.")
            return
        self._add_wishes(self._queries_for(rows))

    def _on_wishlist_all(self, _button):
        self._add_wishes(self._queries_for(self._all_eligible_rows()))

    def _add_wishes(self, queries):
        added, skipped = self.adapter.add_wishes(queries)
        self.status_label.set_text(
            f"Added {added} wishlist entries; skipped {skipped} duplicates. "
            "Wishlist searches use Nicotine+'s global result filters."
        )

    def _notify(self, title, message):
        MessageDialog(parent=self, title=title, message=message).present()

    def _on_close_request(self, _widget):
        self.widget.set_visible(False)
        return True

    def present(self):
        if self._destroyed:
            raise RuntimeError("the Spotify CSV Search window was destroyed")
        self.widget.present()

    def is_visible(self):
        return not self._destroyed and self.widget.get_visible()

    def destroy(self):
        if self._destroyed:
            return
        self._destroyed = True
        self.adapter.cancel(show_final=False)
        self.widget.destroy()
