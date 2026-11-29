# move-engine-server

Stockfish and Maia-3 behind a small HTTP API, for the Move Companion iPhone app. The app sends
positions and gets moves and evaluations back, so it ships no engine itself.

Licence: **GNU AGPL v3** (see `LICENSE`). If you run a modified version for others over a network,
offer them its source.

## API

All requests and responses are JSON. Scores are always from **white's** point of view; `mate` is in
moves (not plies) and negative when black mates.

| Endpoint | Body | Answer |
|---|---|---|
| `GET /engine/health` | – | `{"ok": true, "workers": 4, "stockfish": "Stockfish 19", "maia3": "maia3-5m.fp32.onnx"}` (503 when no worker is alive) |
| `POST /engine/search` | `{"fen", "skill"?: 0–20, "depth"?, "movetimeMs"?, "nodes"?, "searchMoves"?: [uci]}` | `{"bestMove", "cp", "mate", "pv": [uci]}` |
| `POST /engine/review` | `{"fens": [fen, …] (≤ 300), "movetimeMs"?: 300}` | `{"evaluations": [ {as search}, … ]}` |
| `POST /engine/maia3` | `{"fen", "selfRating", "opponentRating"?, "searchMoves"?}` | `{"policy": [[uci, p], …], "wdl": {"win", "draw", "loss"}}` |

```sh
curl -s -X POST localhost:8091/engine/search -H 'content-type: application/json' \
  -d '{"fen": "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "movetimeMs": 500}'
# {"bestMove":"a1a8","cp":null,"mate":1,"pv":["a1a8"]}
```

Limits: a search runs at most 5 s (1 s when no limit is given), a review position at most 1 s; a review uses at most all workers but one, so live searches never wait for a whole review. A device may hold 2 of its 3 slots with background requests.
Each device (`X-Device` header, else the client address) has at most 3 requests in flight; a
request that waits more than 10 s for a slot gets `429`. Requests with `X-Priority: background` run
only when no other request waits. When the client disconnects, its search stops. Positions are
never stored or logged.

Errors: `400` invalid position or move, `422` no legal move (Maia-3), `429` busy, `503` Maia-3 not
loaded.

## Engines and their licences

- [Stockfish](https://github.com/official-stockfish/Stockfish) 19, GPLv3 — the official
  x86-64 release binary, unmodified (`deploy/Containerfile`).
- [Maia-3](https://github.com/CSSLab/maia3) by CSSLab, University of Toronto, AGPLv3 — the ONNX
  export of the 5M checkpoint from [`bqrio/maia3-onnx`](https://huggingface.co/bqrio/maia3-onnx)
  at revision `923df9a2e9396b54a09b168bb858ebbd5e5b76bc`, SHA-256 checked
  (`scripts/fetch_model.py`). The board encoding in `src/engine_server/maia3.py` follows the
  model's published input format.

## Development

```sh
uv sync
uv run pytest          # needs `stockfish` on PATH (or STOCKFISH_PATH); downloads the Maia-3 model once
uv run uvicorn --factory engine_server.main:build_app --port 8091
```

Deployment: `deploy/README.md`.
