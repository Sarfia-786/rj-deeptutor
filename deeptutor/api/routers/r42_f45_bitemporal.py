"""Deployed endpoints for R42-F45."""

from core.r42_features import FEATURES
from deeptutor.api.r42_domain import endpoints, f45

PRIMARY_PREFIX = FEATURES["R42-F45"].path
ALIAS_PREFIX = "/api/v2/r42/f45/bitemporal"
TYPED_FORMS = True
router = endpoints("R42-F45", ALIAS_PREFIX, f45)
