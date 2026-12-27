# ClariAsk backend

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
