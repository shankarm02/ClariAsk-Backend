# ClariAsk development standards

## Git workflow

- Wait for Shankar’s explicit approval before making any further commits on `feat/initial-setup`.
- Fetch origin and start each new feature branch from the latest `origin/development`.
- Never commit or push directly to `development` or `production`.
- Open feature pull requests against `development` for testing. Promote reviewed changes from `development` to `production` through a separate pull request.

## Codex Cloud

Keep [ClariAsk-Frontend](https://github.com/shankarm02/ClariAsk-Frontend) and [ClariAsk-Backend](https://github.com/shankarm02/ClariAsk-Backend) as separate Git repositories. For work spanning both, verify access to both repositories and the intended branch in each before editing. Review and submit changes separately.

Cloud setup is pending verification. Cloud tasks cannot rely on uncommitted files, services running on the developer’s Mac, or its local virtual environment. Install dependencies from the checked-out branch. Use isolated test data and keep development and production credentials separate. Never commit secrets.

## Application boundaries

- Use Better Auth for identity and session management. FastAPI must verify the session and enforce organization membership and permissions for tenant-owned data.
- Use async Python for FastAPI routes, dependencies, services and worker I/O. Use SQLAlchemy AsyncSession with an async engine and psycopg 3. Keep blocking calls off the event loop.
- Use AG Grid React for tabular displays of database records. Fetch records through authorized API endpoints. Enforce tenant scope on the server even when the grid filters rows locally.

## Backend checks

Create a Python virtual environment and install `requirements.txt`. Check migrations with `alembic upgrade head --sql`. For login changes, run `python -m unittest -v test_login` against both running services with a disposable test account. Report skipped tests separately from passes.
