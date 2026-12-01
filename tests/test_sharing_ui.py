"""Account + sharing through the real UI, against a live sync server."""
import pytest
from PySide6.QtWidgets import QDialog

from app.core.database import Database
from app.core.settings import Settings
from app.core.theme import ThemeManager
from app.models.request import ApiRequest
from app.services.collection_service import CollectionService, CollectionServiceError
from app.ui.components import sidebar as sidebar_module
from app.ui.components.collection_tree import SHARED_ROLE
from app.ui.context import AppContext
from app.ui.dialogs.login_dialog import LoginDialog
from app.ui.dialogs.share_dialog import ShareDialog
from app.ui.main_window import MainWindow
from app.ui.sync_manager import SyncManager


def make_ctx(tmp_path, name, qapp):
    db = Database(tmp_path / f"{name}.db")
    db.migrate()
    theme = ThemeManager("light")
    theme.apply(qapp)
    ctx = AppContext(settings=Settings(db), theme=theme, collections=CollectionService(db))
    ctx.sync = SyncManager(ctx, db)
    return ctx


def login(ctx, qtbot, server, email, create=True):
    dialog = LoginDialog(ctx, create=create)
    qtbot.addWidget(dialog)
    dialog.server_input.setText(server)
    dialog.name_input.setText(email.split("@")[0].title())
    dialog.email_input.setText(email)
    dialog.password_input.setText("password123")
    dialog._submit()
    qtbot.waitUntil(lambda: dialog.result() == QDialog.DialogCode.Accepted, timeout=10_000)
    ctx.sync.wait_idle()


def test_login_errors_are_shown(tmp_path, qapp, qtbot, live_server):
    ctx = make_ctx(tmp_path, "x", qapp)
    dialog = LoginDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.server_input.setText(live_server)
    dialog.email_input.setText("ghost@x.io")
    dialog.password_input.setText("password123")
    dialog._submit()
    qtbot.waitUntil(lambda: not dialog.error_label.isHidden(), timeout=10_000)
    assert "Incorrect email or password" in dialog.error_label.text()
    dialog.server_input.setText("http://127.0.0.1:9")  # nothing listens here
    dialog._submit()
    qtbot.waitUntil(lambda: "Cannot reach" in dialog.error_label.text(), timeout=10_000)
    assert not ctx.sync.is_signed_in


def test_share_flow_between_two_users(tmp_path, qapp, qtbot, live_server, monkeypatch):
    alice, bob = make_ctx(tmp_path, "alice", qapp), make_ctx(tmp_path, "bob", qapp)
    login(alice, qtbot, live_server, "alice@x.io")
    login(bob, qtbot, live_server, "bob@x.io")
    assert alice.sync.user["email"] == "alice@x.io" and alice.sync.state == "idle"

    col = alice.collections.create_collection("Team API")
    req = alice.collections.create_request(ApiRequest(collection_id=col.id, name="Login", method="POST"))
    window_a = MainWindow(alice)
    qtbot.addWidget(window_a)
    assert window_a.account_button.text() == "Alice"

    # Share + invite through the dialog.
    dialog = ShareDialog(alice, col.id)
    qtbot.addWidget(dialog)
    assert dialog.action_button.text() == "Share Collection"
    dialog._primary_action()
    qtbot.waitUntil(lambda: alice.sync.links.get(col.id) is not None, timeout=10_000)
    alice.sync.wait_idle()
    assert dialog.invite_row.isVisibleTo(dialog)
    dialog.invite_email.setText("bob@x.io")
    dialog.invite_role.setCurrentIndex(1)  # Viewer
    dialog._invite()
    alice.sync.wait_idle()
    alice.sync.wait_idle()
    assert "bob@x.io as Viewer" in dialog.message.text()
    assert {m["email"] for m in dialog.members} == {"alice@x.io", "bob@x.io"}
    tree_item = window_a.sidebar.collections.tree.find_item(f"collection:{col.id}")
    assert tree_item.data(0, SHARED_ROLE) == "owner"

    # Bob receives it read-only.
    window_b = MainWindow(bob)
    qtbot.addWidget(window_b)
    bob.sync.sync_now()
    bob.sync.wait_idle()
    bob_cols = bob.collections.list_collections()
    assert [c.name for c in bob_cols] == ["Team API"]
    b_col = bob_cols[0].id
    assert bob.collections.shared_role(b_col) == "viewer"
    with pytest.raises(CollectionServiceError):
        bob.collections.create_request(ApiRequest(collection_id=b_col, name="x"))
    menu = window_b.sidebar.collections.build_context_menu(
        window_b.sidebar.collections.tree.find_item(f"collection:{b_col}"))
    actions = {a.text(): a.isEnabled() for a in menu.actions() if a.text()}
    assert actions["Add Request"] is False and "Leave Collection" in actions

    # Alice edits → Bob's open tab refreshes.
    b_req_id = bob.collections.requests_in(b_col)[0].id
    editor = window_b.workspace.open_request(b_req_id)
    saved = alice.collections.get_request(req.id)
    saved.name = "Sign in"
    alice.collections.update_request(saved)
    alice.sync.sync_now()
    alice.sync.wait_idle()
    bob.sync.sync_now()
    bob.sync.wait_idle()
    assert editor.title() == "Sign in"

    # Bob leaves.
    monkeypatch.setattr(sidebar_module, "confirm", lambda *a, **k: True)
    window_b.sidebar.collections.delete_item(window_b.sidebar.collections.tree.find_item(f"collection:{b_col}"))
    bob.sync.wait_idle()
    assert bob.collections.list_collections() == []
    assert window_b.workspace.tabs.count() == 0

    # Alice signs out: shared collection removed locally, back after sign-in.
    alice.sync.sign_out()
    alice.sync.wait_idle()
    assert not alice.sync.is_signed_in and alice.collections.list_collections() == []
    assert window_a.account_button.text() == "Sign In"
    login(alice, qtbot, live_server, "alice@x.io", create=False)
    alice.sync.wait_idle()
    assert [c.name for c in alice.collections.list_collections()] == ["Team API"]
