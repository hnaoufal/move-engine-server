"""HTTP API: /engine/search, /engine/review, /engine/maia3, /engine/health."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .pool import StockfishPool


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

    return app
