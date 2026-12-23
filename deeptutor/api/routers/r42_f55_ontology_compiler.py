"""Deployed endpoints for R42-F55."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f55

PRIMARY_PREFIX = FEATURES["R42-F55"].path
ALIAS_PREFIX = "/api/v2/r42/f55/ontology-compiler"
TYPED_FORMS = True
router = endpoints("R42-F55", ALIAS_PREFIX, f55)
