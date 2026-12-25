# ClariAsk backend

FastAPI, SQLAlchemy, Alembic and PostgreSQL. No business endpoints or tables yet. The [frontend](https://github.com/shankarm02/ClariAsk-Frontend) runs separately.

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
