"""Launch the real UI against a throwaway data directory, seed sample data and
save screenshots. Usage: python scripts/screenshot.py <output_dir>"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APITESTER_DATA_DIR"] = tempfile.mkdtemp(prefix="apitester-shot-")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import main  # noqa: E402
from app.models.request import ApiRequest, KeyValue  # noqa: E402


def seed(svc) -> int:
    shop = svc.create_collection("Shop API", "Orders, products and customers")
    orders = svc.create_folder(shop.id, "Orders")
    admin = svc.create_folder(shop.id, "Admin", orders.id)
    products = svc.create_folder(shop.id, "Products")
    first = svc.create_request(ApiRequest(
        collection_id=shop.id, folder_id=orders.id, name="List orders", method="GET",
        url="{{base_url}}/api/orders?page=1&limit=20",
        query_params=[KeyValue("page", "1"), KeyValue("limit", "20"), KeyValue("status", "open", False)],
        headers=[KeyValue("Accept", "application/json")]))
    svc.create_request(ApiRequest(collection_id=shop.id, folder_id=orders.id, name="Create order", method="POST",
                                  url="{{base_url}}/api/orders", body_type="json", body='{"sku": "A-1", "qty": 2}'))
    svc.create_request(ApiRequest(collection_id=shop.id, folder_id=admin.id, name="Refund order", method="PATCH"))
    svc.create_request(ApiRequest(collection_id=shop.id, folder_id=products.id, name="Delete product",
                                  method="DELETE"))
    svc.create_request(ApiRequest(collection_id=shop.id, name="Health check", method="HEAD"))
    svc.create_request(ApiRequest(collection_id=shop.id, name="CORS preflight", method="OPTIONS"))
    users = svc.create_collection("Users Service")
    svc.create_request(ApiRequest(collection_id=users.id, name="Update user", method="PUT"))
    return first.id


def run(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    app, ctx = main.create_app([])
    first_id = seed(ctx.collections)
    ctx.settings.set("tree_expanded", ["collection:1", "folder:1", "folder:2"])
    window = main.MainWindow(ctx)
    window.resize(1360, 820)
    window.show()
    window.workspace.open_request(first_id)
    import threading
    from http.server import ThreadingHTTPServer
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import Handler  # local echo server used by the tests
    os.environ.pop("APITESTER_NO_WEBENGINE", None)  # conftest disables it for headless tests
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    editor = window.workspace.new_request()
    editor.url_input.setText(f"{base}/api/auth/login/")
    editor.method_combo.setCurrentText("POST")
    editor.body.set_body("json", '{\n  "mobile": 9625164791,\n  "pin": 123456\n}')
    editor.tabs.setCurrentIndex(3)
    editor.send()
    page = window.workspace.new_request()
    page.url_input.setText(f"{base}/page")
    page.send()

    def preview_page():
        window.workspace.tabs.setCurrentWidget(page)
        page.response_viewer.preview_button.setChecked(True)

    def json_tree():
        window.workspace.tabs.setCurrentWidget(editor)
        editor.response_viewer.preview_button.setChecked(True)

    steps = [
        lambda: window.workspace.tabs.setCurrentWidget(editor),
        lambda: window.grab().save(str(out_dir / "light_body.png")),
        preview_page,
        lambda: None,
        lambda: None,
        lambda: window.grab().save(str(out_dir / "light_preview_html.png")),
        json_tree,
        lambda: window.grab().save(str(out_dir / "light_preview_json.png")),
        lambda: editor.response_viewer.preview_button.setChecked(False),
        lambda: ctx.theme.set_theme("dark"),
        lambda: window.grab().save(str(out_dir / "dark_body.png")),
        app.quit,
    ]
    for i, step in enumerate(steps):
        QTimer.singleShot(400 + i * 300, step)
    app.exec()
    print("screenshots in", out_dir)


if __name__ == "__main__":
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "screenshots")
