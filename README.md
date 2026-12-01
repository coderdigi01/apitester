# API Tester

A cross-platform desktop API client (Windows 10/11, macOS Apple Silicon & Intel) built with
Python, **PySide6 / Qt Widgets** and **SQLite**.

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | PySide6 setup, main window, layout, dark/light themes | ✅ done |
| 2 | Collections, nested folders, requests, SQLite persistence | ✅ done |
| 3 | HTTP engine (HTTPX, worker threads) + response viewer | ✅ done |
| 4 | Environments + `{{variable}}` substitution | planned |
| 5 | History, cURL and Postman import/export, collection runner, global search | planned |
| 6 | Testing hardening, PyInstaller packaging (NSIS installer, `.app` + DMG) | planned |

## Run

```bash
python3.13 -m venv .venv          # Python 3.10–3.13
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

Windows: `.venv\Scripts\python main.py`.

Sync server for login and sharing (separate terminal):

```bash
.venv/bin/python run_server.py
```

## Test

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q tests server/tests
.venv/bin/python scripts/screenshot.py out/   # launches the real UI and saves screenshots
```

## Features so far

- Collections: create, rename (inline or dialog), describe, duplicate (deep copy), delete, reorder by drag and drop.
- Nested folders: create at any depth, rename, describe, duplicate, delete (cascades), move with
  *Move to…* or drag and drop (moving into its own subtree is blocked).
- Requests: GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS; URL with two-way query-param sync; params and headers
  tables (enable/disable, add/remove, bulk edit); No Auth / Basic / Bearer / API Key (header or query);
  bodies: none, form-data (text + file fields), x-www-form-urlencoded, JSON (highlighted, Beautify), raw, binary file.
- Multiple tabs with dirty markers, save / save-as into any collection or folder, unsaved-changes prompt,
  session restore (including unsaved drafts).
- Send (button, Enter in the URL bar, or Ctrl+Enter) on a background thread, with Cancel; response status
  pill, time, size; body as JSON / XML / HTML / Text / Raw with syntax highlighting, wrap, find (Ctrl+F),
  copy and Save Response; headers and cookies tables.
- **Preview** mode: rendered HTML (Qt WebEngine, JavaScript disabled, links blocked), images, PDFs,
  and a collapsible JSON tree.
- Typography: Inter (UI) and IBM Plex Mono (code), bundled; code font size in Settings.
- **Accounts & shared collections** through a self-hosted sync server (`server/`, see its README):
  sign in / create account, *Share…* a collection, invite teammates by email as Editor or Viewer, automatic
  background sync (after edits and every 30 s) with item-level merging, view-only enforcement, leave / delete for
  everyone, offline handling.
- Settings (gear icon): request timeout, SSL verification, follow redirects, proxy.
- Context menus, filter, keyboard shortcuts (Help → Keyboard Shortcuts), dark/light theme.

## Layout

```
main.py                         entry point (logging, excepthook, app bootstrap)
app/config.py                   app constants + per-OS data directory
app/core/                       database (migrations, transactions), settings, theme (QSS), icons
app/database/migrations/        numbered SQL migrations
app/models/                     dataclasses: Collection, Folder, ApiRequest, Environment, History
app/services/                   business logic, no Qt: collection_service, url_utils
app/ui/                         Qt layer: main_window, context (signal bus), widgets
app/ui/components/              sidebar, collection_tree, request_tabs, request_editor, key/value table,
                                auth/body editors, code editor
app/ui/dialogs/                 name/description, save/move location, settings, login, share dialogs
app/ui/sync_manager.py          account session + background sync queue
app/services/cloud_client.py    HTTP client for the sync server
app/services/sync_service.py    document export, three-way merge, apply
server/                         FastAPI sync server (accounts, shared collections, members)
tests/                          service + widget tests (pytest-qt)
```

## Data location

- Windows: `%APPDATA%\APITester`
- macOS: `~/Library/Application Support/APITester`
- Override with `APITESTER_DATA_DIR`.

Bundled assets (licences in `app/resources/fonts/`): [Material Design Icons](https://pictogrammers.com/library/mdi/),
[Inter](https://rsms.me/inter/) and [IBM Plex Mono](https://github.com/IBM/plex) (SIL Open Font License).
