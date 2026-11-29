import chess

START = chess.STARTING_FEN


async def search(client, **body):
    return await client.post("/engine/search", json=body)


async def test_mate_in_one_white(client):
    r = await search(client, fen="6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", movetimeMs=300)
    assert r.status_code == 200
    assert r.json()["bestMove"] == "a1a8"
    assert r.json()["mate"] == 1


async def test_score_is_white_view_when_black_to_move(client):
    r = await search(client, fen="r5k1/8/8/8/8/8/5PPP/6K1 b - - 0 1", movetimeMs=300)
    assert r.json()["bestMove"] == "a8a1"
    assert r.json()["mate"] == -1


async def test_search_moves_restricts(client):
    r = await search(client, fen=START, movetimeMs=100, searchMoves=["a2a3"])
    assert r.json()["bestMove"] == "a2a3"


async def test_empty_search_moves_means_all(client):
    r = await search(client, fen=START, movetimeMs=100, searchMoves=[])
    assert r.status_code == 200
    assert chess.Move.from_uci(r.json()["bestMove"]) in chess.Board().legal_moves


async def test_illegal_search_move_is_400(client):
    r = await search(client, fen=START, searchMoves=["e2e5"])
    assert r.status_code == 400


async def test_bad_fen_is_400(client):
    assert (await search(client, fen="hello")).status_code == 400
    assert (await search(client, fen="8/8/8/8/8/8/8/8 w - - 0 1")).status_code == 400


async def test_checkmated_position(client):
    r = await search(client, fen="7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
    assert r.status_code == 200
    assert r.json()["bestMove"] is None
    assert r.json()["mate"] == 0


async def test_chess960_castling(client):
    fen = "bqnb1rkr/pp3ppp/3ppn2/2p5/5P2/P2P4/NPP1P1PP/BQ1BNRKR w HFhf - 2 9"
    r = await search(client, fen=fen, movetimeMs=200)
    assert r.status_code == 200
    board = chess.Board(fen, chess960=True)
    assert board.parse_uci(r.json()["bestMove"]) in board.legal_moves


async def test_low_skill_still_legal(client):
    r = await search(client, fen=START, skill=0, movetimeMs=100)
    assert chess.Move.from_uci(r.json()["bestMove"]) in chess.Board().legal_moves


async def test_score_and_pv_present(client):
    r = await search(client, fen=START, movetimeMs=200)
    body = r.json()
    assert body["cp"] is not None and body["mate"] is None
    assert body["pv"][0] == body["bestMove"]


async def test_busy_device_gets_429():
    import asyncio

    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport, AsyncClient

    from engine_server.app import create_app
    from engine_server.pool import StockfishPool

    app = create_app(pool=StockfishPool(workers=1, slot_wait=0.3))
    async with LifespanManager(app) as m, AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
        long = {"fen": START, "movetimeMs": 1500}
        held = [asyncio.create_task(c.post("/engine/search", json=long, headers={"X-Device": "a"}))
                for _ in range(3)]
        await asyncio.sleep(0.1)
        r = await c.post("/engine/search", json=long, headers={"X-Device": "a"})
        assert r.status_code == 429
        await asyncio.gather(*held)
