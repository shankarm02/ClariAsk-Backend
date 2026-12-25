import os

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

app = FastAPI(title="ClariAsk")


class Identity(BaseModel):
    id: str
    email: str
    name: str


async def current_user(request: Request) -> Identity:
    origin = os.getenv("AUTH_ORIGIN", "http://localhost:3000").rstrip("/")
    cookie = request.headers.get("cookie")
    if not cookie:
        raise HTTPException(401, "Sign in required")
    try:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            result = await client.get(
                f"{origin}/api/auth/get-session",
                headers={"cookie": cookie},
                params={"disableRefresh": "true"},
            )
        if result.status_code in (401, 403):
            raise HTTPException(401, "Sign in required")
        result.raise_for_status()
        data = result.json()
        if not data or not data.get("session"):
            raise HTTPException(401, "Sign in required")
        user = Identity.model_validate(data["user"])
        if data["session"]["userId"] != user.id:
            raise HTTPException(401, "Invalid session")
        return user
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(503, "Authentication unavailable") from exc


@app.get("/api/v1/me")
async def me(response: Response, user: Identity = Depends(current_user)) -> Identity:
    response.headers["Cache-Control"] = "private, no-store"
    return user
