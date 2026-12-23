"""Deployed endpoints for R42-F48."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f48

PRIMARY_PREFIX = FEATURES["R42-F48"].path
ALIAS_PREFIX = "/api/v2/r42/f48/bkt-fsrs"
TYPED_FORMS = True
router = endpoints("R42-F48", ALIAS_PREFIX, f48)
