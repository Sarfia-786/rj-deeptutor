"""Account-owned BYOK settings and cost routing for OpenAI-compatible providers."""

from __future__ import annotations

import json
from uuid import uuid4

from deeptutor.core.errors import AccessError
from deeptutor.multi_user import paths
from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.multi_user.plans import has_feature_entitlement, require_feature_entitlement
from deeptutor.services.file_io import atomic_write_json, interprocess_file_lock, read_text

ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
}
PREFIX = "dt-personal-byok-"


def is_reference(value: object) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def _path(*, writing=False):
    if get_current_user_or_none() is None:
        raise AccessError(401, "A signed-in account is required")
    if writing:
        return paths.get_owner_secrets_dir() / "byok-providers.json"
    # Reading model choices must also work on read-only, unconfigured installs.
    root = paths.SYSTEM_ROOT / paths.USER_SECRETS_DIRNAME / paths.current_owner_id()
    return root / "byok-providers.json"


def _load(path):
    try:
        return json.loads(read_text(path))
    except FileNotFoundError:
        return {}


def _public(provider, row):
    return {
        "provider": provider,
        "profile_id": row["id"],
        "model": row["model"],
        "economy_model": row.get("economy_model"),
        "key_count": len(row["keys"]),
    }


def list_providers() -> list[dict]:
    return [_public(provider, row) for provider, row in _load(_path()).items()]


def save(provider, model, economy_model, keys):
    if provider not in ENDPOINTS:
        raise AccessError(400, "Unsupported personal provider")
    model = model.strip()
    economy_model = (economy_model or "").strip() or None
    if not model:
        raise AccessError(400, "A primary model is required")
    if keys is not None:
        keys = [key.strip() for key in keys]
        if any(
            not key or len(key) > 4096 or not key.isascii() or not key.isprintable() for key in keys
        ):
            raise AccessError(400, "Invalid provider credential")
        keys = list(dict.fromkeys(keys))
    path = _path(writing=True)
    with interprocess_file_lock(path):
        rows = _load(path)
        existing = rows.get(provider, {})
        if keys is None:
            keys = existing.get("keys", [])
        if not keys:
            raise AccessError(400, "At least one API key is required")
        if len(keys) > 1 or economy_model:
            require_feature_entitlement("byok_keypool")
        row = {
            "id": existing.get("id") or PREFIX + uuid4().hex,
            "model": model,
            "economy_model": economy_model,
            "keys": keys,
        }
        rows[provider] = row
        atomic_write_json(path, rows)
    return _public(provider, row)


def remove(provider):
    path = _path()
    if not path.exists():
        return
    with interprocess_file_lock(path):
        rows = _load(path)
        if rows.pop(provider, None) is not None:
            atomic_write_json(path, rows)


def _lookup(reference):
    for provider, row in _load(_path()).items():
        if row["id"] == reference and provider in ENDPOINTS:
            return provider, row
    raise AccessError(404, "Personal provider is unavailable")


def profiles():
    """Catalog-compatible public model metadata. Credentials stay outside all catalogs."""
    if get_current_user_or_none() is None:
        return []
    return [
        {
            "id": row["profile_id"],
            "binding": row["provider"],
            "name": f"My {row['provider']}",
            "owner_bound": True,
            "models": [{"id": "primary", "name": row["model"], "model": row["model"]}],
        }
        for row in list_providers()
    ]


def resolve(reference, model_id="primary", *, background=False):
    from deeptutor.services.config.provider_runtime import ResolvedLLMConfig

    if model_id != "primary":
        raise AccessError(404, "Personal model is unavailable")
    provider, row = _lookup(reference)
    model = row["model"]
    if background and row.get("economy_model") and has_feature_entitlement("byok_keypool"):
        model = row["economy_model"]
    return ResolvedLLMConfig(
        model=model,
        provider_name=provider,
        provider_mode="standard",
        binding=provider,
        api_key=reference,
        base_url=ENDPOINTS[provider],
        effective_url=ENDPOINTS[provider],
        api_format="openai_chat",
        wire_api="chat_completions",
    )


def client_keys(reference, binding, endpoint, model, headers=None):
    """Resolve a reference against the current owner immediately before SDK use."""
    provider, row = _lookup(reference)
    if binding != provider or endpoint != ENDPOINTS[provider] or headers:
        raise AccessError(403, "Personal credentials require their configured provider")
    premium = has_feature_entitlement("byok_keypool")
    if model != row["model"] and not (premium and model == row.get("economy_model")):
        raise AccessError(403, "Personal credentials require a configured model")
    keys = row["keys"]
    return list(keys) if premium and len(keys) > 1 else keys[0]
