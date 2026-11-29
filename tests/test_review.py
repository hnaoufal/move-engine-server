WHITE_MATES = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
BLACK_MATES = "r5k1/8/8/8/8/8/5PPP/6K1 b - - 0 1"
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


async def test_review_returns_one_per_fen_in_order(client):
    r = await client.post("/engine/review", json={"fens": [WHITE_MATES, BLACK_MATES, START], "movetimeMs": 200})
    assert r.status_code == 200
    evals = r.json()["evaluations"]
    assert [e["mate"] for e in evals[:2]] == [1, -1]
    assert evals[2]["cp"] is not None


async def test_review_rejects_more_than_300(client):
    r = await client.post("/engine/review", json={"fens": [START] * 301})
    assert r.status_code == 400


async def test_review_names_the_bad_fen(client):
    r = await client.post("/engine/review", json={"fens": [START, "hello"]})
    assert r.status_code == 400
    assert "1" in r.json()["detail"]
