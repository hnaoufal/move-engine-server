"""HTTP API: /engine/search, /engine/review, /engine/maia3, /engine/health."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .limits import to_limit
from .pool import Disconnected, StockfishPool, TooBusy, parse_board, parse_moves


def device_of(request: Request) -> str:
    """The app's random install id, else the client address (all friends share one token)."""
    device = request.headers.get("x-device", "").strip()[:64]
    return device or (request.client.host if request.client else "")


def is_background(request: Request) -> bool:
    return request.headers.get("x-priority", "").strip().lower() == "background"


class SearchRequest(BaseModel):
    fen: str
    skill: int = Field(20, ge=0, le=20)
    depth: int | None = Field(None, ge=1, le=99)
    movetimeMs: int | None = Field(None, ge=1)
    nodes: int | None = Field(None, ge=1)
    searchMoves: list[str] | None = None


def create_app(pool: StockfishPool | None = None, maia=None) -> FastAPI:
    pool = pool or StockfishPool()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await pool.start()
        try:
            yield
        finally:
            await pool.close()

    app = FastAPI(title="move-engine-server", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.exception_handler(TooBusy)
    async def busy(_: Request, __: TooBusy):
        return JSONResponse({"error": "busy"}, status_code=429)

    @app.exception_handler(Disconnected)
    async def gone(_: Request, __: Disconnected):
        return JSONResponse({"error": "client went away"}, status_code=499)

    @app.get("/engine/health")
    async def health():
        return {"ok": True, "stockfish": pool.version, "maia3": getattr(maia, "name", None)}

    @app.post("/engine/search")
    async def search(req: SearchRequest, request: Request):
        try:
            board = parse_board(req.fen)
            moves = parse_moves(board, req.searchMoves)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        result = await pool.search(board, req.skill, to_limit(req.depth, req.movetimeMs, req.nodes), moves,
                                   device=device_of(request), background=is_background(request),
                                   disconnected=request.is_disconnected)
        return result.json()

    return app
