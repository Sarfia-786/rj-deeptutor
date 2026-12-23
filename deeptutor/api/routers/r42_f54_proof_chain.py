"""Deployed endpoints for R42-F54."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f54

PRIMARY_PREFIX = FEATURES["R42-F54"].path
ALIAS_PREFIX = "/api/v2/r42/f54/proof-chain"
TYPED_FORMS = True
router = endpoints("R42-F54", ALIAS_PREFIX, f54)
