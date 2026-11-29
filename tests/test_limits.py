import chess.engine

from engine_server.limits import to_limit


def test_unbounded_searches_one_second():
    assert to_limit(None, None, None) == chess.engine.Limit(time=1.0)


def test_movetime_is_capped_at_five_seconds():
    assert to_limit(None, 9000, None).time == 5.0


def test_depth_search_is_also_time_capped():
    limit = to_limit(20, None, None)
    assert limit.depth == 20
    assert limit.time == 5.0


def test_nodes_are_capped():
    assert to_limit(None, None, 10**8).nodes == 5_000_000
