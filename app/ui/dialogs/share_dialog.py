"""Share a collection: upload it, invite people by email (Editor / Viewer),
change roles, remove members, or leave."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from app.core import icons
from app.ui.context import AppContext
from app.ui.dialogs.login_dialog import LoginDialog
from app.ui.widgets import button, confirm

ROLE_LABELS = {"owner": "Owner", "editor": "Editor", "viewer": "Viewer"}


class ShareDialog(QDialog):
    def __init__(self, ctx: AppContext, collection_id: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.sync = ctx.sync
        self.collection_id = collection_id
        self.members: list[dict] = []
        col = ctx.collections.get_collection(collection_id)
        self.setWindowTitle(f"Share “{col.name}”" if col else "Share")
        self.resize(560, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(10)

        self.title = QLabel(f"Share “{col.name}”" if col else "Share", objectName="EmptyTitle")
        layout.addWidget(self.title)
        self.info = QLabel()
        self.info.setProperty("muted", True)
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        # signed out / local-only actions
        self.action_button = button("", "primary", self._primary_action)
        action_row = QHBoxLayout()
        action_row.addWidget(self.action_button)
        action_row.addStretch(1)
        layout.addLayout(action_row)

        # invite row (owner)
        self.invite_row = QWidget()
        il = QHBoxLayout(self.invite_row)
        il.setContentsMargins(0, 6, 0, 0)
        il.setSpacing(6)
        self.invite_email = QLineEdit(placeholderText="Invite by email, e.g. teammate@company.com")
        self.invite_role = QComboBox()
        self.invite_role.addItem("Editor", "editor")
        self.invite_role.addItem("Viewer", "viewer")
        self.invite_button = button("Invite", "primary", self._invite)
        self.invite_email.returnPressed.connect(self._invite)
        il.addWidget(self.invite_email, 1)
        il.addWidget(self.invite_role)
        il.addWidget(self.invite_button)
        layout.addWidget(self.invite_row)

        self.members_label = QLabel("People with access", objectName="SectionTitle")
        layout.addWidget(self.members_label)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Member", "Role", ""])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 120)
        self.table.setColumnWidth(2, 40)
        layout.addWidget(self.table, 1)

        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        footer = QHBoxLayout()
        self.leave_button = button("Leave Collection", "danger", self._leave)
        footer.addWidget(self.leave_button)
        footer.addStretch(1)
        self.sync_button = button("Sync Now", None, self.sync.sync_now)
        footer.addWidget(self.sync_button)
        footer.addWidget(button("Done", None, self.accept))
        layout.addLayout(footer)

        self.sync.account_changed.connect(lambda *_: self.refresh())
        self.refresh()

    # ================================================================ state
    def link(self):
        return self.sync.links.get(self.collection_id)

    def refresh(self) -> None:
        signed_in = self.sync.is_signed_in
        link = self.link() if signed_in else None
        owner = link is not None and link.role == "owner"
        if not signed_in:
            self.info.setText("Sign in to your team's sync server to share this collection with other people.")
            self.action_button.setText("Sign In…")
        elif link is None:
            self.info.setText(
                f"Sharing uploads this collection to {self.sync.server_url}. People you invite will see it in "
                "their sidebar and get updates automatically. Editors can change it; Viewers can only read and "
                "send its requests.")
            self.action_button.setText("Share Collection")
        else:
            role = ROLE_LABELS.get(link.role, link.role)
            owner_text = "you" if owner else (link.owner_email or "another user")
            self.info.setText(f"Shared collection · owned by {owner_text} · your role: {role}. "
                              "Changes sync automatically.")
        self.action_button.setVisible(not signed_in or link is None)
        self.action_button.setEnabled(True)
        self.invite_row.setVisible(owner)
        for w in (self.members_label, self.table, self.sync_button):
            w.setVisible(link is not None)
        self.leave_button.setVisible(link is not None and not owner)
        if link is not None:
            self._load_members()

    def _primary_action(self) -> None:
        if not self.sync.is_signed_in:
            if LoginDialog(self.ctx, parent=self).exec() == QDialog.DialogCode.Accepted:
                self.refresh()
            return
        self.action_button.setEnabled(False)
        self.action_button.setText("Sharing…")
        self.sync.share(self.collection_id, on_done=lambda _link: (self._ok("Collection shared. Invite people "
                                                                            "below."), self.refresh()),
                        on_error=self._fail)

    # ============================================================== members
    def _load_members(self) -> None:
        link = self.link()
        self.sync.call(lambda c: c.members(link.remote_id), self._show_members, self._fail)

    def _show_members(self, members: list[dict]) -> None:
        self.members = members
        link = self.link()
        if link is None:
            return
        is_owner = link.role == "owner"
        me = (self.sync.user or {}).get("id")
        muted = self.ctx.theme.palette.text_muted
        self.table.setRowCount(len(members))
        for row, member in enumerate(members):
            label = member["name"] or member["email"]
            text = f"{label}  ({member['email']})" if member["name"] else label
            if member["user_id"] == me:
                text += "  — you"
            self.table.setItem(row, 0, QTableWidgetItem(text))
            if is_owner and member["role"] != "owner":
                combo = QComboBox()
                combo.addItem("Editor", "editor")
                combo.addItem("Viewer", "viewer")
                combo.setCurrentIndex(0 if member["role"] == "editor" else 1)
                combo.currentIndexChanged.connect(
                    lambda _i, c=combo, m=member: self._change_role(m, c.currentData()))
                self.table.setCellWidget(row, 1, combo)
                remove = QToolButton()
                remove.setAutoRaise(True)
                remove.setIcon(icons.icon("delete", muted))
                remove.setIconSize(QSize(16, 16))
                remove.setToolTip("Remove access")
                remove.clicked.connect(lambda _=False, m=member: self._remove(m))
                self.table.setCellWidget(row, 2, remove)
            else:
                self.table.removeCellWidget(row, 1)
                self.table.removeCellWidget(row, 2)
                self.table.setItem(row, 1, QTableWidgetItem(ROLE_LABELS.get(member["role"], member["role"])))
                self.table.setItem(row, 2, QTableWidgetItem(""))

    def _invite(self) -> None:
        email = self.invite_email.text().strip()
        if not email:
            return
        link, role = self.link(), self.invite_role.currentData()
        self.invite_button.setEnabled(False)

        def done(member):
            self.invite_button.setEnabled(True)
            self.invite_email.clear()
            self._ok(f"Shared with {member['email']} as {ROLE_LABELS[member['role']]}.")
            self._load_members()

        def failed(exc):
            self.invite_button.setEnabled(True)
            self._fail(exc)

        self.sync.call(lambda c: c.add_member(link.remote_id, email, role), done, failed)

    def _change_role(self, member: dict, role: str) -> None:
        link = self.link()
        self.sync.call(lambda c: c.add_member(link.remote_id, member["email"], role),
                       lambda m: self._ok(f"{m['email']} is now {ROLE_LABELS[m['role']]}."), self._fail)

    def _remove(self, member: dict) -> None:
        if not confirm(self, "Remove access", f"Remove {member['email']} from this collection?", "Remove"):
            return
        link = self.link()
        self.sync.call(lambda c: c.remove_member(link.remote_id, member["user_id"]),
                       lambda _r: (self._ok(f"Removed {member['email']}."), self._load_members()), self._fail)

    def _leave(self) -> None:
        if not confirm(self, "Leave collection", "Leave this shared collection?",
                       "Leave", informative="It will be removed from this computer. The owner can invite you "
                                            "again later."):
            return
        self.sync.delete_shared(self.collection_id, on_done=self.accept, on_error=self._fail)

    # =============================================================== output
    def _ok(self, text: str) -> None:
        self.message.setStyleSheet(f"color: {self.ctx.theme.palette.success};")
        self.message.setText(text)

    def _fail(self, exc: Exception) -> None:
        self.message.setStyleSheet(f"color: {self.ctx.theme.palette.danger};")
        self.message.setText(str(exc))
        self.action_button.setEnabled(True)
        if self.action_button.isVisible() and self.sync.is_signed_in and self.link() is None:
            self.action_button.setText("Share Collection")
