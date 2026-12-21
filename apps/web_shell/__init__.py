"""R42-F38 Standalone Web Application shell package."""

from __future__ import annotations

from apps.web_shell.standalone_web_application_adapter import (
    StandaloneWebAppService,
    get_f38_service,
    reset_f38_service,
)

__all__ = [
    "StandaloneWebAppService",
    "get_f38_service",
    "reset_f38_service",
]
