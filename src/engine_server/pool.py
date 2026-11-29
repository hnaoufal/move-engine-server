"""A pool of Stockfish processes (UCI over python-chess)."""

import asyncio
import os
from collections import deque
from collections.abc import Awaitable, Callable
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


def game_over(board: chess.Board) -> SearchResult | None:
    """No legal move: mate 0 when checkmated, else a draw (cp 0)."""
    if any(board.legal_moves):
        return None
    mated = board.is_checkmate()
    return SearchResult(None, None if mated else 0, 0 if mated else None)


class TooBusy(Exception):
    """The device already has MAX_PER_DEVICE requests in flight (HTTP 429)."""


class Disconnected(Exception):
    """The client went away while its request waited for a worker."""


MAX_PER_DEVICE = 3
POLL_SECONDS = 0.1

Check = Callable[[], Awaitable[bool]]


async def _never() -> bool:
    return False


class StockfishPool:
    """Stockfish workers handed out user requests first, then background ones, each in arrival
    order. A device has at most MAX_PER_DEVICE requests admitted (running or waiting); a request
    that cannot be admitted within `slot_wait` seconds raises TooBusy."""

    def __init__(self, workers: int | None = None, path: str | None = None, slot_wait: float = 10.0):
        self.size = workers or int(os.environ.get("ENGINE_WORKERS", "4"))
        self.path = path or os.environ.get("STOCKFISH_PATH", "stockfish")
        self.slot_wait = slot_wait
        self.engines: list[chess.engine.UciProtocol] = []
        self.free: list[chess.engine.UciProtocol] = []
        self.waiting = {False: deque(), True: deque()}  # background? → futures
        self.in_flight: dict[str, int] = {}
        self.admitted = asyncio.Condition()
        self.version = ""

    async def start(self) -> None:
        for _ in range(self.size):
            _, engine = await chess.engine.popen_uci(self.path)
            await engine.configure({"Threads": 1, "Hash": 32})
            self.engines.append(engine)
            self.free.append(engine)
        self.version = self.engines[0].id.get("name", "")

    async def close(self) -> None:
        for engine in self.engines:
            await engine.quit()
        self.engines.clear()

    async def search(self, board: chess.Board, skill: int, limit: chess.engine.Limit,
                     search_moves: list[chess.Move] | None = None, *, device: str = "",
                     background: bool = False, disconnected: Check = _never) -> SearchResult:
        if (over := game_over(board)) is not None:
            return over
        async with self.slot(device):
            return await self.run(board, skill, limit, search_moves, background, disconnected)

    async def evaluate(self, board: chess.Board, limit: chess.engine.Limit, background: bool,
                       disconnected: Check = _never) -> SearchResult:
        """Full-strength evaluation without device admission (a review holds one slot)."""
        if (over := game_over(board)) is not None:
            return over
        return await self.run(board, 20, limit, None, background, disconnected)

    def slot(self, device: str) -> "_Slot":
        """Admission for one request of `device` (a review is one request with many runs)."""
        return _Slot(self, device)

    async def run(self, board, skill, limit, search_moves, background, disconnected) -> SearchResult:
        """One search on a worker, without device admission (the caller holds a slot)."""
        engine = await self._acquire(background, disconnected)
        try:
            return await self._run(engine, board, skill, limit, search_moves, disconnected)
        finally:
            self._release(engine)

    async def _acquire(self, background: bool, disconnected: Check) -> chess.engine.UciProtocol:
        if self.free and not self.waiting[False] and (background is False or not self.waiting[True]):
            return self.free.pop()
        future = asyncio.get_running_loop().create_future()
        self.waiting[background].append(future)
        try:
            while True:
                done, _ = await asyncio.wait({future}, timeout=POLL_SECONDS)
                if done:
                    return future.result()
                if await disconnected():
                    raise Disconnected
        except BaseException:
            if future.done() and not future.cancelled():
                self._release(future.result())
            else:
                future.cancel()
                self.waiting[background].remove(future)
            raise

    def _release(self, engine) -> None:
        for queue in (self.waiting[False], self.waiting[True]):
            while queue:
                future = queue.popleft()
                if not future.done():
                    future.set_result(engine)
                    return
        self.free.append(engine)

    @staticmethod
    async def _run(engine, board, skill, limit, search_moves, disconnected) -> SearchResult:
        options = {"Skill Level": min(max(skill, 0), 20)}
        with await engine.analysis(board, limit, root_moves=search_moves, options=options) as analysis:
            scored = {}

            async def watch():
                while not await disconnected():
                    await asyncio.sleep(POLL_SECONDS)
                analysis.stop()

            watcher = asyncio.create_task(watch())
            try:
                async for info in analysis:
                    if "score" in info and "pv" in info:
                        scored = info
                best = await analysis.wait()
            finally:
                watcher.cancel()
        move = best.move.uci() if best.move else None
        pv = [m.uci() for m in scored.get("pv", [])]
        if move and (not pv or pv[0] != move):
            pv = [move]
        score = scored.get("score")
        if score is None:
            return SearchResult(move, None, None, pv)
        white = score.white()
        return SearchResult(move, white.score(), white.mate(), pv)


class _Slot:
    def __init__(self, pool: StockfishPool, device: str):
        self.pool, self.device = pool, device

    async def __aenter__(self):
        pool = self.pool
        async with pool.admitted:
            try:
                await asyncio.wait_for(
                    pool.admitted.wait_for(lambda: pool.in_flight.get(self.device, 0) < MAX_PER_DEVICE),
                    pool.slot_wait)
            except TimeoutError:
                raise TooBusy from None
            pool.in_flight[self.device] = pool.in_flight.get(self.device, 0) + 1

    async def __aexit__(self, *_):
        pool = self.pool
        async with pool.admitted:
            left = pool.in_flight[self.device] - 1
            if left:
                pool.in_flight[self.device] = left
            else:
                del pool.in_flight[self.device]
            pool.admitted.notify_all()
