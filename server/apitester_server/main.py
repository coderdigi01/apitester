"""FastAPI application.

Run:  python -m apitester_server --host 0.0.0.0 --port 8787
  or: uvicorn apitester_server.main:create_app --factory --host 0.0.0.0 --port 8787

Environment:
  APITESTER_DB             SQLite file (default ./data/server.db)
  APITESTER_TOKEN_DAYS     session lifetime in days (default 30)
  APITESTER_ALLOW_SIGNUP   "false" to disable self-registration (default true)
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import __version__
from .db import Store, default_db_path, utcnow
from .security import LoginThrottle, hash_password, new_token, token_hash, verify_password

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
Role = Literal["owner", "editor", "viewer"]


# ---------------------------------------------------------------- schemas
class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(default="", max_length=100)


class LoginIn(BaseModel):
    email: str
    password: str


class DocumentIn(BaseModel):
    document: dict[str, Any]


class UpdateIn(BaseModel):
    document: dict[str, Any]
    base_version: int


class MemberIn(BaseModel):
    email: str
    role: Literal["editor", "viewer"] = "editor"


def create_app(db_path: str | None = None) -> FastAPI:
    store = Store(db_path or default_db_path())
    throttle = LoginThrottle()
    token_days = int(os.environ.get("APITESTER_TOKEN_DAYS", "30"))
    allow_signup = os.environ.get("APITESTER_ALLOW_SIGNUP", "true").lower() not in ("0", "false", "no")
    app = FastAPI(title="API Tester Sync Server", version=__version__)
    app.state.store = store

    # ------------------------------------------------------------ helpers
    def user_out(row) -> dict:
        return {"id": row["id"], "email": row["email"], "name": row["name"]}

    def issue_token(user_id: int) -> str:
        token = new_token()
        now = datetime.now(timezone.utc)
        store.run("INSERT INTO sessions(token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                  (token_hash(token), user_id, utcnow(),
                   (now + timedelta(days=token_days)).strftime("%Y-%m-%dT%H:%M:%SZ")))
        return token

    def current_user(authorization: str = Header(default="")):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
        row = store.one(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?", (token_hash(token), utcnow()))
        if row is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired — please sign in again")
        return row

    def membership(collection_id: str, user_id: int) -> str:
        row = store.one("SELECT role FROM members WHERE collection_id = ? AND user_id = ?",
                        (collection_id, user_id))
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found or access was removed")
        return row["role"]

    def validate_document(doc: dict) -> str:
        if not isinstance(doc.get("name"), str) or not isinstance(doc.get("folders", {}), dict) \
                or not isinstance(doc.get("requests", {}), dict):
            raise HTTPException(422, "Malformed collection document")
        encoded = json.dumps(doc)
        if len(encoded) > MAX_DOCUMENT_BYTES:
            raise HTTPException(413, "Collection is larger than 10 MB")
        return encoded

    def summary(row, role: str) -> dict:
        owner = store.one("SELECT u.email, u.name FROM members m JOIN users u ON u.id = m.user_id "
                          "WHERE m.collection_id = ? AND m.role = 'owner'", (row["id"],))
        editor = store.one("SELECT name, email FROM users WHERE id = ?", (row["updated_by"],)) \
            if row["updated_by"] else None
        return {
            "id": row["id"], "name": row["name"], "version": row["version"], "role": role,
            "owner": {"email": owner["email"], "name": owner["name"]} if owner else None,
            "updated_at": row["updated_at"],
            "updated_by": (editor["name"] or editor["email"]) if editor else None,
        }

    # ----------------------------------------------------------- endpoints
    @app.get("/health")
    def health():
        return {"status": "ok", "version": __version__, "signup": allow_signup}

    @app.post("/auth/register", status_code=201)
    def register(body: RegisterIn):
        if not allow_signup:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-up is disabled on this server")
        email = body.email.strip().lower()
        if not EMAIL_RE.match(email):
            raise HTTPException(422, "Enter a valid email address")
        if store.one("SELECT 1 FROM users WHERE email = ?", (email,)):
            raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
        user_id = store.run("INSERT INTO users(email, name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                            (email, body.name.strip(), hash_password(body.password), utcnow()))
        user = store.one("SELECT * FROM users WHERE id = ?", (user_id,))
        return {"token": issue_token(user_id), "user": user_out(user)}

    @app.post("/auth/login")
    def login(body: LoginIn):
        email = body.email.strip().lower()
        if throttle.blocked(email):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts — try again later")
        user = store.one("SELECT * FROM users WHERE email = ?", (email,))
        if user is None or not verify_password(body.password, user["password_hash"]):
            throttle.fail(email)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
        throttle.reset(email)
        return {"token": issue_token(user["id"]), "user": user_out(user)}

    @app.post("/auth/logout", status_code=204)
    def logout(authorization: str = Header(default="")):
        token = authorization.partition(" ")[2]
        if token:
            store.run("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))

    @app.get("/auth/me")
    def me(user=Depends(current_user)):
        return user_out(user)

    @app.get("/collections")
    def list_collections(user=Depends(current_user)):
        rows = store.all("SELECT c.*, m.role FROM collections c JOIN members m ON m.collection_id = c.id "
                         "WHERE m.user_id = ? ORDER BY c.name", (user["id"],))
        return [summary(r, r["role"]) for r in rows]

    @app.post("/collections", status_code=201)
    def create_collection(body: DocumentIn, user=Depends(current_user)):
        encoded = validate_document(body.document)
        collection_id = uuid.uuid4().hex
        now = utcnow()
        with store.transaction():
            store.run("INSERT INTO collections(id, name, document, version, created_by, updated_by, created_at, "
                      "updated_at) VALUES (?, ?, ?, 1, ?, ?, ?, ?)",
                      (collection_id, body.document["name"], encoded, user["id"], user["id"], now, now))
            store.run("INSERT INTO members(collection_id, user_id, role, added_at) VALUES (?, ?, 'owner', ?)",
                      (collection_id, user["id"], now))
        row = store.one("SELECT * FROM collections WHERE id = ?", (collection_id,))
        return summary(row, "owner")

    @app.get("/collections/{collection_id}")
    def get_collection(collection_id: str, user=Depends(current_user)):
        role = membership(collection_id, user["id"])
        row = store.one("SELECT * FROM collections WHERE id = ?", (collection_id,))
        return {**summary(row, role), "document": json.loads(row["document"])}

    @app.put("/collections/{collection_id}")
    def update_collection(collection_id: str, body: UpdateIn, user=Depends(current_user)):
        role = membership(collection_id, user["id"])
        if role == "viewer":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You have view-only access to this collection")
        encoded = validate_document(body.document)
        with store.transaction():
            row = store.one("SELECT * FROM collections WHERE id = ?", (collection_id,))
            if row["version"] != body.base_version:
                return JSONResponse(status_code=409, content={
                    "detail": "The collection was changed by someone else",
                    "version": row["version"], "document": json.loads(row["document"])})
            store.run("UPDATE collections SET name = ?, document = ?, version = version + 1, updated_by = ?, "
                      "updated_at = ? WHERE id = ?",
                      (body.document["name"], encoded, user["id"], utcnow(), collection_id))
        row = store.one("SELECT * FROM collections WHERE id = ?", (collection_id,))
        return summary(row, role)

    @app.delete("/collections/{collection_id}", status_code=204)
    def delete_collection(collection_id: str, user=Depends(current_user)):
        if membership(collection_id, user["id"]) != "owner":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can delete a shared collection")
        store.run("DELETE FROM collections WHERE id = ?", (collection_id,))

    @app.get("/collections/{collection_id}/members")
    def list_members(collection_id: str, user=Depends(current_user)):
        membership(collection_id, user["id"])
        rows = store.all("SELECT u.id, u.email, u.name, m.role FROM members m JOIN users u ON u.id = m.user_id "
                         "WHERE m.collection_id = ? ORDER BY m.role = 'owner' DESC, u.email", (collection_id,))
        return [{"user_id": r["id"], "email": r["email"], "name": r["name"], "role": r["role"]} for r in rows]

    @app.post("/collections/{collection_id}/members")
    def add_member(collection_id: str, body: MemberIn, user=Depends(current_user)):
        if membership(collection_id, user["id"]) != "owner":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can share this collection")
        email = body.email.strip().lower()
        invitee = store.one("SELECT * FROM users WHERE email = ?", (email,))
        if invitee is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND,
                                f"No account for {email}. Ask them to create an account on this server first.")
        if invitee["id"] == user["id"]:
            raise HTTPException(422, "You already own this collection")
        store.run("INSERT INTO members(collection_id, user_id, role, added_at) VALUES (?, ?, ?, ?) "
                  "ON CONFLICT(collection_id, user_id) DO UPDATE SET role = excluded.role",
                  (collection_id, invitee["id"], body.role, utcnow()))
        return {"user_id": invitee["id"], "email": invitee["email"], "name": invitee["name"], "role": body.role}

    @app.delete("/collections/{collection_id}/members/{user_id}", status_code=204)
    def remove_member(collection_id: str, user_id: int, user=Depends(current_user)):
        role = membership(collection_id, user["id"])
        if user_id != user["id"] and role != "owner":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can remove members")
        target = store.one("SELECT role FROM members WHERE collection_id = ? AND user_id = ?",
                           (collection_id, user_id))
        if target is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not a member")
        if target["role"] == "owner":
            raise HTTPException(422,
                                "The owner cannot leave; delete the collection instead")
        store.run("DELETE FROM members WHERE collection_id = ? AND user_id = ?", (collection_id, user_id))

    return app

