"""R42-F39 Standalone Desktop Application package."""

from apps.desktop_sync.standalone_desktop_application_adapter import (
    StandaloneDesktopService,
    get_f39_service,
    reset_f39_service,
)

__all__ = [
    "StandaloneDesktopService",
    "get_f39_service",
    "reset_f39_service",
]
