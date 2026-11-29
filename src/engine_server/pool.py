"""A pool of Stockfish processes (UCI over python-chess)."""

import os

import chess.engine


class StockfishPool:
    def __init__(self, workers: int | None = None, path: str | None = None):
        self.size = workers or int(os.environ.get("ENGINE_WORKERS", "4"))
        self.path = path or os.environ.get("STOCKFISH_PATH", "stockfish")
        self.engines: list[chess.engine.UciProtocol] = []
        self.version = ""

    async def start(self) -> None:
        for _ in range(self.size):
            _, engine = await chess.engine.popen_uci(self.path)
            await engine.configure({"Threads": 1, "Hash": 32})
            self.engines.append(engine)
        self.version = self.engines[0].id.get("name", "")

    async def close(self) -> None:
        for engine in self.engines:
            await engine.quit()
        self.engines.clear()
