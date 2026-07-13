# Spotify CSV Search for Nicotine+

Spotify CSV Search is a Nicotine+ 3.3.x plugin that turns Spotify Playlist Exporter schema v1 rows into Soulseek searches. It is developed and validated against Nicotine+ 3.3.10 on Windows.

The plugin only creates searches and wishlist entries. It never chooses a result or downloads a file automatically.

## Install

Requirements:

- Nicotine+ 3.3.10 (other 3.3.x releases may work but are not the validation target)
- Python 3.12 or newer for development and tests
- A CSV produced by Spotify Playlist Exporter using schema version 1

From PowerShell in this repository:

~~~powershell
.\install.ps1
~~~

The installer validates the package and copies **plugin\spotify_csv_search** to **%APPDATA%\nicotine\plugins\spotify_csv_search**. If that exact plugin is already installed, the installer moves it to a timestamped backup under **%APPDATA%\nicotine\plugin-backups** before updating. It refuses to overwrite a folder that does not identify itself as Spotify CSV Search.

In Nicotine+, open **Preferences > Plugins**, enable **Spotify CSV Search**, and reload or restart Nicotine+ if it was already running. Type **/spotme** in a supported chat input to open the plugin window.

To remove the plugin safely:

~~~powershell
.\uninstall.ps1
~~~

The uninstaller only moves an install that passes the exact plugin identity check, and retains a timestamped safety backup. Both scripts support **-DestinationRoot** for a non-default Nicotine+ data directory and **-WhatIf** for a dry run.

## Workflow

1. Export one or more playlists with Spotify Playlist Exporter.
2. Open the plugin window with **/spotme**, or enable **Open on Startup** in plugin settings.
3. Pick a recently discovered export or browse to a schema v1 CSV. Recent discovery reads the export_directory value from %APPDATA%\SpotifyPlaylistExporter\config.json and falls back to Documents\Spotify Playlist Exports; it lists candidates but never starts searches automatically.
4. Filter the table and select playlist rows. Episodes and rows without enough searchable metadata are shown as unavailable and cannot be queued.
5. Choose a query mode:
   - **Track** - primary artist and track title.
   - **Album** - primary artist and album title.
   - **Artist** - one search for every credited artist.
   - **All** - track, album, and artist searches together.
6. Preview the generated, deduplicated queries, then choose an immediate search or wishlist action.

The window provides **Search Next**, **Search Selected**, **Search All**, **Add Selected to Wishlist**, **Add All to Wishlist**, and **Cancel**. Full and selected batches show a query count before starting. Immediate searches are paced by the configured delay, remain cancellable while queued, and leave the final query visible in Nicotine+'s search tabs.

Duplicate playlist rows do not create duplicate normalized searches. Album and artist queries are also deduplicated across the selection. Exact Spotify titles are retained unless **Simplify Titles** is enabled, which removes common trailing remaster/year suffixes.

## Settings and result filters

Defaults can be changed in the plugin window and in Nicotine+'s Plugin Settings:

- **Query mode:** Track, Album, Artist, or All.
- **File types:** defaults to **flac mp3 m4a ogg opus**; enter space-separated extensions, including alternatives such as **mp4**.
- **Minimum bitrate:** defaults to 0, meaning unrestricted.
- **Require free upload slot:** defaults to off.
- **Batch delay:** defaults to 2 seconds and accepts 0.5-30 seconds.
- **Simplify Titles:** defaults to off.
- **Open on Startup:** defaults to off.
- **Last CSV:** remembered for reopening. The exporter directory is read from Spotify Playlist Exporter's config as described above.

File type, bitrate, and free-slot filters are attached to immediate search tabs created by this plugin. The plugin restores the user's existing Nicotine+ global defaults after creating each tab.

Nicotine+'s wishlist API does not support result filters per wishlist entry. Wishlist searches therefore use Nicotine+'s current global search filters, not the plugin window's per-batch file type, bitrate, or free-slot selections.

## CSV compatibility and limitations

- Input must be a UTF-8 or UTF-8-with-BOM Spotify Playlist Exporter CSV with **schema_version** equal to 1 and the required metadata columns.
- Artist arrays are read from the JSON-array cells emitted by the exporter.
- Playlist order and valid local-track metadata are retained. Malformed rows are reported without crashing the whole import.
- Episodes and unavailable or removed items are not searched.
- Search quality still depends on how Soulseek users name their shared files. Preview queries before launching a large batch.
- Nicotine+ 3.3.10 is the supported target. The plugin logs a compatibility warning when loaded by an unsupported Nicotine+ version.
- The plugin does not call Spotify, scrape Spotify, inspect audio content, select search results, or download files.

## Development and tests

The plugin has no third-party Python runtime dependencies. Nicotine+ provides the host APIs and GTK bindings when the plugin runs.

Run the automated suite from the repository root:

~~~powershell
py -3.12 -m pytest
~~~

For a local integration check, run the installer, enable the plugin in Nicotine+ 3.3.10, open **/spotme**, load a real exporter CSV, verify previews and filters, start and cancel a paced batch, and add a small deduplicated selection to the wishlist.

## Related project

[Spotify Playlist Exporter](https://github.com/shanlichin2021/spotify-playlist-exporter) is the companion Windows app that produces the schema v1 CSVs this plugin reads.

## License

Copyright (C) 2026 Spotify CSV Search contributors.

This project is free software licensed under the GNU General Public License, version 3 or (at your option) any later version. See [LICENSE](LICENSE).
