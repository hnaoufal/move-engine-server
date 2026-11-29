# Move Engine Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A small public HTTP service that runs Stockfish and Maia-3 for the Move Companion app, so the app itself ships no GPL/AGPL code.

**Architecture:** FastAPI app served by uvicorn. A pool of Stockfish UCI processes driven by `python-chess` (async), a two-level priority queue in front of it, per-device in-flight limits, and one onnxruntime session for Maia-3. Caddy on nc3 does TLS and the bearer-token check; this service listens only behind it. Runs rootless in Podman (Quadlet) on nc3.

**Tech Stack:** Python 3.13, FastAPI, uvicorn, python-chess, onnxruntime, numpy, pytest + httpx (async), uv; Stockfish 19 (official x86-64 release in the image; Homebrew/apt `stockfish` for tests).

**Spec:** `hnaoufal/move-companion` → `docs/superpowers/specs/2026-11-29-testflight-for-friends-design.md`, section "1. Engine server".

## Global Constraints

- Licence: AGPLv3 (`LICENSE`), repo public at `hnaoufal/move-engine-server`.
- Endpoints under `/engine/`: `POST /engine/search`, `POST /engine/review`, `POST /engine/maia3`, `GET /engine/health`.
- Scores are always **white's view**; mate in **moves** (not plies), negative when black mates.
- `movetimeMs` capped at 5000; a request without depth, movetime and nodes searches 1000 ms; depth/nodes searches are also stopped at 5000 ms; `nodes` capped at 5,000,000.
- Review: at most 300 FENs; per-position `movetimeMs` default 300, capped at 1000.
- At most 4 Stockfish workers (`ENGINE_WORKERS`, default 4), `Threads=1`, `Hash=32` each.
- Per device (`X-Device` header, else client IP): at most 3 requests in flight; a request waiting > 10 s for a slot gets `429`.
- `X-Priority: background` requests run only when no user request is waiting.
- Client disconnect stops the running search and frees the worker.
- No request bodies or FENs in logs; no game data stored.
- Maia-3 model: `https://huggingface.co/bqrio/maia3-onnx/resolve/923df9a2e9396b54a09b168bb858ebbd5e5b76bc/maia3-5m.fp32.onnx`, 20,968,519 bytes, SHA-256 `02944645ab2454f628aa814887e5d4bdcd1b4f58b1aed6cfdbd1bbfbc55b7e4a`.
- Container: `--cpus=4 --memory=2g`, published on `127.0.0.1:8091` only.
- Every PR body contains `Leitstand-Item: lt-4yi8hb`.

## Review Focus

