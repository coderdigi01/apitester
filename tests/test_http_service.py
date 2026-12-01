import json
import threading
import time

from app.models.request import ApiRequest, KeyValue
from app.services import http_service as hs


def body_json(resp):
    return json.loads(resp.text())


def test_get_with_params_headers_and_cookies(server):
    req = ApiRequest(url=f"{server}/items?page=2", headers=[KeyValue("X-Test", "1"), KeyValue("X-Off", "1", False)])
    resp = hs.execute(req)
    assert resp.ok and resp.status_code == 200 and resp.reason == "OK"
    data = body_json(resp)
    assert data["path"] == "/items?page=2"
    assert data["headers"]["X-Test"] == "1" and "X-Off" not in data["headers"]
    assert resp.content_type == "application/json" and resp.language() == "json"
    assert resp.cookies[0]["name"] == "session" and resp.cookies[0]["http_only"]
    assert resp.elapsed_ms > 0 and resp.total_size > resp.body_size > 0
    assert '\n  "method": "GET"' in resp.pretty_text()


def test_post_json_and_auth(server):
    req = ApiRequest(method="POST", url=f"{server}/users", body_type="json", body='{"a": 1}',
                     authorization={"type": "bearer", "bearer": {"token": "tok"}})
    data = body_json(hs.execute(req))
    assert data["body"] == '{"a": 1}'
    assert data["headers"]["Content-Type"] == "application/json"
    assert data["headers"]["Authorization"] == "Bearer tok"

    basic = ApiRequest(url=f"{server}/", authorization={"type": "basic", "basic": {"username": "u", "password": "p"}})
    assert body_json(hs.execute(basic))["headers"]["Authorization"] == "Basic dTpw"

    apikey = ApiRequest(url=f"{server}/k?x=1",
                        authorization={"type": "apikey", "apikey": {"key": "api_key", "value": "v", "in": "query"}})
    assert body_json(hs.execute(apikey))["path"] == "/k?x=1&api_key=v"


def test_urlencoded_form_data_and_binary(server, tmp_path):
    enc = ApiRequest(method="POST", url=f"{server}/", body_type="urlencoded",
                     body=json.dumps([{"key": "a", "value": "1 2"}, {"key": "b", "value": "x", "enabled": False}]))
    data = body_json(hs.execute(enc))
    assert data["body"] == "a=1+2" and data["headers"]["Content-Type"] == "application/x-www-form-urlencoded"

    upload = tmp_path / "f.txt"
    upload.write_text("file-content")
    form = ApiRequest(method="POST", url=f"{server}/", body_type="form-data",
                      body=json.dumps([{"key": "name", "value": "bob"},
                                       {"key": "doc", "value": str(upload), "type": "file"}]))
    data = body_json(hs.execute(form))
    assert data["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert 'name="name"' in data["body"] and "bob" in data["body"]
    assert 'filename="f.txt"' in data["body"] and "file-content" in data["body"]

    text_only = ApiRequest(method="POST", url=f"{server}/", body_type="form-data",
                           body=json.dumps([{"key": "k", "value": "v"}]))
    data = body_json(hs.execute(text_only))
    assert data["headers"]["Content-Type"].startswith("multipart/form-data") and 'name="k"' in data["body"]

    binary = ApiRequest(method="PUT", url=f"{server}/", body_type="binary", body=str(upload))
    data = body_json(hs.execute(binary))
    assert data["body"] == "file-content" and data["headers"]["Content-Type"] == "text/plain"


def test_all_methods(server):
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        assert body_json(hs.execute(ApiRequest(method=method, url=f"{server}/m")))["method"] == method
    head = hs.execute(ApiRequest(method="HEAD", url=f"{server}/m"))
    assert head.ok and head.body == b""


def test_gzip_and_error_status(server):
    assert body_json(hs.execute(ApiRequest(url=f"{server}/gzip"))) == {"zipped": True}
    resp = hs.execute(ApiRequest(url=f"{server}/missing"))
    assert resp.ok and resp.status_code == 404 and resp.text() == "not found"


def test_errors_are_friendly(server):
    assert "Enter a request URL" in hs.execute(ApiRequest(url="  ")).error
    assert "Unsupported protocol" in hs.execute(ApiRequest(url="ftp://x")).error
    assert "{{base_url}}" in hs.execute(ApiRequest(url="{{base_url}}/x")).error
    refused = hs.execute(ApiRequest(url="http://127.0.0.1:1/"))
    assert not refused.ok and "Could not connect" in refused.error
    timeout = hs.execute(ApiRequest(url=f"{server}/slow"), hs.HttpOptions(timeout=0.3))
    assert not timeout.ok and "0.3s" in timeout.error
    missing_file = hs.execute(ApiRequest(method="POST", url=f"{server}/", body_type="binary", body="/nope"))
    assert "not found" in missing_file.error


def test_scheme_is_added_and_variables_substituted(server):
    host = server.replace("http://", "")
    resp = hs.execute(ApiRequest(url="{{host}}/v?x={{x}}"), variables={"host": host, "x": "7"})
    assert resp.ok and body_json(resp)["path"] == "/v?x=7"


def test_cancel(server):
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    start = time.perf_counter()
    resp = hs.execute(ApiRequest(url=f"{server}/stream"), cancel=cancel)
    assert resp.cancelled and not resp.ok
    assert time.perf_counter() - start < 2


def test_format_helpers():
    assert hs.format_size(512) == "512 B" and hs.format_size(2048) == "2 KB"
    assert hs.format_size(5355) == "5.23 KB"
    assert hs.format_duration(12.4) == "12 ms" and hs.format_duration(1530) == "1.53 s"
