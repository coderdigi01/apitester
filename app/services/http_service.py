"""HTTP execution engine (HTTPX). Qt-free: runs in a worker thread and returns
an :class:`HttpResponse` describing either the response or a friendly error."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import ssl
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import urlencode

import httpx

from app import config
from app.models.request import ApiRequest, KeyValue
from app.services.url_utils import split_url
from app.services.variables import substitute, unresolved

USER_AGENT = f"{config.APP_ID}/{config.APP_VERSION}"
MAX_BODY_BYTES = 100 * 1024 * 1024  # stop reading beyond 100 MB


class RequestCancelled(Exception):
    pass


class RequestBuildError(Exception):
    """The request cannot be sent as configured (bad URL, missing file …)."""


@dataclass
class HttpOptions:
    timeout: float = 30.0            # seconds, 0 = no timeout
    verify_ssl: bool = True
    follow_redirects: bool = True
    proxy: str | None = None

    @classmethod
    def from_settings(cls, settings) -> "HttpOptions":
        proxy = settings.get("proxy_url", "").strip() if settings.get("proxy_enabled") else ""
        return cls(timeout=float(settings.get("request_timeout", 30.0) or 0),
                   verify_ssl=bool(settings.get("verify_ssl", True)),
                   follow_redirects=bool(settings.get("follow_redirects", True)),
                   proxy=proxy or None)


@dataclass
class HttpResponse:
    ok: bool = False                       # a response was received (any status)
    status_code: int = 0
    reason: str = ""
    http_version: str = ""
    url: str = ""                          # final URL (after redirects)
    method: str = ""
    elapsed_ms: float = 0.0
    headers: list[tuple[str, str]] = field(default_factory=list)
    cookies: list[dict[str, Any]] = field(default_factory=list)
    body: bytes = b""
    truncated: bool = False
    error: str = ""                        # user-facing message
    error_detail: str = ""
    cancelled: bool = False

    @property
    def body_size(self) -> int:
        return len(self.body)

    @property
    def headers_size(self) -> int:
        return sum(len(k) + len(v) + 4 for k, v in self.headers)

    @property
    def total_size(self) -> int:
        return self.body_size + self.headers_size

    def header(self, name: str, default: str = "") -> str:
        name = name.lower()
        return next((v for k, v in self.headers if k.lower() == name), default)

    @property
    def content_type(self) -> str:
        return self.header("content-type").split(";")[0].strip().lower()

    @property
    def charset(self) -> str:
        for part in self.header("content-type").split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.lower() == "charset" and value:
                return value.strip('"\'')
        return "utf-8"

    def text(self) -> str:
        try:
            return self.body.decode(self.charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def is_binary(self) -> bool:
        ct = self.content_type
        if ct.startswith("text/") or any(t in ct for t in ("json", "xml", "javascript", "html", "x-www-form")):
            return False
        if ct.startswith(("image/", "audio/", "video/", "font/")) or ct in (
                "application/octet-stream", "application/pdf", "application/zip"):
            return True
        return b"\x00" in self.body[:4096]

    def language(self) -> str:
        ct = self.content_type
        if "json" in ct:
            return "json"
        if "html" in ct:
            return "html"
        if "xml" in ct:
            return "xml"
        stripped = self.body[:1].strip() or self.body.lstrip()[:1]
        if stripped in (b"{", b"["):
            return "json"
        return "text"

    def pretty_text(self) -> str:
        text = self.text()
        if self.language() == "json":
            try:
                return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
            except ValueError:
                return text
        return text


# ====================================================================== build
def _enabled(items: list[KeyValue], variables: Mapping[str, str]) -> list[tuple[str, str]]:
    return [(substitute(i.key, variables), substitute(i.value, variables))
            for i in items if i.enabled and i.key]


def _has_header(headers: list[tuple[str, str]], name: str) -> bool:
    return any(k.lower() == name.lower() for k, _ in headers)


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url:
        raise RequestBuildError("Enter a request URL")
    if "://" not in url:
        url = "http://" + url
    scheme = url.split("://", 1)[0].lower()
    if scheme not in ("http", "https"):
        raise RequestBuildError(f"Unsupported protocol “{scheme}://”. Use http:// or https://")
    return url


def build_request(req: ApiRequest, variables: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Translate an :class:`ApiRequest` into ``httpx.Client.build_request`` kwargs."""
    variables = variables or {}
    texts = [req.url] + [f"{h.key}{h.value}" for h in req.headers if h.enabled]
    if req.body_type in ("json", "raw"):
        texts.append(req.body)
    missing = unresolved(texts, variables)
    if missing:
        names = ", ".join("{{%s}}" % m for m in missing)
        raise RequestBuildError(f"Unresolved variable{'s' if len(missing) > 1 else ''}: {names}")

    url = normalize_url(substitute(req.url, variables))
    headers = _enabled(req.headers, variables)
    extra_query: list[tuple[str, str]] = []

    auth = req.authorization or {}
    auth_type = auth.get("type", "none")
    if auth_type == "basic":
        basic = auth.get("basic", {})
        user = substitute(basic.get("username", ""), variables)
        password = substitute(basic.get("password", ""), variables)
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers.append(("Authorization", f"Basic {token}"))
    elif auth_type == "bearer":
        token = substitute(auth.get("bearer", {}).get("token", ""), variables)
        headers.append(("Authorization", f"Bearer {token}"))
    elif auth_type == "apikey":
        apikey = auth.get("apikey", {})
        key = substitute(apikey.get("key", ""), variables)
        value = substitute(apikey.get("value", ""), variables)
        if key:
            (extra_query if apikey.get("in") == "query" else headers).append((key, value))

    if extra_query:
        base, query, fragment = split_url(url)
        joined = "&".join(filter(None, [query or "", urlencode(extra_query)]))
        url = f"{base}?{joined}" + (f"#{fragment}" if fragment else "")

    kwargs: dict[str, Any] = {"method": req.method.upper(), "url": url}
    body_type = req.body_type

    if body_type == "json":
        kwargs["content"] = substitute(req.body, variables).encode("utf-8")
        if not _has_header(headers, "content-type"):
            headers.append(("Content-Type", "application/json"))
    elif body_type == "raw":
        kwargs["content"] = substitute(req.body, variables).encode("utf-8")
        if not _has_header(headers, "content-type"):
            headers.append(("Content-Type", "text/plain; charset=utf-8"))
    elif body_type == "urlencoded":
        kwargs["content"] = urlencode(_enabled(req.body_fields(), variables)).encode()
        if not _has_header(headers, "content-type"):
            headers.append(("Content-Type", "application/x-www-form-urlencoded"))
    elif body_type == "form-data":
        data: dict[str, list[str]] = {}
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        for field_ in req.body_fields():
            if not field_.enabled or not field_.key:
                continue
            key = substitute(field_.key, variables)
            if field_.type == "file":
                path = field_.value
                if not path or not os.path.isfile(path):
                    raise RequestBuildError(f"Form-data file not found for “{key}”: {path or '(none)'}")
                with open(path, "rb") as fh:
                    content = fh.read()
                mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
                files.append((key, (os.path.basename(path), content, mime)))
            else:
                data.setdefault(key, []).append(substitute(field_.value, variables))
        if files:
            kwargs["files"] = files
            kwargs["data"] = data
        else:
            # httpx only emits multipart when files exist; build it ourselves.
            boundary = os.urandom(12).hex()
            parts = []
            for key, values in data.items():
                for value in values:
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
                                 f"{value}\r\n")
            kwargs["content"] = ("".join(parts) + f"--{boundary}--\r\n").encode()
            headers = [(k, v) for k, v in headers if k.lower() != "content-type"]
            headers.append(("Content-Type", f"multipart/form-data; boundary={boundary}"))
        if files:
            headers = [(k, v) for k, v in headers if k.lower() != "content-type"]
    elif body_type == "binary":
        path = req.body
        if not path or not os.path.isfile(path):
            raise RequestBuildError(f"Binary body file not found: {path or '(no file selected)'}")
        with open(path, "rb") as fh:
            kwargs["content"] = fh.read()
        if not _has_header(headers, "content-type"):
            headers.append(("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream"))

    if not _has_header(headers, "user-agent"):
        headers.append(("User-Agent", USER_AGENT))
    if not _has_header(headers, "accept"):
        headers.append(("Accept", "*/*"))
    kwargs["headers"] = headers
    return kwargs


