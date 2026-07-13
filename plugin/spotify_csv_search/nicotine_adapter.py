"""Small, testable bridge between generated queries and Nicotine+ internals."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from copy import deepcopy
from typing import Any


def build_default_filters(options: Any) -> list[Any]:
    """Return Nicotine+'s ordered eight-field default result filter list."""
    bitrate = int(getattr(options, "minimum_bitrate", 0) or 0)
    file_types = getattr(options, "file_types", "") or ""
    if not isinstance(file_types, str):
        file_types = " ".join(str(value) for value in file_types)
    extensions = []
    for value in file_types.replace(",", " ").split():
        value = value.strip().lower().lstrip(".")
        if value and value not in extensions:
            extensions.append(value)
    return ["", "", "", f">={bitrate}" if bitrate > 0 else "",
            bool(getattr(options, "require_free_slot", False)), "",
            " ".join(extensions), ""]


def query_text(query: Any) -> str:
    """Accept both GeneratedQuery instances and plain strings."""
    return str(getattr(query, "text", query)).strip()


class NicotineAdapter:
    """Execute searches without leaking temporary global filter settings."""

    def __init__(self, core: Any, config: Any, scheduler: Any,
                 logger: Callable[[str], None] | None = None):
        self.core = core
        self.config = config
        self.scheduler = scheduler
        self.logger = logger or (lambda _message: None)
        self._scheduled_event_id: int | None = None
        self._pending: list[Any] = []
        self._options: Any = None
        self._delay = 2.0
        self._completed = 0
        self._last_token: int | None = None
        self._progress_callback: Callable[[int, int, str], None] | None = None
        self._complete_callback: Callable[[int | None, bool], None] | None = None
        self._total = 0
        self._cancelled = False

    @property
    def is_running(self) -> bool:
        return bool(self._pending or self._scheduled_event_id is not None)

    def search(self, query: Any, options: Any, *, switch_page: bool = False) -> int | None:
        """Create one global search tab with plugin-specific result filters."""
        text = query_text(query)
        if not text:
            return None
        searches = self.config.sections["searches"]
        old_enabled = searches.get("enablefilters", False)
        old_filters = deepcopy(searches.get("defilter", []))
        try:
            searches["enablefilters"] = True
            searches["defilter"] = build_default_filters(options)
            self.core.search.do_search(text, mode="global", switch_page=switch_page)
            return getattr(self.core.search, "token", None)
        finally:
            searches["enablefilters"] = old_enabled
            searches["defilter"] = old_filters

    def start_batch(self, queries: Iterable[Any], options: Any, *, delay: float = 2.0,
                    progress_callback: Callable[[int, int, str], None] | None = None,
                    complete_callback: Callable[[int | None, bool], None] | None = None) -> int:
        """Run the first query now, then pace remaining queries through events.schedule."""
        self.cancel(show_final=False)
        self._pending = [query for query in queries if query_text(query)]
        self._options = options
        self._delay = max(0.5, min(30.0, float(delay)))
        self._progress_callback = progress_callback
        self._complete_callback = complete_callback
        self._total = len(self._pending)
        self._completed = 0
        self._last_token = None
        self._cancelled = False
        if not self._pending:
            self._finish(cancelled=False, show_final=False)
            return 0
        self._run_next()
        return self._total

    def _run_next(self) -> None:
        self._scheduled_event_id = None
        if self._cancelled or not self._pending:
            self._finish(cancelled=self._cancelled, show_final=not self._cancelled)
            return
        query = self._pending.pop(0)
        text = query_text(query)
        try:
            token = self.search(query, self._options, switch_page=False)
            if token is not None:
                self._last_token = token
        except Exception as error:
            self.logger(f'Unable to search for "{text}": {error}')
        self._completed += 1
        if self._progress_callback is not None:
            self._progress_callback(self._completed, self._total, text)
        if self._pending:
            self._scheduled_event_id = self.scheduler.schedule(self._delay, self._run_next)
        else:
            self._finish(cancelled=False, show_final=True)

    def _finish(self, *, cancelled: bool, show_final: bool) -> None:
        self._pending.clear()
        self._scheduled_event_id = None
        last_token = self._last_token
        callback = self._complete_callback
        self._complete_callback = None
        if show_final and last_token is not None:
            try:
                self.core.search.show_search(last_token)
            except Exception as error:
                self.logger(f"Unable to show the final search tab: {error}")
        if callback is not None:
            callback(last_token, cancelled)

    def cancel(self, *, show_final: bool = False) -> bool:
        """Cancel future searches. Already-created search tabs are left intact."""
        had_work = self.is_running
        self._cancelled = True
        if self._scheduled_event_id is not None:
            self.scheduler.cancel_scheduled(self._scheduled_event_id)
            self._scheduled_event_id = None
        if had_work:
            self._finish(cancelled=True, show_final=show_final)
        else:
            self._pending.clear()
        return had_work

    def add_wishes(self, queries: Iterable[Any]) -> tuple[int, int]:
        """Add case-insensitively deduplicated wishlist entries."""
        existing_values = self.config.sections.get("server", {}).get("autosearch", [])
        seen = {str(value).strip().casefold() for value in existing_values if str(value).strip()}
        added = skipped = 0
        for query in queries:
            text = query_text(query)
            key = text.casefold()
            if not text or key in seen:
                skipped += 1
                continue
            self.core.search.add_wish(text)
            seen.add(key)
            added += 1
        return added, skipped

    def destroy(self) -> None:
        self.cancel(show_final=False)
