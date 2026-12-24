# TheChosenOne backend

Requires Python 3.13 (see `.python-version`).

## Configuration added in Phase 2
- `FRONTEND_BASE_URL` — base of invitation links (`<base>/accept-invitation/<token>`); default `http://localhost:3000`.
- `ADMIN_NAME`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` — optional inputs for the owner commands below. Remove `ADMIN_PASSWORD` from `.env` after seeding.

## Owner commands (run outside the web app)
```
python -m app.cli create-first-admin [--name N] [--email E]   # refuses if any admin exists
python -m app.cli create-admin       [--name N] [--email E]
python -m app.cli set-admin-active --email E --active true|false
```
The password comes from `ADMIN_PASSWORD` or a hidden prompt, never from a flag. Exit codes: 0 ok, 1 refused, 2 invalid input.

## Tests
`python -m pytest` (needs the `chosen_one_test` PostgreSQL database; the schema is rebuilt from migrations).