# ==================================================================== execute
def execute(req: ApiRequest, options: HttpOptions | None = None, variables: Mapping[str, str] | None = None,
            cancel: threading.Event | None = None) -> HttpResponse:
    """Send ``req`` and return the response. Never raises for network errors."""
    options = options or HttpOptions()
    cancel = cancel or threading.Event()
    result = HttpResponse(method=req.method.upper())
    try:
        kwargs = build_request(req, variables)
    except RequestBuildError as exc:
        result.error = str(exc)
        return result

    result.url = kwargs["url"]
    timeout = httpx.Timeout(options.timeout if options.timeout and options.timeout > 0 else None)
    start = time.perf_counter()
    try:
        with httpx.Client(verify=options.verify_ssl, follow_redirects=options.follow_redirects,
                          timeout=timeout, proxy=options.proxy) as client:
            request = client.build_request(**kwargs)
            response = client.send(request, stream=True)
            try:
                chunks, total = [], 0
                for chunk in response.iter_bytes():  # transparently gunzips/inflates
                    if cancel.is_set():
                        raise RequestCancelled()
                    chunks.append(chunk)
                    total += len(chunk)
                    if total > MAX_BODY_BYTES:
                        result.truncated = True
                        break
                raw = b"".join(chunks)
            finally:
                response.close()
            result.body = raw
            result.elapsed_ms = (time.perf_counter() - start) * 1000
            result.ok = True
            result.status_code = response.status_code
            result.reason = response.reason_phrase
            result.http_version = response.http_version
            result.url = str(response.url)
            result.headers = [(k, v) for k, v in response.headers.multi_items()]
            result.cookies = _cookies(response)
    except RequestCancelled:
        result.cancelled = True
        result.error = "Request cancelled"
    except Exception as exc:  # noqa: BLE001 - every failure becomes a readable message
        result.elapsed_ms = (time.perf_counter() - start) * 1000
        result.error, result.error_detail = describe_error(exc, result.url, options)
    if cancel.is_set() and not result.cancelled:
        result.cancelled, result.ok, result.error = True, False, "Request cancelled"
    return result


