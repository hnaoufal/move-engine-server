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
