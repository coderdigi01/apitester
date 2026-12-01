"""HTTP client for the API Tester sync server (Qt-free, blocking)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app import config

DEFAULT_SERVER_URL = "http://127.0.0.1:8787"


class CloudError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class CloudOffline(CloudError):
    """The server could not be reached."""


class CloudAuthError(CloudError):
    """The session is missing or expired."""


class CloudNotFound(CloudError):
    """The collection does not exist or access was removed."""


@dataclass
class CloudConflict(Exception):
    version: int
    document: dict[str, Any]


class CloudClient:
    def __init__(self, base_url: str, token: str | None = None, http: httpx.Client | None = None,
                 timeout: float = 15.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._http = http or httpx.Client(base_url=self.base_url, timeout=timeout,
                                          headers={"User-Agent": f"{config.APP_ID}/{config.APP_VERSION}"})

    # ------------------------------------------------------------ transport
    def _request(self, method: str, path: str, **kwargs) -> Any:
        headers = kwargs.pop("headers", {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = self._http.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise CloudOffline(f"Cannot reach the sync server at {self.base_url}") from exc
        if response.status_code == 204:
            return None
        try:
            data = response.json()
        except ValueError:
            data = {"detail": response.text[:300]}
        if response.status_code < 400:
            return data
        detail = data.get("detail") if isinstance(data, dict) else None
        if isinstance(detail, list):  # FastAPI validation errors
            detail = "; ".join(str(d.get("msg", d)) for d in detail)
        message = str(detail or f"Server error {response.status_code}")
        if response.status_code == 401:
            raise CloudAuthError(message, 401)
        if response.status_code == 404:
            raise CloudNotFound(message, 404)
        if response.status_code == 409 and isinstance(data, dict) and "document" in data:
            raise CloudConflict(int(data["version"]), data["document"])
        raise CloudError(message, response.status_code)

    def close(self) -> None:
        self._http.close()

    # ----------------------------------------------------------------- auth
    def health(self) -> dict:
        return self._request("GET", "/health")

    def register(self, email: str, password: str, name: str = "") -> dict:
        data = self._request("POST", "/auth/register", json={"email": email, "password": password, "name": name})
        self.token = data["token"]
        return data

    def login(self, email: str, password: str) -> dict:
        data = self._request("POST", "/auth/login", json={"email": email, "password": password})
        self.token = data["token"]
        return data

    def logout(self) -> None:
        try:
            self._request("POST", "/auth/logout")
        finally:
            self.token = None

    def me(self) -> dict:
        return self._request("GET", "/auth/me")

    # ---------------------------------------------------------- collections
    def list_collections(self) -> list[dict]:
        return self._request("GET", "/collections")

    def get_collection(self, remote_id: str) -> dict:
        return self._request("GET", f"/collections/{remote_id}")

    def create_collection(self, document: dict) -> dict:
        return self._request("POST", "/collections", json={"document": document})

    def update_collection(self, remote_id: str, document: dict, base_version: int) -> dict:
        return self._request("PUT", f"/collections/{remote_id}",
                             json={"document": document, "base_version": base_version})

    def delete_collection(self, remote_id: str) -> None:
        self._request("DELETE", f"/collections/{remote_id}")

    # -------------------------------------------------------------- members
    def members(self, remote_id: str) -> list[dict]:
        return self._request("GET", f"/collections/{remote_id}/members")

    def add_member(self, remote_id: str, email: str, role: str) -> dict:
        return self._request("POST", f"/collections/{remote_id}/members", json={"email": email, "role": role})

    def remove_member(self, remote_id: str, user_id: int) -> None:
        self._request("DELETE", f"/collections/{remote_id}/members/{user_id}")

    def leave(self, remote_id: str, my_user_id: int) -> None:
        self.remove_member(remote_id, my_user_id)
