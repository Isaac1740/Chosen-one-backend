# TheChosenOne backend

FastAPI, SQLAlchemy, Alembic and PostgreSQL. The web app is in `chosen-one-frontend`.

## Requirements

- Python 3.13 (see `.python-version`)
- PostgreSQL (developed against a local server)

## Local setup

### 1. Create the databases

```
createdb -U postgres thechosenone_db     # the application
createdb -U postgres chosen_one_test     # pytest only; its contents are destroyed by every run
```

On Windows these tools may not be on `PATH`; they are in
`C:\Program Files\PostgreSQL\<version>\bin`. `psql` works too: `CREATE DATABASE thechosenone_db;`. The database user must be able to create and
drop the `public` schema of the test database.

### 2. Install

```
python -m venv .venv
.venv\Scripts\activate            # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

If your global pip configuration points at a private index (for example AWS CodeArtifact) whose
credentials have expired, install from PyPI for this project:

```
pip install --index-url https://pypi.org/simple -r requirements.txt -r requirements-dev.txt
```

### 3. Configure

```
copy .env.example .env            # macOS/Linux: cp .env.example .env
```

Required keys: `DB_PASSWORD` and `JWT_SECRET_KEY` (at least 32 characters; generate one with
`python -c "import secrets; print(secrets.token_urlsafe(48))"`). Set `DB_HOST`, `DB_PORT`,
`DB_NAME` and `DB_USER` if they differ from the defaults. Every other key may stay blank, which
means "use the default". `.env` is git-ignored; never commit it.

### 4. Build the schema, create the first admin, run

```
alembic upgrade head
python -m app.cli create-first-admin --name "Your Name" --email you@example.com
uvicorn app.main:app --reload
```

The password is prompted for without echo (5 to 128 characters). The API is at
`http://localhost:8000`, with `/docs` outside production and `/health` for a liveness and database
check. Then start the frontend (see its README).

Use `localhost`, not `127.0.0.1`, for both apps. Safari does not accept `Secure` cookies over plain
HTTP: for local development in Safari only, set `COOKIE_SECURE=false`.

## Commands for the owner

```
python -m app.cli create-first-admin [--name N] [--email E]   # refuses if any admin exists
python -m app.cli create-admin       [--name N] [--email E]
python -m app.cli set-admin-active --email E --active true|false
```

Name and email may also come from `ADMIN_NAME` and `ADMIN_EMAIL`. The password comes from
`ADMIN_PASSWORD` or the hidden prompt, never from a flag; remove `ADMIN_PASSWORD` from `.env`
after seeding. Exit codes: `0` done, `1` refused, `2` invalid input.

## Tests

```
pytest
```

Needs the PostgreSQL test database (`chosen_one_test`). Its schema is dropped and rebuilt from the
migrations on each run, so the name must end in `_test`. To use another one, set `TEST_DB_NAME` in
the shell (it is not read from `.env`). `tests/README.md` maps each acceptance criterion to its
test.

## Known limitation: do not use `alembic downgrade base`

The first two migrations are never edited once applied, and the downgrade of that baseline is
broken: it leaves the `user_role` type behind, so the next `upgrade` fails. To start again, drop
and recreate the database, then run `alembic upgrade head`. Downgrading to later revisions works.

## Logging policy (SEC-074, SEC-075)

Never logged: passwords and password hashes, access, refresh and invitation tokens, cookie values,
`Authorization` headers, request bodies, chat text.

- The application logs only unexpected errors, a failed chat save and a failed health check.
- SQLAlchemy runs with `hide_parameters=True`, so logged database errors carry no bound values.
  PostgreSQL's own error detail can still name a conflicting value (such as an email).
- Run uvicorn at the default `info` level. `debug` and `trace` log request headers, cookies
  included.
- Clients get the error envelope `{code, message, details}`; an unexpected error is a generic
  `500` with no stack trace, SQL or path.

---

# Owner runbook

## Environment variables

