"""HTTP API: /engine/search, /engine/review, /engine/maia3, /engine/health."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .limits import to_limit
from .pool import StockfishPool, parse_board, parse_moves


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

    @app.get("/engine/health")
    async def health():
        return {"ok": True, "stockfish": pool.version, "maia3": getattr(maia, "name", None)}

    @app.post("/engine/search")
    async def search(req: SearchRequest):
        try:
            board = parse_board(req.fen)
            moves = parse_moves(board, req.searchMoves)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        result = await pool.search(board, req.skill, to_limit(req.depth, req.movetimeMs, req.nodes), moves)
        return result.json()

    return app
