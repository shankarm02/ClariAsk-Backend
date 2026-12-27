from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.admin import router
from app.config import AUTH_ORIGIN
from app.workspace import router as workspace_router

app = FastAPI(title="ClariAsk")
app.include_router(router, prefix="/api/v1")
app.include_router(workspace_router, prefix="/api/v1")


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"} and (
        request.headers.get("origin") != AUTH_ORIGIN
        or request.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        return JSONResponse({"detail": "Invalid request origin or format"}, 403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Do not echo invitation tokens or personal data in validation errors.
    fields = ", ".join(str(e["loc"][-1]) for e in exc.errors())
    return JSONResponse({"detail": f"Please check {fields}."}, 422)
