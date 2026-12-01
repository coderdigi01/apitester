"""Main application window: menu bar, top bar, sidebar | workspace splitter."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QMenu, QToolButton,
    QHBoxLayout, QLabel, QMainWindow, QMessageBox, QSplitter, QVBoxLayout, QWidget,
)

from app import config
from app.core import icons
from app.ui.components.request_tabs import RequestWorkspace
from app.ui.components.sidebar import Sidebar
from app.ui.context import AppContext
from app.ui.dialogs.login_dialog import LoginDialog
from app.ui.dialogs.settings_dialog import SettingsDialog
from app.ui.widgets import button, recolor_tool_buttons, tool_button

SHORTCUTS = [
    ("New request", "Ctrl+N"),
    ("New collection", "Ctrl+Shift+N"),
    ("Send request", "Ctrl+Enter"),
    ("Save request", "Ctrl+S"),
    ("Save request as", "Ctrl+Shift+S"),
    ("Close tab", "Ctrl+W"),
    ("Next / previous tab", "Ctrl+Tab / Ctrl+Shift+Tab"),
    ("Focus URL", "Ctrl+L"),
    ("Filter collections", "Ctrl+Shift+F"),
    ("Toggle sidebar", "Ctrl+B"),
    ("Toggle dark / light theme", "Ctrl+Shift+T"),
    ("Rename selected tree item", "F2"),
    ("Delete selected tree item", "Delete"),
]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(config.APP_NAME)
        self.setMinimumSize(960, 600)
        self._build_ui()
        self._build_menus()
        self._restore_state()
        ctx.bus.status_message.connect(lambda msg: self.statusBar().showMessage(msg, 4000))
        ctx.theme.changed.connect(lambda *_: self._apply_theme())
        self._apply_theme()
        # Persist the session regularly so a crash loses little.
        self._autosave = QTimer(self, interval=30_000)
        self._autosave.timeout.connect(self._save_session)
        self._autosave.start()

    # ================================================================ layout
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QWidget(objectName="TopBar")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(12, 6, 12, 6)
        tl.setSpacing(8)
        self.logo = QLabel()
        tl.addWidget(self.logo)
        tl.addWidget(QLabel(config.APP_NAME, objectName="AppTitle"))
        tl.addSpacing(16)
        self.new_button = button("New", "primary", lambda: self.workspace.new_request())
        self.new_button.setToolTip("New request (Ctrl+N)")
        tl.addWidget(self.new_button)
        self.new_collection_button = button("New Collection", None, self._new_collection)
        tl.addWidget(self.new_collection_button)
        tl.addStretch(1)
        if self.ctx.sync is not None:
            self.sync_button = tool_button("cloud-check", "Sync", "#888", self.ctx.sync.sync_now, 18)
            tl.addWidget(self.sync_button)
            self.account_button = QToolButton(objectName="AccountButton")
            self.account_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.account_button.setIconSize(QSize(18, 18))
            self.account_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.account_button.clicked.connect(self._account_clicked)
            tl.addWidget(self.account_button)
            self.ctx.sync.account_changed.connect(lambda *_: self._update_account())
            self.ctx.sync.status_changed.connect(lambda *_: self._update_sync_status())
        self.theme_button = tool_button("moon", "Toggle theme (Ctrl+Shift+T)", "#888", self.ctx.theme.toggle, 18)
        tl.addWidget(self.theme_button)
        self.settings_button = tool_button("cog", "Settings (Ctrl+,)", "#888", self._open_settings, 18)
        tl.addWidget(self.settings_button)
        root.addWidget(top)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.sidebar = Sidebar(self.ctx)
        self.sidebar.setMinimumWidth(240)
        self.workspace = RequestWorkspace(self.ctx)
        self.workspace.setMinimumWidth(480)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.workspace)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        root.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Ready", 2000)

    def _build_menus(self) -> None:
        bar = self.menuBar()

        def action(menu, text: str, slot, shortcut=None) -> QAction:
            act = QAction(text, self)
            if shortcut is not None:
                act.setShortcut(QKeySequence(shortcut) if isinstance(shortcut, str) else shortcut)
                act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
            act.triggered.connect(slot)
            menu.addAction(act)
            return act

        file_menu = bar.addMenu("&File")
        action(file_menu, "New Request", lambda: self.workspace.new_request(), "Ctrl+N")
        action(file_menu, "New Collection…", self._new_collection, "Ctrl+Shift+N")
        file_menu.addSeparator()
        action(file_menu, "Save", lambda: self.workspace.save_current(), QKeySequence.StandardKey.Save)
        action(file_menu, "Save As…", lambda: self.workspace.save_current(True), "Ctrl+Shift+S")
        file_menu.addSeparator()
        action(file_menu, "Close Tab", self.workspace.close_current, "Ctrl+W")
        file_menu.addSeparator()
        prefs = action(file_menu, "Settings…", self._open_settings, QKeySequence.StandardKey.Preferences)
        prefs.setMenuRole(QAction.MenuRole.PreferencesRole)
        file_menu.addSeparator()
        quit_action = action(file_menu, "Quit", self.close, QKeySequence.StandardKey.Quit)
        quit_action.setMenuRole(QAction.MenuRole.QuitRole)

        request_menu = bar.addMenu("&Request")
        action(request_menu, "Send", self._send_current, "Ctrl+Return")
        enter_send = QAction(self)
        enter_send.setShortcut(QKeySequence("Ctrl+Enter"))
        enter_send.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        enter_send.triggered.connect(self._send_current)
        self.addAction(enter_send)

        view_menu = bar.addMenu("&View")
        action(view_menu, "Toggle Sidebar", self._toggle_sidebar, "Ctrl+B")
        action(view_menu, "Toggle Dark / Light Theme", self.ctx.theme.toggle, "Ctrl+Shift+T")
        view_menu.addSeparator()
        action(view_menu, "Next Tab", lambda: self.workspace.cycle(1), QKeySequence.StandardKey.NextChild)
        action(view_menu, "Previous Tab", lambda: self.workspace.cycle(-1), QKeySequence.StandardKey.PreviousChild)
        action(view_menu, "Focus URL", self._focus_url, "Ctrl+L")
        action(view_menu, "Filter Collections", self._focus_filter, "Ctrl+Shift+F")

        if self.ctx.sync is not None:
            account_menu = bar.addMenu("&Account")
            self.sign_in_action = action(account_menu, "Sign In…", self._sign_in)
            self.create_account_action = action(account_menu, "Create Account…", lambda: self._sign_in(True))
            account_menu.addSeparator()
            self.share_action = action(account_menu, "Share Selected Collection…", self._share_selected)
            self.sync_action = action(account_menu, "Sync Now", self.ctx.sync.sync_now)
            account_menu.addSeparator()
            self.sign_out_action = action(account_menu, "Sign Out", self._sign_out)

        help_menu = bar.addMenu("&Help")
        action(help_menu, "Keyboard Shortcuts", self._show_shortcuts, "Ctrl+/")
        about = action(help_menu, f"About {config.APP_NAME}", self._show_about)
        about.setMenuRole(QAction.MenuRole.AboutRole)

    # ================================================================ actions
    def _new_collection(self) -> None:
        self.sidebar.show_panel(0)
        self.sidebar.collections.new_collection()

    def _send_current(self) -> None:
        editor = self.workspace.current_editor()
        if editor:
            editor.send()

    # =============================================================== account
    def _account_clicked(self) -> None:
        if self.ctx.sync.is_signed_in:
            self.account_button.showMenu()
        else:
            self._sign_in()

    def _sign_in(self, create: bool = False) -> None:
        if LoginDialog(self.ctx, create, self).exec():
            user = self.ctx.sync.user or {}
            self.ctx.bus.status_message.emit(f"Signed in as {user.get('email', '')}")

    def _sign_out(self) -> None:
        from app.ui.widgets import confirm

        shared = len(self.ctx.sync.links.all())
        info = (f"Your {shared} shared collection{'s' if shared != 1 else ''} will be synced and then removed "
                "from this computer. They come back when you sign in again." if shared else "")
        if not confirm(self, "Sign out", "Sign out of the sync server?", "Sign Out", destructive=False,
                       informative=info):
            return

        def failed(exc):
            if confirm(self, "Could not sync", f"{exc}",
                       "Sign Out Anyway", informative="Unsynced changes to shared collections on this computer "
                                                      "will be lost."):
                self.ctx.sync.force_sign_out()

        self.ctx.sync.sign_out(on_done=lambda: self.ctx.bus.status_message.emit("Signed out"), on_error=failed)

    def _share_selected(self) -> None:
        from app.ui.components.collection_tree import COLLECTION_ROLE
        from app.ui.dialogs.share_dialog import ShareDialog

        item = self.sidebar.collections.tree.currentItem()
        if item is None:
            self.ctx.bus.status_message.emit("Select a collection in the sidebar to share it")
            return
        ShareDialog(self.ctx, item.data(0, COLLECTION_ROLE), self).exec()

    def _update_account(self) -> None:
        sync = self.ctx.sync
        if sync is None:
            return
        p = self.ctx.theme.palette
        user = sync.user
        self.account_button.setIcon(icons.icon("account", p.accent if user else p.text_muted, 18))
        if user:
            self.account_button.setText(user.get("name") or user.get("email", ""))
            self.account_button.setToolTip(f"Signed in as {user.get('email')}\n{sync.server_url}")
            menu = QMenu(self.account_button)
            header = menu.addAction(f"{user.get('email')}\n{sync.server_url}")
            header.setEnabled(False)
            menu.addSeparator()
            menu.addAction(icons.icon("cloud-sync", p.text_muted), "Sync Now", sync.sync_now)
            menu.addAction(icons.icon("share", p.text_muted), "Share Selected Collection…", self._share_selected)
            menu.addSeparator()
            menu.addAction(icons.icon("logout", p.text_muted), "Sign Out", self._sign_out)
            self.account_button.setMenu(menu)
            self.account_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        else:
            self.account_button.setText("Sign In")
            self.account_button.setToolTip("Sign in to share collections with your team")
            self.account_button.setMenu(None)
            self.account_button.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
        for act, visible in ((self.sign_in_action, not user), (self.create_account_action, not user),
                             (self.sign_out_action, bool(user)), (self.sync_action, bool(user)),
                             (self.share_action, True)):
            act.setVisible(visible)
        self._update_sync_status()

    def _update_sync_status(self) -> None:
        sync = self.ctx.sync
        p = self.ctx.theme.palette
        icon_name, color = {
            "idle": ("cloud-check", p.success), "syncing": ("cloud-sync", p.info),
            "offline": ("cloud-off", p.warning), "error": ("cloud-off", p.danger),
            "signed_out": ("cloud-off", p.text_disabled),
        }.get(sync.state, ("cloud-check", p.text_muted))
        self.sync_button.setIcon(icons.icon(icon_name, color, 18))
        self.sync_button.setIconSize(QSize(18, 18))
        self.sync_button.setToolTip(sync.status_text + ("" if sync.state == "signed_out" else "\nClick to sync now"))
        self.sync_button.setVisible(sync.is_signed_in or sync.state != "signed_out")
        if sync.state in ("offline", "error"):
            self.statusBar().showMessage(sync.status_text, 6000)

    def _open_settings(self) -> None:
        SettingsDialog(self.ctx, self).exec()

    def _toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def _focus_url(self) -> None:
        editor = self.workspace.current_editor()
        if editor:
            editor.focus_url()

    def _focus_filter(self) -> None:
        self.sidebar.setVisible(True)
        self.sidebar.show_panel(0)
        self.sidebar.collections.filter_input.setFocus()
        self.sidebar.collections.filter_input.selectAll()

    def _show_shortcuts(self) -> None:
        native = QKeySequence.SequenceFormat.NativeText
        rows = "".join(
            f"<tr><td style='padding:3px 18px 3px 0'>{label}</td><td><b>"
            f"{' / '.join(QKeySequence(k.strip()).toString(native) or k for k in keys.split('/'))}"
            f"</b></td></tr>" for label, keys in SHORTCUTS)
        QMessageBox.information(self, "Keyboard Shortcuts", f"<table>{rows}</table>")

    def _show_about(self) -> None:
        QMessageBox.about(self, f"About {config.APP_NAME}",
                          f"<b>{config.APP_NAME}</b> {config.APP_VERSION}<br><br>"
                          "A desktop API client for building, organising and testing HTTP requests.<br><br>"
                          f"Data folder:<br><code>{config.user_data_dir()}</code>")

    # ================================================================== theme
    def _apply_theme(self) -> None:
        p = self.ctx.theme.palette
        recolor_tool_buttons(self, p.text_muted)
        self.theme_button.setIcon(icons.icon("sun" if p.name == "dark" else "moon", p.text_muted, 18))
        self.theme_button.setIconSize(QSize(18, 18))
        if self.ctx.sync is not None:
            self._update_account()
        self.logo.setPixmap(icons.pixmap("api", p.accent, 22))
        self.ctx.settings.set("theme", p.name)

    # ================================================================== state
    def _restore_state(self) -> None:
        s = self.ctx.settings
        geometry = s.get("window_geometry")
        if geometry:
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode()))
        else:
            self.resize(1360, 860)
        sizes = s.get("splitter_sizes")
        self.splitter.setSizes(sizes if sizes else [300, 1060])
        self.workspace.restore_session(s.get("session"))

    def _save_session(self) -> None:
        s = self.ctx.settings
        s.update({
            "window_geometry": bytes(self.saveGeometry().toBase64()).decode(),
            "splitter_sizes": self.splitter.sizes(),
            "session": self.workspace.session_state(),
        })

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        # Unsaved drafts are persisted with the session, like other API clients.
        self._save_session()
        event.accept()
