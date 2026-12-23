"""Deployed endpoints for R42-F50."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f50

PRIMARY_PREFIX = FEATURES["R42-F50"].path
ALIAS_PREFIX = "/api/v2/r42/f50/socratic-fsm"
TYPED_FORMS = True
router = endpoints("R42-F50", ALIAS_PREFIX, f50)
