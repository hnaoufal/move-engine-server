async def test_health_reports_ok_and_versions(client):
    r = await client.get("/engine/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["workers"] == 2
    assert body["stockfish"].startswith("Stockfish")
