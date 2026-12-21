"""Compatibility shim re-exporting canonical R42-F08 module symbols."""

from core.lti.lti_1_3_university_lms_integration_adapter import (
    EVENT_TYPE,
    FEATURE_ID,
    LEDGER_TABLE,
    SOURCE_URI,
    STATE_TABLE,
    LtiUniversityLmsAdapter,
)
from core.lti.lti_1_3_university_lms_integration_schema import (
    LtiDeploymentCreateRequest,
    LtiDeploymentResponse,
    LtiDeploymentUpdateRequest,
    LtiGradePassbackRequest,
    LtiGradePassbackResponse,
    LtiIsolateRunRequest,
    LtiIsolateRunResponse,
    LtiOidcLaunchRequest,
    LtiOidcLaunchResponse,
)
from core.lti.lti_1_3_university_lms_integration_service import (
    F08LtiIntegrationService,
    get_f08_service,
    reset_f08_service,
)

__all__ = [
    "EVENT_TYPE",
    "FEATURE_ID",
    "LEDGER_TABLE",
    "SOURCE_URI",
    "STATE_TABLE",
    "F08LtiIntegrationService",
    "LtiDeploymentCreateRequest",
    "LtiDeploymentResponse",
    "LtiDeploymentUpdateRequest",
    "LtiGradePassbackRequest",
    "LtiGradePassbackResponse",
    "LtiIsolateRunRequest",
    "LtiIsolateRunResponse",
    "LtiOidcLaunchRequest",
    "LtiOidcLaunchResponse",
    "LtiUniversityLmsAdapter",
    "get_f08_service",
    "reset_f08_service",
]