def _cookies(response: httpx.Response) -> list[dict[str, Any]]:
    out = []
    for cookie in response.cookies.jar:
        out.append({
            "name": cookie.name, "value": cookie.value or "", "domain": cookie.domain, "path": cookie.path,
            "expires": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(cookie.expires)) if cookie.expires else "Session",
            "http_only": cookie.has_nonstandard_attr("HttpOnly") or cookie.has_nonstandard_attr("httponly"),
            "secure": bool(cookie.secure),
        })
    return out


def describe_error(exc: Exception, url: str, options: HttpOptions) -> tuple[str, str]:
    detail = f"{type(exc).__name__}: {exc}"
    text = str(exc)
    if isinstance(exc, httpx.ConnectTimeout):
        return f"Connection timed out after {options.timeout:g}s", detail
    if isinstance(exc, (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):
        return f"The server did not respond within {options.timeout:g}s", detail
    if isinstance(exc, httpx.ProxyError):
        return "Could not connect through the proxy", detail
    if isinstance(exc, httpx.ConnectError):
        cause = exc.__cause__ or exc.__context__
        if isinstance(cause, ssl.SSLError) or "SSL" in text or "CERTIFICATE" in text.upper():
            return ("SSL error: the server certificate could not be verified "
                    "(you can turn off SSL verification in Settings)", detail)
        if "nodename nor servname" in text or "Name or service not known" in text or "getaddrinfo" in text:
            return "Could not resolve host — check the URL", detail
        return "Could not connect to the server — is it running and reachable?", detail
    if isinstance(exc, httpx.TooManyRedirects):
        return "Too many redirects", detail
    if isinstance(exc, (httpx.InvalidURL, httpx.UnsupportedProtocol)):
        return f"Invalid URL: {url}", detail
    if isinstance(exc, httpx.RemoteProtocolError):
        return "The server closed the connection or sent an invalid response", detail
    if isinstance(exc, (httpx.HTTPError, OSError)):
        return f"Request failed: {text or type(exc).__name__}", detail
    return f"Unexpected error: {text or type(exc).__name__}", detail


def format_size(size: float) -> str:
    """``512 B``, ``2 KB``, ``5.23 KB``, ``1.5 MB``."""
    for unit in ("B", "KB", "MB"):
        if size < 1024 or unit == "MB":
            if unit == "B":
                return f"{size:.0f} B"
            return f"{size:.2f}".rstrip("0").rstrip(".") + f" {unit}"
        size /= 1024
    return f"{size} B"


def format_duration(ms: float) -> str:
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.2f} s"
