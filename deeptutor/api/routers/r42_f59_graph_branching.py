"""Deployed endpoints for R42-F59."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f59

PRIMARY_PREFIX = FEATURES["R42-F59"].path
ALIAS_PREFIX = "/api/v2/r42/f59/graph-branching"
TYPED_FORMS = True
router = endpoints("R42-F59", ALIAS_PREFIX, f59)
