"""A pool of Stockfish processes (UCI over python-chess)."""

import asyncio
import os
from dataclasses import dataclass, field

import chess
import chess.engine


@dataclass
class SearchResult:
    best_move: str | None
    cp: int | None
    mate: int | None
    pv: list[str] = field(default_factory=list)

    def json(self) -> dict:
        return {"bestMove": self.best_move, "cp": self.cp, "mate": self.mate, "pv": self.pv}


def parse_board(fen: str) -> chess.Board:
    """The position, as Chess960 when its castling rights need it. ValueError when invalid."""
    board = chess.Board(fen, chess960=True)
    board.chess960 = board.has_chess960_castling_rights()
    if not board.is_valid():
        raise ValueError(f"invalid position: {board.status()!r}")
    return board


def parse_moves(board: chess.Board, ucis: list[str] | None) -> list[chess.Move] | None:
    """Legal moves from UCI strings; None for none/empty. ValueError on an illegal move."""
    if not ucis:
        return None
    return [board.parse_uci(u) for u in ucis]


class StockfishPool:
    def __init__(self, workers: int | None = None, path: str | None = None):
        self.size = workers or int(os.environ.get("ENGINE_WORKERS", "4"))
        self.path = path or os.environ.get("STOCKFISH_PATH", "stockfish")
        self.engines: list[chess.engine.UciProtocol] = []
        self.free: asyncio.Queue[chess.engine.UciProtocol] = asyncio.Queue()
        self.version = ""

    async def start(self) -> None:
        for _ in range(self.size):
            _, engine = await chess.engine.popen_uci(self.path)
            await engine.configure({"Threads": 1, "Hash": 32})
            self.engines.append(engine)
            self.free.put_nowait(engine)
        self.version = self.engines[0].id.get("name", "")

    async def close(self) -> None:
        for engine in self.engines:
            await engine.quit()
        self.engines.clear()

    async def search(self, board: chess.Board, skill: int, limit: chess.engine.Limit,
                     search_moves: list[chess.Move] | None = None) -> SearchResult:
        if board.is_game_over(claim_draw=False) and not any(board.legal_moves):
            return SearchResult(None, None if board.is_checkmate() else 0, 0 if board.is_checkmate() else None)
        engine = await self.free.get()
        try:
            return await self._run(engine, board, skill, limit, search_moves)
        finally:
            self.free.put_nowait(engine)

    @staticmethod
    async def _run(engine, board, skill, limit, search_moves) -> SearchResult:
        options = {"Skill Level": min(max(skill, 0), 20)}
        with await engine.analysis(board, limit, root_moves=search_moves, options=options) as analysis:
            scored = {}
            async for info in analysis:
                if "score" in info and "pv" in info:
                    scored = info
            best = await analysis.wait()
        move = best.move.uci() if best.move else None
        pv = [m.uci() for m in scored.get("pv", [])]
        if move and (not pv or pv[0] != move):
            pv = [move]
        score = scored.get("score")
        if score is None:
            return SearchResult(move, None, None, pv)
        white = score.white()
        return SearchResult(move, white.score(), white.mate(), pv)
