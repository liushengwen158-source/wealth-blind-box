import pytest
from fastapi.testclient import TestClient

from app.main import app, service


@pytest.fixture(scope="session")
def market():
    return service


@pytest.fixture()
def client():
    service.engine.reset()
    with TestClient(app) as test_client:
        yield test_client
    service.engine.reset()