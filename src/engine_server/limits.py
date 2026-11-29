"""Request limits → python-chess limits, with the server's caps."""

import chess.engine

MAX_SECONDS = 5.0
DEFAULT_SECONDS = 1.0
MAX_NODES = 5_000_000
MAX_REVIEW_MS = 1000


def to_limit(depth: int | None, movetime_ms: int | None, nodes: int | None) -> chess.engine.Limit:
    """Every search ends within MAX_SECONDS; one without any limit searches DEFAULT_SECONDS."""
    if depth is None and movetime_ms is None and nodes is None:
        return chess.engine.Limit(time=DEFAULT_SECONDS)
    seconds = MAX_SECONDS if movetime_ms is None else min(max(movetime_ms, 1) / 1000, MAX_SECONDS)
    return chess.engine.Limit(
        time=seconds,
        depth=None if depth is None else max(1, depth),
        nodes=None if nodes is None else min(max(1, nodes), MAX_NODES),
    )
