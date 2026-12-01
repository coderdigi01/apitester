# API Tester sync server

Accounts and shared collections for the API Tester desktop app.
FastAPI + SQLite, no other services needed.

## Run it

From the project root, using the app's virtual environment:

```bash
.venv/bin/python run_server.py                    # http://127.0.0.1:8787 (this computer only)
.venv/bin/python run_server.py --host 0.0.0.0     # reachable from other machines on your network
```

Or standalone, from inside this folder:

```bash
cd server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m apitester_server                       # http://127.0.0.1:8787 (this computer only)
.venv/bin/python -m apitester_server --host 0.0.0.0        # reachable from other machines on your network
```

Options: `--port 8787`, `--db ./data/server.db`. Check it with `curl http://<host>:8787/health`.

In the desktop app, click **Sign In** (top-right). Enter the server address, e.g. `http://192.168.1.20:8787`,
then create an account.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `APITESTER_DB` | `./data/server.db` | SQLite database file — back this file up |
| `APITESTER_TOKEN_DAYS` | `30` | How long a sign-in stays valid |
| `APITESTER_ALLOW_SIGNUP` | `true` | Set `false` once your team has registered to block new accounts |

## Putting it on a server

Run it behind HTTPS whenever it is reachable beyond `localhost`: passwords and tokens are sent with every request.
For example, with [Caddy](https://caddyserver.com) on a VPS, `Caddyfile`:

```
sync.example.com {
    reverse_proxy 127.0.0.1:8787
}
```

and keep the app bound to `127.0.0.1`. Users then sign in with `https://sync.example.com`.

## How sharing works

* Users sign up with email + password (min. 8 characters; scrypt-hashed). Sessions are random tokens stored hashed.
  Failed logins are rate-limited per email (10 per 15 minutes).
* **Share…** on a collection uploads it; the uploader is the **Owner**. The owner invites existing accounts by email
  as **Editor** (can change it) or **Viewer** (read-only, can still send its requests), changes roles, removes people,
  or deletes the collection for everyone. Members can leave.
* Each collection is stored as one JSON document with a version number. Clients merge their changes item by item
  (requests, folders, name), so two people editing different requests never overwrite each other; if both edit
  the same request, the later save wins. A push based on an outdated version is rejected (HTTP 409) and the client
  merges and retries.

## API

`POST /auth/register` · `POST /auth/login` · `POST /auth/logout` · `GET /auth/me` ·
`GET|POST /collections` · `GET|PUT|DELETE /collections/{id}` ·
`GET|POST /collections/{id}/members` · `DELETE /collections/{id}/members/{user_id}` · `GET /health`.
Interactive docs at `/docs` while the server runs.

## Tests

```bash
../.venv/bin/python -m pytest -q tests     # from the server/ folder, using the app's dev venv
```
