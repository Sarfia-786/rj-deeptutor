"""R42-F36 active-active multi-region geo-replication package."""

from infra.multi_region.active_active_multi_region_geo_replication_adapter import (
    MultiRegionReplicationService,
    get_f36_service,
    reset_f36_service,
)

__all__ = ["MultiRegionReplicationService", "get_f36_service", "reset_f36_service"]
