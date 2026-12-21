"""Compatibility shim re-exporting canonical R42-F06 module symbols."""

from core.temporal.temporal_knowledge_graph_versioning_adapter import (
    EVENT_TYPE,
    FEATURE_ID,
    LEDGER_TABLE,
    SOURCE_URI,
    STATE_TABLE,
    TemporalKnowledgeGraphAdapter,
)
from core.temporal.temporal_knowledge_graph_versioning_schema import (
    RankCandidateInput,
    TemporalQueryRequest,
    TemporalQueryResponse,
    TemporalSnapshotCreateRequest,
    TemporalSnapshotResponse,
    TemporalSnapshotUpdateRequest,
)
from core.temporal.temporal_knowledge_graph_versioning_service import (
    F06TemporalKgService,
    get_f06_service,
    reset_f06_service,
)

__all__ = [
    "EVENT_TYPE",
    "FEATURE_ID",
    "LEDGER_TABLE",
    "SOURCE_URI",
    "STATE_TABLE",
    "F06TemporalKgService",
    "RankCandidateInput",
    "TemporalKnowledgeGraphAdapter",
    "TemporalQueryRequest",
    "TemporalQueryResponse",
    "TemporalSnapshotCreateRequest",
    "TemporalSnapshotResponse",
    "TemporalSnapshotUpdateRequest",
    "get_f06_service",
    "reset_f06_service",
]
