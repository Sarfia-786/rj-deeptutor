"""R42-F71 Automated Knowledge-Decay & Contradiction package."""

from graphrag.knowledge_decay.automated_knowledge_decay_adapter import (
    AuditFreshnessRequest,
    AuditFreshnessResponse,
    DeprecateEdgeRequest,
    DeprecateEdgeResponse,
    GraphEdgeInput,
    KnowledgeDecayCreateRequest,
    KnowledgeDecayResponse,
    KnowledgeDecayService,
    KnowledgeDecayUpdateRequest,
    get_f71_service,
    reset_f71_service,
)

__all__ = [
    "AuditFreshnessRequest",
    "AuditFreshnessResponse",
    "DeprecateEdgeRequest",
    "DeprecateEdgeResponse",
    "GraphEdgeInput",
    "KnowledgeDecayCreateRequest",
    "KnowledgeDecayResponse",
    "KnowledgeDecayService",
    "KnowledgeDecayUpdateRequest",
    "get_f71_service",
    "reset_f71_service",
]
