"""Deployed endpoints for R42-F44."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f44

PRIMARY_PREFIX = FEATURES["R42-F44"].path
ALIAS_PREFIX = "/api/v2/r42/f44/rebac-walk"
TYPED_FORMS = True
router = endpoints("R42-F44", ALIAS_PREFIX, f44)
