from __future__ import annotations

import pytest

from soporte_agent.backends.mock import MockBackend
from soporte_agent.config import Settings
from soporte_agent.service import SupportAgentService


@pytest.fixture
def settings(tmp_path) -> Settings:
    # _env_file=None: tests never read the developer's .env (no API keys, no real backend).
    return Settings(_env_file=None, planner="scripted", backend="mock", data_dir=tmp_path / "runtime")


@pytest.fixture
def backend(settings) -> MockBackend:
    return MockBackend(settings.mock_data_path)


@pytest.fixture
def service(settings, backend) -> SupportAgentService:
    return SupportAgentService(settings, backend=backend)
