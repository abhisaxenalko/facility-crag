from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from facility_api.config import Settings
from facility_api.main import create_app

CONTOSO = {"Authorization": "Bearer mock-token"}


@pytest.fixture
def settings() -> Settings:
    return Settings(app_mode="local", _env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        yield c
