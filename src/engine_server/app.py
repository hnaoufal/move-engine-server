"""HTTP API: /engine/search, /engine/review, /engine/maia3, /engine/health."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .limits import MAX_REVIEW_MS, to_limit
from .maia3 import Maia3, NoLegalMoves
from .pool import Disconnected, EngineUnavailable, StockfishPool, TooBusy, parse_board, parse_moves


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


MAX_REVIEW_FENS = 300


class Maia3Request(BaseModel):
    fen: str
    selfRating: int
    opponentRating: int | None = None
    searchMoves: list[str] | None = None


class ReviewRequest(BaseModel):
    fens: list[str]
    movetimeMs: int = Field(300, ge=1)


def create_app(pool: StockfishPool | None = None, maia: Maia3 | None = None) -> FastAPI:
    pool = pool or StockfishPool()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await pool.start()
        try:
            yield
        finally:
            await pool.close()

    app = FastAPI(title="move-engine-server", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.maia = maia

    @app.exception_handler(TooBusy)
    async def busy(_: Request, __: TooBusy):
        return JSONResponse({"error": "busy"}, status_code=429)

    @app.exception_handler(EngineUnavailable)
    async def unavailable(_: Request, __: EngineUnavailable):
        return JSONResponse({"error": "engine restarted, try again"}, status_code=503)

    @app.exception_handler(Disconnected)
    async def gone(_: Request, __: Disconnected):
        return JSONResponse({"error": "client went away"}, status_code=499)

    @app.get("/engine/health")
    async def health():
        alive = pool.alive()
        body = {"ok": alive > 0, "workers": alive, "stockfish": pool.version, "maia3": getattr(maia, "name", None)}
        return JSONResponse(body, status_code=200 if alive else 503)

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

    @app.post("/engine/maia3")
    async def maia3(req: Maia3Request):
        if maia is None:
            raise HTTPException(503, "Maia-3 is not loaded")
        try:
            board = parse_board(req.fen)
            moves = parse_moves(board, req.searchMoves)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        try:
            policy, wdl = await asyncio.to_thread(
                maia.run, board, req.selfRating, req.opponentRating or req.selfRating, moves)
        except NoLegalMoves:
            raise HTTPException(422, "no legal moves") from None
        return {"policy": policy, "wdl": wdl}

    @app.post("/engine/review")
    async def review(req: ReviewRequest, request: Request):
        if not 1 <= len(req.fens) <= MAX_REVIEW_FENS:
            raise HTTPException(400, f"send 1 to {MAX_REVIEW_FENS} positions")
        boards = []
        for i, fen in enumerate(req.fens):
            try:
                boards.append(parse_board(fen))
            except ValueError as e:
                raise HTTPException(400, f"position {i}: {e}") from None
        limit = to_limit(None, min(req.movetimeMs, MAX_REVIEW_MS), None)
        background = is_background(request)
        async with pool.slot(device_of(request), background):
            results = await pool.evaluate_all(boards, limit, background, request.is_disconnected)
        return {"evaluations": [r.json() for r in results]}

    return app
