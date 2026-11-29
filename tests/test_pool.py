import asyncio
import time

import chess
import chess.engine
import pytest

from engine_server.pool import Disconnected, EngineUnavailable, StockfishPool, TooBusy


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


async def test_dead_engine_is_replaced(pool):
    pool.engines[0].transport.kill()
    await asyncio.sleep(0.1)
    with pytest.raises(EngineUnavailable):
        await pool.search(chess.Board(), 20, secs(0.1))
    again = await pool.search(chess.Board(), 20, secs(0.1))
    assert again.best_move is not None
    assert pool.alive() == 1


async def test_hung_engine_times_out_and_is_replaced(pool):
    import os
    import signal

    os.kill(pool.engines[0].transport.get_pid(), signal.SIGSTOP)
    start = time.monotonic()
    with pytest.raises(EngineUnavailable):
        await pool.search(chess.Board(), 20, secs(0.2))
    assert time.monotonic() - start < 4
    assert (await pool.search(chess.Board(), 20, secs(0.1))).best_move is not None


async def test_background_leaves_a_slot_for_the_user(pool):
    stop = asyncio.Event()

    async def stopped():
        return stop.is_set()

    held = [asyncio.create_task(pool.search(chess.Board(), 20, secs(5), device="a", background=True,
                                            disconnected=stopped)) for _ in range(2)]
    await asyncio.sleep(0.05)
    with pytest.raises(TooBusy):
        await pool.search(chess.Board(), 20, secs(0.1), device="a", background=True)
    user = asyncio.create_task(pool.search(chess.Board(), 20, secs(0.1), device="a"))
    await asyncio.sleep(0.6)
    assert not user.done() or user.exception() is None
    stop.set()
    await asyncio.gather(*held, return_exceptions=True)
    assert (await user).best_move is not None
