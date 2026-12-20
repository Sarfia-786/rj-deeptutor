"""R42-F40 Final Platform Integration (P6: StrataIQ Intelligence Cloud)."""

from packages.platform_adapter.final_platform_integration_adapter import (
    PlatformIntegrationService,
    get_f40_service,
    reset_f40_service,
)

__all__ = ["PlatformIntegrationService", "get_f40_service", "reset_f40_service"]
