"""Maia-3 (CSSLab, University of Toronto; AGPLv3) on onnxruntime.

Input/output contract of the published ONNX export (same as the Move Companion app used on the
phone): the board as the side to move sees it (flipped top to bottom and colours swapped when
Black moves), 12 one-hot planes per square (mover's P N B R Q K, then the opponent's); moves are
`from*64 + to` plus 256 promotions (7th → 8th rank) `4096 + (fromFile*8 + toFile)*4 + {q,r,b,n}`.
"""

import threading
from pathlib import Path

import chess
import numpy as np
import onnxruntime as ort

PLANES = 12
MOVES = 64 * 64 + 8 * 8 * 4
RATINGS = (600, 2600)
PROMOTIONS = [chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT]


def tokens(board: chess.Board) -> np.ndarray:
    """Shape (1, 64, 12), float32."""
    out = np.zeros((1, 64, PLANES), dtype=np.float32)
    black = board.turn == chess.BLACK
    for square, piece in board.piece_map().items():
        index = square ^ 56 if black else square
        plane = piece.piece_type - 1 + (0 if piece.color == board.turn else 6)
        out[0, index, plane] = 1
    return out


def move_index(move: chess.Move, black_to_move: bool) -> int | None:
    """The vocabulary index, or None for a move the vocabulary lacks."""
    a = move.from_square ^ 56 if black_to_move else move.from_square
    b = move.to_square ^ 56 if black_to_move else move.to_square
    if move.promotion is None:
        return a * 64 + b
    if a // 8 != 6 or b // 8 != 7 or move.promotion not in PROMOTIONS:
        return None
    return 4096 + ((a % 8) * 8 + b % 8) * 4 + PROMOTIONS.index(move.promotion)


class NoLegalMoves(Exception):
    pass


class Maia3:
    def __init__(self, model_path: str | Path):
        self.name = Path(model_path).name
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
        self.lock = threading.Lock()

    def run(self, board: chess.Board, self_rating: int, opponent_rating: int,
            search_moves: list[chess.Move] | None) -> tuple[list[tuple[str, float]], dict]:
        """Legal moves (∩ search_moves) likeliest first with probabilities summing to 1, and the
        side to move's win/draw/loss."""
        moves = list(board.legal_moves)
        if search_moves:
            allowed = set(search_moves)
            moves = [m for m in moves if m in allowed]
        black = board.turn == chess.BLACK
        scored = [(m, i) for m in moves if (i := move_index(m, black)) is not None]
        if not scored:
            raise NoLegalMoves
        clamp = lambda r: np.array([min(max(r, RATINGS[0]), RATINGS[1])], dtype=np.float32)  # noqa: E731
        with self.lock:
            logits, value = self.session.run(["logits_move", "logits_value"], {
                "tokens": tokens(board), "elo_self": clamp(self_rating), "elo_oppo": clamp(opponent_rating)})
        picked = logits[0][[i for _, i in scored]].astype(np.float64)
        weights = np.exp(picked - picked.max())
        probabilities = weights / weights.sum()
        policy = sorted(((m.uci(), float(p)) for (m, _), p in zip(scored, probabilities)), key=lambda x: -x[1])
        v = np.exp(value[0].astype(np.float64) - value[0].max())
        v /= v.sum()
        return policy, {"win": float(v[2]), "draw": float(v[1]), "loss": float(v[0])}
