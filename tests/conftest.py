import subprocess
import sys
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from engine_server.app import create_app
from engine_server.pool import StockfishPool


@pytest.fixture
async def client():
    app = create_app(pool=StockfishPool(workers=2))
    async with LifespanManager(app) as manager:
        async with AsyncClient(transport=ASGITransport(app=manager.app), base_url="http://test") as c:
            yield c


@pytest.fixture(scope="session")
def model_path() -> Path:
    """The pinned Maia-3 model, downloaded once (SHA-256 checked) into ~/.cache/move-engine."""
    script = Path(__file__).parent.parent / "scripts/fetch_model.py"
    out = subprocess.run([sys.executable, "-I", str(script)], check=True, capture_output=True, text=True)
    return Path(out.stdout.strip())
