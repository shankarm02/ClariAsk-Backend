import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)

AUTH_ORIGIN = os.getenv("AUTH_ORIGIN", "http://localhost:3000").rstrip("/")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://clariask:localdev@localhost:5432/clariask",
)
