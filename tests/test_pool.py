import asyncio
import time

import chess
import chess.engine
import pytest

from engine_server.pool import Disconnected, StockfishPool, TooBusy


@pytest.fixture
async def pool():
    p = StockfishPool(workers=1, slot_wait=0.5)
    await p.start()
    yield p
    await p.close()


def secs(s):
    return chess.engine.Limit(time=s)


def after(seconds):
    start = time.monotonic()

    async def disconnected():
        return time.monotonic() - start > seconds

    return disconnected


async def test_disconnect_frees_worker(pool):
    start = time.monotonic()
    first = asyncio.create_task(pool.search(chess.Board(), 20, secs(5), disconnected=after(0.2)))
    await asyncio.sleep(0.05)
    second = await pool.search(chess.Board(), 20, secs(0.1))
    assert second.best_move is not None
    assert time.monotonic() - start < 1.5
    await first


async def test_device_limit_429(pool):
    stop = asyncio.Event()

    async def stopped():
        return stop.is_set()

    held = [asyncio.create_task(pool.search(chess.Board(), 20, secs(5), device="a", disconnected=stopped))
            for _ in range(3)]
    await asyncio.sleep(0.05)
    with pytest.raises(TooBusy):
        await pool.search(chess.Board(), 20, secs(0.1), device="a")
    other = asyncio.create_task(pool.search(chess.Board(), 20, secs(0.1), device="b"))
    await asyncio.sleep(0.7)
    assert not other.done()
    stop.set()
    # The running one returns its result so far; the two still waiting for the worker give up.
    results = await asyncio.gather(*held, return_exceptions=True)
    assert sum(isinstance(r, Disconnected) for r in results) == 2
    assert (await other).best_move is not None


async def test_user_before_background(pool):
    finished = []

    async def run(name, background):
        await pool.search(chess.Board(), 20, secs(0.1), background=background)
        finished.append(name)

    busy = asyncio.create_task(pool.search(chess.Board(), 20, secs(0.5)))
    await asyncio.sleep(0.05)
    bg = asyncio.create_task(run("background", True))
    await asyncio.sleep(0.05)
    user = asyncio.create_task(run("user", False))
    await asyncio.gather(busy, bg, user)
    assert finished == ["user", "background"]
