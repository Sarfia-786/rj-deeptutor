"""Compatibility shim re-exporting canonical R42-F07 module symbols."""

from core.r10_r02.r10_r02_socratic_voice_tutoring_loop_adapter import (
    EVENT_TYPE,
    FEATURE_ID,
    LEDGER_TABLE,
    SOURCE_URI,
    STATE_TABLE,
    SocraticVoiceDispatchAdapter,
)
from core.r10_r02.r10_r02_socratic_voice_tutoring_loop_schema import (
    VoiceDispatchRequest,
    VoiceDispatchResponse,
    VoiceTurnCreateRequest,
    VoiceTurnResponse,
    VoiceTurnUpdateRequest,
)
from core.r10_r02.r10_r02_socratic_voice_tutoring_loop_service import (
    F07SocraticVoiceService,
    get_f07_service,
    reset_f07_service,
)

__all__ = [
    "EVENT_TYPE",
    "FEATURE_ID",
    "LEDGER_TABLE",
    "SOURCE_URI",
    "STATE_TABLE",
    "F07SocraticVoiceService",
    "SocraticVoiceDispatchAdapter",
    "VoiceDispatchRequest",
    "VoiceDispatchResponse",
    "VoiceTurnCreateRequest",
    "VoiceTurnResponse",
    "VoiceTurnUpdateRequest",
    "get_f07_service",
    "reset_f07_service",
]
