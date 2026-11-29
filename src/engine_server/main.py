"""Entry point for uvicorn: `uvicorn --factory engine_server.main:build_app`.

Environment: STOCKFISH_PATH, ENGINE_WORKERS, MAIA3_MODEL (path to maia3-5m.fp32.onnx; Maia-3 is off
without it).
"""

import os

from fastapi import FastAPI

from .app import create_app
from .maia3 import Maia3


def build_app() -> FastAPI:
    model = os.environ.get("MAIA3_MODEL")
    return create_app(maia=Maia3(model) if model else None)
