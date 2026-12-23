"""Deployed endpoints for R42-F42."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f42

PRIMARY_PREFIX = FEATURES["R42-F42"].path
ALIAS_PREFIX = "/api/v2/r42/f42/hipporag2"
TYPED_FORMS = True
router = endpoints("R42-F42", ALIAS_PREFIX, f42)
