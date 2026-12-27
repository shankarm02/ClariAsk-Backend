# ClariAsk backend

FastAPI, SQLAlchemy, Alembic and PostgreSQL. GET /api/v1/me returns the authenticated identity. The [frontend](https://github.com/shankarm02/ClariAsk-Frontend) runs separately.
FastAPI, SQLAlchemy, Alembic and PostgreSQL. GET /api/v1/me returns the authenticated identity. The [frontend](https://github.com/shankarm02/ClariAsk-Frontend) runs separately.

Run `docker compose up --build` to start the API and PostgreSQL. Open [FastAPI docs](http://localhost:8000/docs). The database credentials in compose.yaml are for local development only.

For local development with Python 3.14, run

```sh
docker compose up -d db
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

To use an existing database, skip the Docker step and export DATABASE_URL with a postgresql+psycopg URL. Use `docker-compose` if you have standalone Compose.

## Authentication

Set AUTH_ORIGIN to the trusted Better Auth service (default http://localhost:3000 for native development). Use HTTPS across networks. The local Compose file assumes Docker Desktop with the frontend port published on the host. Run the frontend authentication migrations before login. FastAPI verifies each session via Better Auth. This endpoint establishes identity only. Future workspace operations must also check membership.

Run the integration test against a disposable local account with both services running. Set TEST_EMAIL and TEST_PASSWORD in the shell and run python -m unittest test_login. BETTER_AUTH_URL selects the web origin.

Merge feature branches into development for testing, then promote to production. Use separate DATABASE_URL and AUTH_ORIGIN values per environment. Keep local Compose credentials out of deployments.

## Platform bootstrap

Use the same development database in backend/.env and frontend/.env.local. From the backend, run `alembic upgrade head` in the virtual environment. Next run `npm run auth -- migrate` in the frontend and provision a Better Auth identity using the frontend README. Verify that this identity belongs to the intended administrator. Finally run `python -m app.bootstrap <email>` from the backend. This command refuses a second admin once bootstrapped.

Run the opt-in lifecycle test with `DISPOSABLE_ADMIN_TEST=1`, `BETTER_AUTH_URL`, `TEST_EMAIL` and `TEST_PASSWORD` set against a disposable stack with its own admin. Run `python -m unittest -v test_admin`. The test creates permanent test fixtures. Separate rapid authentication tests to respect Better Auth sign-in limits.