- Illegal or malformed FEN (`"hello"`, a position with no kings) → `400` with a message, never a 500 or a hung worker. Test in Task 2.
- Game-over positions (checkmate, stalemate) for `search` → `200` with `bestMove: null` and the score (mate 0 → `mate: 0`); for `maia3` → `422` "no legal moves". Tests in Tasks 2 and 5.
- Client gives up mid-search (app's `stop()`): the worker must be free for the next request right away. Test in Task 3.
- `searchMoves` containing an illegal move → `400`; an empty list means "all moves". Test in Task 2.
- Black to move with a promotion in Maia-3 (mirrored vocabulary) → policy keys are real-board UCI (`a2a1q`). Test in Task 5 (reference fixture contains such positions; add one if not).

---

## File structure

```
pyproject.toml            deps, pytest config
src/engine_server/
  app.py                  FastAPI app, routes, request/response models
  pool.py                 StockfishPool: workers, priority queue, device limits, search/stop
  limits.py               clamp/convert request limits to chess.engine.Limit
  maia3.py                encoding + ONNX session + policy/wdl
tests/
  conftest.py             app fixture with a 2-worker pool on local `stockfish`
  test_health.py test_search.py test_limits.py test_pool.py test_review.py test_maia3.py
  fixtures/maia3-reference.json   (copied from move-companion)
deploy/
  Containerfile  move-engine.container  README.md
.github/workflows/ci.yml  ubuntu-latest: apt stockfish, uv sync, pytest
LICENSE README.md
```

### Task 1: Scaffold, health endpoint, CI

**Files:** Create `pyproject.toml`, `src/engine_server/__init__.py`, `src/engine_server/app.py`, `tests/conftest.py`, `tests/test_health.py`, `.github/workflows/ci.yml`, `LICENSE` (AGPLv3 text), `README.md`, `.gitignore`.

**Interfaces:**
- Produces: `create_app(pool: StockfishPool | None = None, maia: Maia3 | None = None) -> FastAPI` in `app.py`; env `STOCKFISH_PATH` (default `stockfish`), `ENGINE_WORKERS`, `MAIA3_MODEL` (path).
- Produces (tests): fixture `client` → `httpx.AsyncClient` on the app with a started 2-worker pool.

- [x] **Step 1: Write failing test** `test_health_reports_ok_and_versions`: `GET /engine/health` → 200, `json["ok"] is True`, `json["stockfish"]` starts with `"Stockfish"`.
- [x] **Step 2: Run** `uv run pytest tests/test_health.py -v` → FAIL (no app).
- [x] **Step 3: Implement** `create_app` with lifespan that starts/stops the pool (Task 2 fills the pool; here a minimal pool that opens one engine and reads `engine.id["name"]`) and the health route. `maia3` field: model file name or `null` when not loaded.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: CI** `ci.yml`: on push/PR, `ubuntu-latest`, `sudo apt-get install -y stockfish`, `astral-sh/setup-uv`, `uv sync`, `uv run pytest` (with `STOCKFISH_PATH=/usr/games/stockfish`). Model-dependent tests download the model into `~/.cache/move-engine` (cached with `actions/cache`).
- [x] **Step 6: Commit** "Scaffold: health endpoint, CI, AGPL licence".

### Task 2: Stockfish search

**Files:** Create `src/engine_server/pool.py`, `src/engine_server/limits.py`, `tests/test_search.py`, `tests/test_limits.py`; modify `app.py`.

**Interfaces:**
- Produces: `class StockfishPool` with `async start()`, `async close()`, `async search(fen: str, skill: int, limit: chess.engine.Limit, search_moves: list[chess.Move] | None, device: str, background: bool, disconnected: Callable[[], Awaitable[bool]]) -> SearchResult`; `SearchResult(best_move: str | None, cp: int | None, mate: int | None, pv: list[str])`.
- Produces: `to_limit(depth: int | None, movetime_ms: int | None, nodes: int | None) -> chess.engine.Limit` in `limits.py` (caps from Global Constraints).
- Request JSON `search`: `{"fen", "skill"?: 0…20 = 20, "depth"?, "movetimeMs"?, "nodes"?, "searchMoves"?: [uci]}`. Response: `{"bestMove": uci|null, "cp": int|null, "mate": int|null, "pv": [uci]}`.

- [x] **Step 1: Failing tests** in `test_limits.py`: `to_limit(None, None, None) == Limit(time=1.0)`; `to_limit(None, 9000, None).time == 5.0`; `to_limit(20, None, None)` → `depth=20, time=5.0`; `to_limit(None, None, 10**8).nodes == 5_000_000`.
- [x] **Step 2: Failing tests** in `test_search.py`:
  - `test_mate_in_one_white`: FEN `6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1`, movetime 300 → `bestMove == "a1a8"`, `mate == 1`.
  - `test_score_is_white_view_when_black_to_move`: FEN `r5k1/8/8/8/8/8/5PPP/6K1 b - - 0 1` → `bestMove == "a8a1"`, `mate == -1`.
  - `test_search_moves_restricts`: start position, `searchMoves: ["a2a3"]` → `bestMove == "a2a3"`.
  - `test_illegal_search_move_is_400`: `searchMoves: ["e2e5"]` → 400.
  - `test_bad_fen_is_400`: `fen: "hello"` → 400; `fen: "8/8/8/8/8/8/8/8 w - - 0 1"` → 400.
  - `test_checkmated_position`: FEN `7k/6Q1/6K1/8/8/8/8/8 b - - 0 1` → 200, `bestMove is None`, `mate == 0`.
  - `test_chess960_castling`: a Shredder-FEN 960 start (`bqnb1rkr/pp3ppp/3ppn2/2p5/5P2/P2P4/NPP1P1PP/BQ1BNRKR w HFhf - 2 9`) → 200 and `bestMove` is legal in `chess.Board(fen, chess960=True)`.
  - `test_low_skill_still_legal`: start position, `skill: 0` → legal move.
- [x] **Step 3: Run** `uv run pytest tests/test_limits.py tests/test_search.py -v` → FAIL.
- [x] **Step 4: Implement** `to_limit`; `StockfishPool` with N workers from `chess.engine.popen_uci(STOCKFISH_PATH)`, each configured `Threads=1, Hash=32`; per search set `Skill Level` (skip when unchanged); board from FEN with `chess960` = castling rights not standard (`chess.Board(fen, chess960=True)` then `board.chess960 = not board.has_chess960_castling_rights() or ...` — use: parse with `chess960=True`, set `chess960 = board.has_chess960_castling_rights()`); validate with `board.is_valid()`; use `engine.analysis(board, limit, root_moves=...)`, take last info with `score`, `result.wait()` for bestmove; score via `info["score"].white()`; mate 0 when `board.is_checkmate()`. Routes validate and map `ValueError` → 400.
- [x] **Step 5: Run** → PASS.
- [x] **Step 6: Commit** "Search endpoint on a Stockfish pool".

### Task 3: Stop on disconnect, device limits, priorities

**Files:** Modify `pool.py`, `app.py`; create `tests/test_pool.py`.

**Interfaces:** `search(..., disconnected=...)` polls `disconnected()` every 100 ms and calls `analysis.stop()`; route passes `request.is_disconnected`. Headers `X-Device`, `X-Priority`.

- [x] **Step 1: Failing tests** (pool-level, 1 worker, no HTTP):
  - `test_disconnect_frees_worker`: start a `movetime 5000` search whose `disconnected` returns True after 200 ms; a second search (movetime 100) on the same 1-worker pool completes within 1.5 s of the first starting.
  - `test_device_limit_429`: pool with 1 worker and `slot_wait=0.5`; 3 long searches for device "a" in flight, a 4th for "a" raises `TooBusy` after ~0.5 s, while one for device "b" queues normally.
  - `test_user_before_background`: 1 worker busy; queue a background then a user search; the user search starts first (record start order).
- [x] **Step 2: Run** → FAIL.
- [x] **Step 3: Implement:** a worker queue that hands a free worker to the oldest waiting **user** request, else the oldest background one; per-device `asyncio.Semaphore(3)`-like counter with `slot_wait` (default 10 s) → `TooBusy` → route returns 429 `{"error":"busy"}`. Device key: `X-Device` header (max 64 chars) else `request.client.host`.
- [x] **Step 4: Run** `uv run pytest -v` → all PASS.
- [x] **Step 5: Commit** "Pool: stop on disconnect, per-device limit, user before background".

### Task 4: Whole-game review

**Files:** Modify `app.py`, `pool.py`; create `tests/test_review.py`.

**Interfaces:** Request `{"fens": [str] (1…300), "movetimeMs"?: int = 300 (cap 1000)}`; response `{"evaluations": [{"bestMove","cp","mate","pv"}]}` in input order. Runs positions on up to all free workers (each position its own pool job, same device/priority, so the device limit counts the review as **one** request: acquire the device slot once, then submit jobs bypassing the per-device counter).

- [x] **Step 1: Failing tests:** `test_review_returns_one_per_fen_in_order` (the two mate-in-one FENs from Task 2 → `[mate 1, mate -1]`); `test_review_limits` (301 FENs → 400; one bad FEN among good ones → 400 naming its index).
- [x] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [x] **Step 5: Commit** "Review endpoint for whole games". Open PR 1 (Tasks 1–4) against `main`; body with `Leitstand-Item: lt-4yi8hb`; merge when CI is green.

### Task 5: Maia-3

**Files:** Create `src/engine_server/maia3.py`, `tests/test_maia3.py`, `tests/fixtures/maia3-reference.json` (copy of move-companion `Packages/ChessnutKit/Tests/Maia3KitTests/Fixtures/maia3-reference.json`), `scripts/fetch_model.py`; modify `app.py`.

**Interfaces:**
- Produces: `tokens(board: chess.Board) -> np.ndarray` (shape `(1, 64, 12)`, float32), `move_index(move: chess.Move, black_to_move: bool) -> int | None`, `class Maia3(model_path)` with `run(board, self_rating, opponent_rating, search_moves) -> (list[tuple[str, float]], dict)`.
- Encoding (port of the app's `Maia3Encoding.swift`): square index `a1=0…h8=63`, flipped with `^ 56` when black moves; plane = pawn 0, knight 1, bishop 2, rook 3, queen 4, king 5, +6 for the opponent's pieces; move index `from*64+to`, promotions (7th→8th rank in mover's view only) `4096 + (fromFile*8 + toFile)*4 + {q:0, r:1, b:2, n:3}`; castling = king two-square move (python-chess standard UCI).
- ONNX inputs `tokens [1,64,12]`, `elo_self [1]`, `elo_oppo [1]`; outputs `logits_move [1,4352]`, `logits_value [1,3]` (loss, draw, win for side to move).
- Request `{"fen", "selfRating": 600…2600, "opponentRating"?: = selfRating, "searchMoves"?}`; response `{"policy": [[uci, p], …] sorted desc, summing to 1 over legal (∩ searchMoves) moves, "wdl": {"win","draw","loss"}}` (side to move). Ratings clamped to 600…2600. 422 when no legal move; 503 when the model is not loaded.

- [x] **Step 1: Failing tests:** for every reference position: `tokens` non-zero cells == `active`; `move_index` == every `legal` index; for each rating in `ratings`: top-5 moves equal the reference order and probabilities within `1e-3`, `wdl` within `1e-3`. Plus `test_no_legal_moves_422` (checkmated FEN from Task 2) and `test_promotion_black_to_move` (FEN `8/8/8/8/8/8/p7/7K b - - 0 1` → policy contains `a2a1q`). Model-dependent tests use a session fixture that runs `scripts/fetch_model.py` (download + SHA-256 check into `~/.cache/move-engine/`).
- [x] **Step 2: Run** → FAIL. **Step 3: Implement** (softmax over legal moves only; WDL softmax mapping exactly as the app's `Maia3Engine.winDrawLoss`: `value[2]` win, `value[1]` draw, `value[0]` loss). ONNX session: `intra_op_num_threads=2`; inference in a thread (`asyncio.to_thread`) behind a lock.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** "Maia-3 endpoint (policy over legal moves + WDL)".

### Task 6: Container, Quadlet, docs

**Files:** Create `deploy/Containerfile`, `deploy/move-engine.container`, `deploy/README.md`; update `README.md`.

- [x] **Step 1: Containerfile:** `python:3.13-slim`; download the Stockfish 19 Linux x86-64-avx2 release archive from `github.com/official-stockfish/Stockfish/releases`, verify its SHA-256 (pinned in the file), install to `/usr/local/bin/stockfish`; download the Maia-3 model via `scripts/fetch_model.py` to `/models/`; `uv sync --frozen --no-dev`; non-root user; `CMD uvicorn engine_server.app:app --host 0.0.0.0 --port 8080 --no-access-log`; `HEALTHCHECK` on `/engine/health`.
- [x] **Step 2: Verify locally:** `podman build --platform linux/amd64 -t move-engine -f deploy/Containerfile .` succeeds; `podman run --rm -p 127.0.0.1:8091:8080 move-engine` then `curl -s localhost:8091/engine/health` → `"ok":true` and a Maia-3 search answers (emulated amd64 is slow; a correct answer is enough).
- [x] **Step 3: Quadlet** `move-engine.container`: `Image=localhost/move-engine:latest`, `PublishPort=127.0.0.1:8091:8080`, `PodmanArgs=--cpus=4 --memory=2g`, `Environment=ENGINE_WORKERS=4`, `HealthCmd`, `[Service] Restart=always`, `[Install] WantedBy=default.target`. `deploy/README.md`: build on nc3 as user `move-engine` (rootless, lingering), install unit to `~/.config/containers/systemd/`, the Caddy route (`handle /engine/*` → `reverse_proxy 127.0.0.1:8091` inside the existing token-checked site block; adapt if Caddy runs in a container), update and rollback commands. No secrets in the repo.
- [x] **Step 4: README:** what it is, endpoints with request/response examples, licences (Stockfish GPLv3, Maia-3 AGPLv3 with links), how to run tests.
- [x] **Step 5: Commit** "Container, Quadlet unit and deploy notes". Open PR 2 (Tasks 5–6); merge when CI is green.