| Variable | Default | Controls |
|---|---|---|
| `ENVIRONMENT` | `development` | `production` turns off `/docs`, `/redoc`, `/openapi.json` and insists on secure cookies |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` | `localhost`, `5432`, `thechosenone_db`, `postgres` | Database connection |
| `DB_PASSWORD` | required | Database password |
| `JWT_SECRET_KEY` | required | Signs access and refresh tokens; 32+ characters |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token lifetime |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | How long a sign-in lasts without use |
| `INVITATION_EXPIRE_HOURS` | `72` | Invitation link lifetime |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000` | Exact frontend origins, comma separated; also the CSRF and WebSocket origin check |
| `COOKIE_SECURE` | `true` | Send cookies over HTTPS only; must be `true` in production |
| `COOKIE_SAMESITE` | `lax` | `lax` works with the frontend's proxy or one shared site; `none` needs `COOKIE_SECURE=true` |
| `PROXY_SHARED_SECRET` | none | Shared with the frontend's proxy so the login rate limit sees real visitor addresses |
| `BUSINESS_TIMEZONE` | `Asia/Kolkata` | What "today" means. The frontend formats in the same zone |
| `FRONTEND_BASE_URL` | `http://localhost:3000` | Base of invitation links |
| `ADMIN_NAME`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` | none | Inputs for the commands above |

Settings are read at start-up: restart after changing one. A missing or invalid value stops the
app with a message naming the key.

## Admins

- First admin: `python -m app.cli create-first-admin`.
- More admins: `python -m app.cli create-admin`. The app itself can only invite employees.
- Deactivate an admin: `python -m app.cli set-admin-active --email E --active false`. It ends their
  sessions at once, **except a chat tab already open**: that socket cannot send, but keeps receiving
  messages until its access token expires (up to 15 minutes). Restart the server to cut it off
  immediately. (Deactivating an employee in the app closes their sockets at once.)

## Rotating secrets

- `DB_PASSWORD`: run `ALTER ROLE <DB_USER> WITH PASSWORD '...'` in PostgreSQL (or `\password` in
  `psql`, which keeps it out of history), update `.env`, restart.
- `JWT_SECRET_KEY`: replace it and restart. Everyone has to sign in again; pending invitation links
  keep working.

## Production

### Frontend and API on different sites (Vercel and Render)

The frontend proxies `/api/v1/*` to this API, so the browser sees the auth cookies as belonging to
the frontend. (Safari, including every iPhone browser, drops cookies from another site.) Only the
chat socket connects here directly, and it authenticates with a ticket, not a cookie.

```
ENVIRONMENT=production
CORS_ALLOWED_ORIGINS=https://chosen-one-frontend.vercel.app
FRONTEND_BASE_URL=https://chosen-one-frontend.vercel.app
COOKIE_SECURE=true
COOKIE_SAMESITE=lax
PROXY_SHARED_SECRET=<32+ random characters, the same as on Vercel>
```

- The same origin list guards CORS, the CSRF check and the chat WebSocket. Left unset it is
  `http://localhost:3000`, and every write and the chat are refused.
- Chat ticket: `POST /api/v1/chat/ws-ticket` (signed in, CSRF header) returns a single-use ticket
  valid for 30 seconds. The socket sends `{"type": "auth", "ticket": ...}` as its first frame and
  waits for `{"type": "ready"}`. Tickets are held in memory.
- The login rate limit counts failures per email and visitor address. The address comes from the
  proxy and is believed only with `PROXY_SHARED_SECRET`; without it, all visitors share the proxy's
  addresses, so one person can lock out another's email. Generate the secret with
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- Do not start uvicorn with `--forwarded-allow-ips='*'`: anyone calling the API directly could then
  fake their address with `X-Forwarded-For`.

- Start with the WebSocket frame cap, without `--reload`:
  `uvicorn app.main:app --host 127.0.0.1 --port 8000 --ws-max-size 32768`
  (on Render: `--host 0.0.0.0 --port $PORT`).
  Without the flag uvicorn buffers frames of up to 16 MiB before the app can refuse them.
- **One process only.** Chat delivery and the login rate limiter are in memory: several workers or
  servers would split the chat room (CHAT-006).
- HTTPS is required (SEC-076) and is part of your deployment, as is running behind a reverse proxy.
  If browsers reach the API through your own reverse proxy instead of the frontend's, make sure it
  passes `X-Forwarded-For` and that uvicorn trusts only it (`--forwarded-allow-ips`), or all users
  share one address for the login rate limit.
- **Keep invitation tokens out of access logs** (SEC-033). The link is
  `<FRONTEND_BASE_URL>/accept-invitation/<token>`, so whatever serves the frontend (Next.js host,
  reverse proxy, CDN, analytics) sees the token in the URL. Redact that path before it is written.
  nginx, for example:

  ```
  map $request_uri $logged_uri {
      ~^/accept-invitation/  /accept-invitation/[redacted];
      default                $request_uri;
  }
  log_format redacted '$remote_addr [$time_local] "$request_method $logged_uri" $status';
  access_log /var/log/nginx/access.log redacted;
  ```

  Check that the referrer field is not logged either, or is redacted the same way.
- **Backups are your responsibility**: schedule `pg_dump` of the database and test a restore.
