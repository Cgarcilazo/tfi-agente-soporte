"""Backend factory driven by the BACKEND setting."""
from __future__ import annotations

from soporte_agent.backends.base import SupportBackend
from soporte_agent.config import Settings


def build_backend(settings: Settings) -> SupportBackend:
    if settings.backend == "mock":
        from soporte_agent.backends.mock import MockBackend

        return MockBackend(settings.mock_data_path)
    if settings.backend == "mcp":
        from soporte_agent.backends.mcp_backend import McpBackend

        return McpBackend(settings.mcp_url)
    from soporte_agent.backends.sysbrazo import SysbrazoBackend

    return SysbrazoBackend(
        base_url=settings.sysbrazo_base_url,
        bot_user=settings.sysbrazo_bot_user,
        bot_password=settings.sysbrazo_bot_password.get_secret_value() if settings.sysbrazo_bot_password else None,
        portal_token=settings.sysbrazo_portal_token.get_secret_value() if settings.sysbrazo_portal_token else None,
        allow_writes=settings.sysbrazo_allow_writes,
        onu_status_path=settings.sysbrazo_onu_status_path,
        timeout_seconds=settings.sysbrazo_timeout_seconds,
    )


__all__ = ["SupportBackend", "build_backend"]
