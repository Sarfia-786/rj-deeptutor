"""Deployed endpoints for R42-F49."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f49

PRIMARY_PREFIX = FEATURES["R42-F49"].path
ALIAS_PREFIX = "/api/v2/r42/f49/gap-backtracer"
TYPED_FORMS = True
router = endpoints("R42-F49", ALIAS_PREFIX, f49)
