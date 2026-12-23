"""Deployed endpoints for R42-F46."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f46

PRIMARY_PREFIX = FEATURES["R42-F46"].path
ALIAS_PREFIX = "/api/v2/r42/f46/delta-resolution"
TYPED_FORMS = True
router = endpoints("R42-F46", ALIAS_PREFIX, f46)
