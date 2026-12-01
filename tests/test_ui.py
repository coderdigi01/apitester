"""Widget-level tests for Phase 1/2 behaviour (run headless via QT_QPA_PLATFORM=offscreen)."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QMessageBox

from app.core.settings import Settings
from app.core.theme import ThemeManager
from app.models.request import ApiRequest, KeyValue
from app.services.collection_service import CollectionService
from app.ui import widgets
from app.ui.components import request_tabs, sidebar
from app.ui.components.collection_tree import ID_ROLE, KIND_ROLE
from app.ui.context import AppContext
from app.ui.dialogs.location_dialog import LocationDialog
from app.ui.dialogs.name_dialog import NameDescriptionDialog
from app.ui.main_window import MainWindow

Indicator = QAbstractItemView.DropIndicatorPosition


@pytest.fixture
def ctx(db, qapp):
    theme = ThemeManager("dark")
    theme.apply(qapp)
    return AppContext(settings=Settings(db), theme=theme, collections=CollectionService(db))


@pytest.fixture
def window(ctx, qtbot):
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    return win


def answer_dialog(monkeypatch, *answers):
    queue = list(answers)
    monkeypatch.setattr(NameDescriptionDialog, "ask", classmethod(lambda cls, *a, **k: queue.pop(0)))


def tree_names(tree):
    return [(i.data(0, KIND_ROLE), i.text(0)) for i in tree.iter_items()]


def test_window_builds_with_empty_state(window):
    panel = window.sidebar.collections
    assert panel.stack.currentWidget() is panel.empty
    assert window.workspace.currentWidget() is window.workspace.empty


def test_collection_folder_request_lifecycle(window, ctx, monkeypatch):
    panel = window.sidebar.collections
    answer_dialog(monkeypatch, ("Shop", "desc"), ("Orders", ""), ("Admin", ""))
    panel.new_collection()
    tree = panel.tree
    col_item = tree.topLevelItem(0)
    assert col_item.text(0) == "Shop" and panel.stack.currentWidget() is tree
    panel.add_folder(col_item)
    orders = tree.find_item("folder:1")
    panel.add_folder(orders)
    assert ctx.collections.get_folder(2).parent_folder_id == 1

    panel.add_request(tree.find_item("folder:2"))
    assert window.workspace.tabs.count() == 1
    editor = window.workspace.current_editor()
    assert editor.request_id == 1 and editor.breadcrumb.text() == "Shop / Orders / Admin / "

    # Inline rename of the request propagates to the open tab.
    item = tree.find_item("request:1")
    item.setText(0, "Refund")
    assert ctx.collections.get_request(1).name == "Refund"
    assert editor.title() == "Refund" and not editor.is_dirty

    # Duplicate the collection deep-copies folders and requests.
    panel.duplicate(tree.find_item("collection:1"))
    assert [c.name for c in ctx.collections.list_collections()] == ["Shop", "Shop Copy"]
    assert len(ctx.collections.requests_in(2)) == 1

    # Delete the folder: confirmation, cascade, and the tab is closed.
    monkeypatch.setattr(sidebar, "confirm", lambda *a, **k: True)
    panel.delete_item(tree.find_item("folder:1"))
    assert ctx.collections.get_request(1) is None
    assert window.workspace.tabs.count() == 0


def test_delete_cancelled_keeps_data(window, ctx, monkeypatch):
    col = ctx.collections.create_collection("Keep")
    ctx.bus.tree_changed.emit()
    monkeypatch.setattr(sidebar, "confirm", lambda *a, **k: False)
    window.sidebar.collections.delete_item(window.sidebar.collections.tree.find_item(f"collection:{col.id}"))
    assert ctx.collections.get_collection(col.id) is not None


def test_drag_drop_resolution(window, ctx, monkeypatch):
    svc = ctx.collections
    col = svc.create_collection("C")
    a = svc.create_folder(col.id, "A")
    b = svc.create_folder(col.id, "B")
    inner = svc.create_folder(col.id, "Inner", a.id)
    r1 = svc.create_request(ApiRequest(collection_id=col.id, name="r1"))
    r2 = svc.create_request(ApiRequest(collection_id=col.id, name="r2"))
    ctx.settings.set("tree_expanded", [])
    panel = window.sidebar.collections
    panel._expanded = {f"collection:{col.id}", f"folder:{a.id}"}
    panel.refresh()
    tree = panel.tree

    def resolve(src_key, target_key, indicator):
        tree._drag_item = tree.find_item(src_key)
        target = tree.find_item(target_key)
        monkeypatch.setattr(tree, "itemAt", lambda pos: target)
        monkeypatch.setattr(tree, "dropIndicatorPosition", lambda: indicator)
        return tree._resolve_drop(None)

    # Folder onto folder → into it.
    assert resolve(f"folder:{b.id}", f"folder:{a.id}", Indicator.OnItem) == (col.id, a.id, None)
    # Folder into its own descendant → rejected.
    assert resolve(f"folder:{a.id}", f"folder:{inner.id}", Indicator.OnItem) is None
    # Request below r2 → last position among root requests.
    assert resolve(f"request:{r1.id}", f"request:{r2.id}", Indicator.BelowItem) == (col.id, None, 1)
    # Request above a folder → first request slot.
    assert resolve(f"request:{r2.id}", f"folder:{a.id}", Indicator.AboveItem) == (col.id, None, 0)

    # Apply a move through the panel and verify persistence + ordering.
    panel._on_move("request", r1.id, col.id, None, 1)
    assert [r.name for r in svc.list_requests(col.id)] == ["r2", "r1"]
    panel._on_move("folder", b.id, col.id, a.id, None)
    assert svc.get_folder(b.id).parent_folder_id == a.id
    assert tree.find_item(f"folder:{b.id}").parent().data(0, ID_ROLE) == a.id


def test_collection_reorder_by_drag(window, ctx, monkeypatch):
    svc = ctx.collections
    cols = [svc.create_collection(n) for n in "XYZ"]
    panel = window.sidebar.collections
    panel.refresh()
    tree = panel.tree
    tree._drag_item = tree.find_item(f"collection:{cols[0].id}")
    target = tree.find_item(f"collection:{cols[2].id}")
    monkeypatch.setattr(tree, "itemAt", lambda pos: target)
    monkeypatch.setattr(tree, "dropIndicatorPosition", lambda: Indicator.BelowItem)
    _, _, position = tree._resolve_drop(None)
    panel._on_collection_reorder(cols[0].id, position)
    assert [c.name for c in svc.list_collections()] == ["Y", "Z", "X"]


def test_new_request_save_flow_and_dirty_tracking(window, ctx, monkeypatch):
    col = ctx.collections.create_collection("API")
    ctx.bus.tree_changed.emit()
    ws = window.workspace
    editor = ws.new_request()
    assert not editor.is_dirty
    editor.url_input.setText("https://example.com/items")
    editor.method_combo.setCurrentText("POST")
    editor._check_dirty()
    assert editor.is_dirty and ws.tabs.tabText(0).endswith("●")

    def fake_exec(dialog):
        dialog.name_input.setText("Create item")
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0))
        return LocationDialog.DialogCode.Accepted

    monkeypatch.setattr(LocationDialog, "exec", fake_exec)
    assert ws.save_current()
    saved = ctx.collections.get_request(editor.request_id)
    assert (saved.name, saved.method, saved.collection_id) == ("Create item", "POST", col.id)
    assert not editor.is_dirty and ws.tabs.tabText(0) == "Create item"
    assert window.sidebar.collections.tree.find_item(f"request:{saved.id}") is not None

    # Editing then saving an existing request updates in place (no dialog).
    monkeypatch.setattr(LocationDialog, "exec", lambda d: pytest.fail("dialog should not open"))
    editor.headers.set_items([KeyValue("X-Trace", "1")])
    editor._check_dirty()
    assert editor.is_dirty
    assert ws.save_current()
    assert ctx.collections.get_request(saved.id).headers[0].key == "X-Trace"


def test_url_and_params_stay_in_sync(window, ctx):
    editor = window.workspace.new_request()
    editor.url_input.setText("http://h/p?a=1")
    editor._on_url_edited("http://h/p?a=1&b=2")
    assert [(p.key, p.value) for p in editor.params.items()] == [("a", "1"), ("b", "2")]
    editor.params.set_items([KeyValue("x", "9"), KeyValue("off", "1", enabled=False)])
    editor._on_params_changed()
    assert editor.url_input.text() == "http://h/p?x=9"


def test_close_dirty_tab_prompts(window, ctx, monkeypatch):
    ws = window.workspace
    editor = ws.new_request()
    editor.url_input.setText("http://changed")
    editor._check_dirty()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: None)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: None)  # Cancel
    assert not ws.close_tab(0)
    assert ws.tabs.count() == 1
    assert ws.close_tab(0, force=True)
    assert ws.tabs.count() == 0


def test_session_restores_saved_and_draft_tabs(ctx, qtbot):
    col = ctx.collections.create_collection("S")
    saved = ctx.collections.create_request(ApiRequest(collection_id=col.id, name="Saved", url="http://a"))
    first = MainWindow(ctx)
    qtbot.addWidget(first)
    editor = first.workspace.open_request(saved.id)
    editor.url_input.setText("http://edited")
    editor._check_dirty()
    draft = first.workspace.new_request()
    draft.name_input.setText("Scratch")
    first.close()

    second = MainWindow(ctx)
    qtbot.addWidget(second)
    editors = second.workspace.editors()
    assert [e.title() for e in editors] == ["Saved", "Scratch"]
    assert editors[0].request_id == saved.id and editors[0].is_dirty
    assert editors[0].url_input.text() == "http://edited"
    assert editors[1].request_id is None


def test_theme_toggle_persists(window, ctx):
    ctx.theme.toggle()
    assert ctx.settings.get("theme") == "light"
    ctx.theme.toggle()
    assert ctx.settings.get("theme") == "dark"


def test_filter_shows_matches_with_ancestors(window, ctx):
    svc = ctx.collections
    col = svc.create_collection("Shop")
    f = svc.create_folder(col.id, "Orders")
    svc.create_request(ApiRequest(collection_id=col.id, folder_id=f.id, name="Refund"))
    svc.create_request(ApiRequest(collection_id=col.id, name="Health"))
    panel = window.sidebar.collections
    panel.refresh()
    panel.filter_input.setText("refund")
    visible = [i.text(0) for i in panel.tree.iter_items() if not i.isHidden()]
    assert visible == ["Shop", "Orders", "Refund"]
    panel.filter_input.setText("zzz")
    assert panel.stack.currentWidget() is panel.no_match
    panel.filter_input.setText("")
    assert panel.stack.currentWidget() is panel.tree


def test_bulk_edit_roundtrip():
    from app.ui.components.key_value_table import format_bulk, parse_bulk

    items = [KeyValue("a", "1"), KeyValue("b", "x:y", enabled=False)]
    text = format_bulk(items)
    assert text == "a:1\n//b:x:y"
    assert [(i.key, i.value, i.enabled) for i in parse_bulk(text)] == [("a", "1", True), ("b", "x:y", False)]


def test_context_menus_and_dialogs_build(window, ctx, monkeypatch, qtbot):
    svc = ctx.collections
    col = svc.create_collection("C")
    f = svc.create_folder(col.id, "F")
    sub = svc.create_folder(col.id, "Sub", f.id)
    r = svc.create_request(ApiRequest(collection_id=col.id, folder_id=f.id, name="R"))
    panel = window.sidebar.collections
    panel.refresh()
    seen = []
    for key in (None, f"collection:{col.id}", f"folder:{f.id}", f"request:{r.id}"):
        menu = panel.build_context_menu(panel.tree.find_item(key) if key else None)
        seen.append([a.text() for a in menu.actions() if a.text()])
    assert seen[0] == ["New Collection"]
    assert "Add Folder" in seen[1] and "Move to…" not in seen[1]
    assert "Move to…" in seen[2] and "Delete" in seen[2]
    assert "Open" in seen[3]

    dialog = LocationDialog(ctx, "Move", "Move", excluded_folders=set(svc.descendant_folder_ids(f.id)),
                            initial=(col.id, None))
    qtbot.addWidget(dialog)
    items = {i.text(0): i for i in dialog.tree.findItems("*", Qt.MatchFlag.MatchWildcard | Qt.MatchFlag.MatchRecursive)}
    assert items["F"].isDisabled() and "Sub" not in items  # subtree of the moved folder is hidden
    assert dialog.location() == (col.id, None) and dialog.ok_button.isEnabled()

    nd = NameDescriptionDialog("New", "")
    qtbot.addWidget(nd)
    assert not nd.ok_button.isEnabled()
    nd.name_input.setText("x")
    assert nd.ok_button.isEnabled() and nd.values() == ("x", "")


def test_send_shows_response_and_cancel(window, server, qtbot):
    editor = window.workspace.new_request()
    editor.url_input.setText(f"{server}/hello?x=1")
    sent = []
    window.ctx.bus.request_sent.connect(lambda req, resp: sent.append(resp))
    editor.send()
    assert editor.is_sending and editor.send_button.text() == "Cancel"
    viewer = editor.response_viewer
    qtbot.waitUntil(lambda: viewer.stack.currentWidget() is viewer.response_page, timeout=5000)
    assert not editor.is_sending and editor.send_button.text() == "Send"
    assert '"path": "/hello?x=1"' in viewer.body_editor.toPlainText()
    assert viewer.section_tabs.tabText(2).startswith("Headers (") and viewer.cookies_table.rowCount() == 1
    assert viewer.format_combo.currentText() == "JSON" and viewer.status_label.text() == "200 OK"
    assert sent and sent[0].status_code == 200
    viewer.copy_body()
    from PySide6.QtGui import QGuiApplication
    assert "/hello?x=1" in QGuiApplication.clipboard().text()
    viewer.format_combo.setCurrentText("Raw")
    assert viewer.body_editor.toPlainText().startswith('{"method"')
    assert viewer.suggested_filename() == "hello.json"

    # Find in response.
    viewer.search_button.setChecked(True)
    viewer.find_input.setText("hello")
    assert viewer.find_count.text() == "1 match"
    viewer._find_step(False)
    assert viewer.find_count.text() == "1 of 1"
    viewer.search_button.setChecked(False)

    # Preview mode: JSON is shown as a tree.
    viewer.preview_button.setChecked(True)
    assert viewer.body_stack.currentWidget() is viewer.preview
    tree = viewer.preview.json_tree
    assert viewer.preview.currentWidget() is tree
    root = tree.topLevelItem(0)
    assert root.isExpanded()
    assert [root.child(i).text(0) for i in range(root.childCount())] == ["method", "path", "headers", "body"]
    viewer.preview_button.setChecked(False)
    assert viewer.body_stack.currentWidget() is viewer.body_editor

    # Errors are shown in the error state.
    editor.url_input.setText("http://127.0.0.1:1/")
    editor.send()
    qtbot.waitUntil(lambda: viewer.stack.currentWidget() is viewer.error_page, timeout=5000)
    assert "Could not connect" in viewer.error_text.text()

    # Cancel while streaming.
    editor.url_input.setText(f"{server}/stream")
    editor.send()
    editor.send()  # second press = cancel
    assert not editor.is_sending and viewer.error_title.text() == "Request cancelled"


def test_settings_dialog_saves(window, ctx, qtbot):
    from app.ui.dialogs.settings_dialog import SettingsDialog

    dialog = SettingsDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.timeout.setValue(5)
    dialog.verify_ssl.setChecked(False)
    dialog.proxy_enabled.setChecked(True)
    dialog.proxy_url.setText("http://proxy:8080")
    dialog.theme.setCurrentIndex(1)
    dialog.accept()
    from app.services.http_service import HttpOptions
    opts = HttpOptions.from_settings(ctx.settings)
    assert (opts.timeout, opts.verify_ssl, opts.proxy) == (5.0, False, "http://proxy:8080")
    assert ctx.theme.name == "light"


def test_preview_kinds(qtbot, ctx):
    import base64
    from app.services.http_service import HttpResponse
    from app.ui.components.response_viewer import ResponseViewer, format_body

    viewer = ResponseViewer(ctx.theme.palette)
    qtbot.addWidget(viewer)

    def resp(ct, body):
        return HttpResponse(ok=True, status_code=200, reason="OK", url="http://x/a",
                            headers=[("Content-Type", ct)], body=body)

    viewer.show_response(resp("text/html", b"<html><body><h1>Hello</h1></body></html>"))
    assert viewer.format_combo.currentText() == "HTML"
    viewer.preview_button.setChecked(True)
    assert "Hello" in viewer.preview.currentWidget().toPlainText()  # QTextBrowser fallback in tests

    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    viewer.show_response(resp("image/png", png))
    assert viewer.preview_button.isChecked()
    assert viewer.preview.currentWidget() is viewer.preview.image_scroll
    assert not viewer.preview.image_label.pixmap().isNull()

    viewer.preview_button.setChecked(False)
    viewer.show_response(resp("application/xml", b"<a><b x='1'>t</b></a>"))
    assert viewer.format_combo.currentText() == "XML"
    assert "<b x=\"1\">t</b>" in viewer.body_editor.toPlainText()
    assert format_body(resp("text/plain", b'{"a":1}'), "JSON")[0] == '{\n  "a": 1\n}'

    for code, expected in ((201, "success"), (302, "info"), (404, "warning"), (500, "danger")):
        r = resp("text/plain", b"x")
        r.status_code = code
        viewer.show_response(r)
        assert getattr(ctx.theme.palette, expected) in viewer.status_label.styleSheet()
