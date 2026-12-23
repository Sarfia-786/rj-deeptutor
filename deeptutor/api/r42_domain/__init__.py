"""Typed R42 endpoints backed by the tenant-specific storage contract."""

from contextlib import contextmanager
from functools import lru_cache
import os
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from core.r42_actions import Command, Operations, check_size, invalid
from core.r42_features import FEATURES
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import NO_STORE_HEADERS, require_r42_principal

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True
    )


class Revision(Input):
    expected_version: int = Field(ge=1)
    status: Name | None = None


class Action(Input):
    expected_version: int | None = Field(default=None, ge=1)


def admin(user):
    return user.has_any_role(("admin",))


def check(condition, message="Invalid request", status=422):
    if not condition:
        invalid(message, status)


def validate(cls, values):
    try:
        return cls.model_validate(values).model_dump()
    except ValidationError:
        invalid("Settings violate the feature contract")


def owner(item, user):
    check(item.actor_id == user.actor_id or admin(user), "Owner access required", 403)


@contextmanager
def errors():
    try:
        yield
    except R42DomainError as exc:
        raise HTTPException(
            exc.status_code, {"code": exc.code, "message": exc.message}, headers=NO_STORE_HEADERS
        ) from exc


def endpoints(key, alias, domain):
    feature = FEATURES[key]
    router = APIRouter(tags=[key])
    member = Depends(require_r42_principal(("member",)))
    private = getattr(domain, "PRIVATE", False)
    guard = Lock()

    @lru_cache(maxsize=1)
    def connect(pid, path, url):
        return Operations(
            feature_id=key,
            state_table=feature.state,
            ledger_table=feature.ledger,
            event_type=key + ".activity",
            source_uri=feature.path,
        )

    def store():
        with guard:
            return connect(
                os.getpid(), os.getenv("R42_PROD_DB_PATH"), os.getenv("R42_DATABASE_URL")
            )

    def visible(row, user):
        return not private or row.actor_id == user.actor_id

    def read(resource_id, user):
        row = store().get(tenant_id=user.tenant_id, resource_id=resource_id)
        check(visible(row, user), "Record not found", 404)
        return row

    def present(row, user):
        data = domain.summary(row, user)
        return dict(
            resource_id=row.resource_id,
            tenant_id=row.tenant_id,
            actor_id=row.actor_id,
            version=row.version,
            status=row.status,
            created_at=row.created_at,
            updated_at=row.updated_at,
            **data,
        )

    def contract(user=member):
        schemas = {
            "create": domain.Create.model_json_schema(),
            "update": domain.Update.model_json_schema(),
            **{name: model.model_json_schema() for name, (model, _) in domain.actions.items()},
        }

        for name, schema in schemas.items():
            schema["$id"] = f"urn:deeptutor:{key}:v1:{name}"
        return schemas

    def health(user=member):
        with errors():
            result = store().healthz(tenant_id=user.tenant_id)
            if private:
                result.pop("active_resources")
            return result

    def ledger(user=member):
        with errors():
            check(admin(user), "Administrator required", 403)
            return store().ledger_summary(tenant_id=user.tenant_id)

    def create(
        body: domain.Create,
        response: Response,
        user=member,
        idem: str = Header("", alias="Idempotency-Key"),
    ):
        with errors():
            settings = body.model_dump()
            domain.validate_settings(settings, user)
            check_size(settings)
            row, made = store().create(
                tenant_id=user.tenant_id,
                actor_id=user.actor_id,
                idempotency_key=idem,
                payload=settings,
            )
            response.status_code = 201 if made else 200
            return present(row, user)

    def listing(user=member):
        with errors():
            return [
                present(r, user)
                for r in store().list_active(tenant_id=user.tenant_id)
                if visible(r, user)
            ]

    def get(resource_id: str, user=member):
        with errors():
            return present(read(resource_id, user), user)

    def update(resource_id: str, body: domain.Update, user=member):
        with errors():
            row = read(resource_id, user)
            owner(row, user)
            patch = body.model_dump(exclude_none=True, exclude={"expected_version", "status"})
            check(patch or body.status, "Provide a change")
            check(
                body.status
                in (None, "active", "archived", "paused", "reindexing", "retired", "inactive"),
                "Unknown status",
            )
            values = {k: row.payload[k] for k in domain.Create.model_fields if k in row.payload}
            settings = validate(domain.Create, values | patch)
            domain.validate_settings(settings, user)
            if hasattr(domain, "check_change"):
                domain.check_change(row, settings, user)
            check_size(row.payload | settings)
            row = store().update(
                tenant_id=user.tenant_id,
                actor_id=user.actor_id,
                resource_id=resource_id,
                expected_version=body.expected_version,
                payload_updates=settings,
                status=body.status,
            )
            return present(row, user)

    def delete(resource_id: str, user=member):
        with errors():
            check(admin(user), "Administrator required", 403)
            read(resource_id, user)
            return store().soft_delete(
                tenant_id=user.tenant_id, actor_id=user.actor_id, resource_id=resource_id
            )

    def stream(resource_id: str, user=member):
        with errors():
            row = read(resource_id, user)
            owner(row, user)
            data = list(store().stream_events(tenant_id=user.tenant_id, resource_id=resource_id))
            return StreamingResponse(
                iter(data), media_type="text/event-stream", headers=NO_STORE_HEADERS
            )

    def action(name, model, fn):
        def execute(
            resource_id: str,
            body: model,
            user=member,
            idem: str = Header("", alias="Idempotency-Key"),
        ):
            with errors():
                command = Command(name, idem, user.actor_id, user.roles, body.expected_version)
                return store().apply(
                    user.tenant_id,
                    resource_id,
                    command,
                    body.model_dump(),
                    lambda row: fn(row, body, user),
                    private=private,
                    verify_replay=(
                        lambda item, saved: domain.verify_replay(item, body, user, saved)
                    )
                    if hasattr(domain, "verify_replay")
                    else None,
                )

        execute.__name__ = name.replace("-", "_")
        return execute

    def view(fn):
        def show(resource_id: str, user=member):
            with errors():
                return fn(read(resource_id, user), user)

        show.__name__ = fn.__name__
        return show

    for path in (feature.path, alias):
        router.get(path + "/contract")(contract)
        router.get(path + "/healthz")(health)
        router.get(path + "/ledger")(ledger)
        router.post(path)(create)
        router.get(path)(listing)
        item = path + "/{resource_id}"
        router.get(item)(get)
        router.put(item)(update)
        router.delete(item)(delete)
        router.get(item + "/stream")(stream)
        for name, (model, fn) in domain.actions.items():
            router.post(item + "/" + name)(action(name, model, fn))
        for name, fn in getattr(domain, "views", {}).items():
            router.get(item + "/" + name)(view(fn))
        if hasattr(domain, "register_routes"):
            domain.register_routes(router, item, action)
    return router
