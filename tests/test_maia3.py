import json
import subprocess
import sys
from pathlib import Path

import chess
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from engine_server.app import create_app
from engine_server.maia3 import Maia3, move_index, tokens
from engine_server.pool import StockfishPool

ROOT = Path(__file__).parent.parent
REFERENCE = json.loads((ROOT / "tests/fixtures/maia3-reference.json").read_text())


@pytest.fixture(scope="session")
def model_path() -> Path:
    out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/fetch_model.py")],
                         check=True, capture_output=True, text=True)
    return Path(out.stdout.strip())


@pytest.fixture(scope="session")
def maia(model_path):
    return Maia3(model_path)


@pytest.fixture
async def client(maia):
    app = create_app(pool=StockfishPool(workers=1), maia=maia)
    async with LifespanManager(app) as m, AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
        yield c


@pytest.mark.parametrize("ref", REFERENCE, ids=lambda r: r["fen"])
def test_tokens_match_reference(ref):
    board = chess.Board(ref["fen"])
    active = {(int(sq), int(pl)) for sq, pl in zip(*tokens(board)[0].nonzero())}
    assert active == {tuple(a) for a in ref["active"]}


@pytest.mark.parametrize("ref", REFERENCE, ids=lambda r: r["fen"])
def test_move_index_matches_reference(ref):
    board = chess.Board(ref["fen"])
    for uci, index in ref["legal"]:
        assert move_index(chess.Move.from_uci(uci), board.turn == chess.BLACK) == index


@pytest.mark.parametrize("ref", REFERENCE, ids=lambda r: r["fen"])
def test_policy_and_wdl_match_reference(maia, ref):
    board = chess.Board(ref["fen"])
    for rating, expected in ref["ratings"].items():
        policy, wdl = maia.run(board, int(rating), int(rating), None)
        for (uci, p), (want_uci, want_p) in zip(policy, expected["top"]):
            assert uci == want_uci
            assert abs(p - want_p) < 1e-3
        assert abs(sum(p for _, p in policy) - 1) < 1e-6
        loss, draw, win = expected["wdl"]
        assert abs(wdl["loss"] - loss) < 1e-3 and abs(wdl["draw"] - draw) < 1e-3 and abs(wdl["win"] - win) < 1e-3


def test_promotion_black_to_move(maia):
    policy, _ = maia.run(chess.Board("8/8/8/8/8/8/p7/7K b - - 0 1"), 1500, 1500, None)
    assert "a2a1q" in dict(policy)


async def test_endpoint(client):
    r = await client.post("/engine/maia3", json={"fen": chess.STARTING_FEN, "selfRating": 1500,
                                                  "searchMoves": ["e2e4", "d2d4"]})
    assert r.status_code == 200
    assert [u for u, _ in r.json()["policy"]] == ["e2e4", "d2d4"]
    assert set(r.json()["wdl"]) == {"win", "draw", "loss"}


async def test_no_legal_moves_422(client):
    r = await client.post("/engine/maia3", json={"fen": "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", "selfRating": 1500})
    assert r.status_code == 422


async def test_ratings_are_clamped(client):
    r = await client.post("/engine/maia3", json={"fen": chess.STARTING_FEN, "selfRating": 100, "opponentRating": 9999})
    assert r.status_code == 200


async def test_without_model_503():
    app = create_app(pool=StockfishPool(workers=1))
    async with LifespanManager(app) as m, AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
        r = await c.post("/engine/maia3", json={"fen": chess.STARTING_FEN, "selfRating": 1500})
        assert r.status_code == 503
