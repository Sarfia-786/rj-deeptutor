"""Explicitly enable installed R42 features. Absent features never produce fake endpoints."""

from copy import copy
from importlib import import_module
import os
import re

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.routing import APIRoute, APIWebSocketRoute

from core.r42_database import database_path
from core.r42_features import FEATURES
from core.r42_prod_runtime import get_event_signing_secret
from deeptutor.api.r42_auth_guard import (
    VerifiedPrincipal,
    get_validated_auth_secret,
    require_r42_principal,
    same_site_origin,
)


def selected_features() -> list[str]:
    values = os.getenv("R42_ENABLED_FEATURES", "").strip()
    if not values:
        return []
    keys = [v.strip().upper() for v in values.split(",")]
    if set(keys) - FEATURES.keys() or len(keys) != len(set(keys)):
        raise RuntimeError("R42_ENABLED_FEATURES requires unique IDs from R42-F01 to R42-F80")
    return sorted(keys)


async def _socket_identity(socket: WebSocket) -> VerifiedPrincipal:
    origin = socket.headers.get("origin")
    if origin is not None and not same_site_origin(socket):
        raise HTTPException(status_code=403, detail="Different socket origin")
    return await require_r42_principal(("member",))(
        request=socket,
        response=Response(),
        authorization=socket.headers.get("authorization"),
        x_api_key=socket.headers.get("x-api-key"),
        dt_token=socket.cookies.get("dt_token"),
    )


def _bind_socket(endpoint):
    async def bound(websocket: WebSocket, resource_id: str):
        try:
            principal = await _socket_identity(websocket)
        except HTTPException:
            await websocket.close(code=1008)
            return

        class TenantSocket(WebSocket):
            async def receive_json(self, mode: str = "text"):
                try:
                    message = await super().receive_json(mode)
                    if (
                        not isinstance(message, dict)
                        or await _socket_identity(websocket) != principal
                    ):
                        raise ValueError("Socket session has changed")
                    for field, expected in (
                        ("tenant_id", principal.tenant_id),
                        ("actor_id", principal.actor_id),
                    ):
                        if field in message and message[field] != expected:
                            raise ValueError("Mismatched socket identity")
                        message[field] = expected
                    return message
                except (ValueError, HTTPException) as exc:
                    await self.close(code=1008)
                    raise WebSocketDisconnect(code=1008) from exc

        await endpoint(
            TenantSocket(websocket.scope, websocket.receive, websocket.send), resource_id
        )

    return bound


def mount_r42_routes(app: FastAPI) -> None:
    keys = selected_features()
    if keys:
        get_validated_auth_secret()
        get_event_signing_secret()
        database_path("R42_AUTH_DB_PATH")
        if not os.getenv("R42_DATABASE_URL"):
            database_path("R42_PROD_DB_PATH")
    available = []
    guard = require_r42_principal(("member",))
    for key in keys:
        feature = FEATURES[key]
        module = import_module("deeptutor.api.routers." + feature.module)
        alias = module.ALIAS_PREFIX
        if module.PRIMARY_PREFIX != feature.path or not alias.startswith(
            "/api/v2/r42/" + key[-3:].lower() + "/"
        ):
            raise RuntimeError(f"Unexpected route contract for {key}")
        router: APIRouter = module.router
        http = copy(router)
        http.routes = []
        methods = set()
        actions = set()
        views = set()
        for route in router.routes:
            if not isinstance(route, (APIRoute, APIWebSocketRoute)) or not any(
                route.path == base or route.path.startswith(base + "/")
                for base in (alias, feature.path)
            ):
                raise RuntimeError(f"Unexpected route outside {key}")
            if isinstance(route, APIWebSocketRoute):
                if key != "R42-F22" or not route.path.endswith("/{resource_id}/ws"):
                    raise RuntimeError(f"Unrecognized R42 socket contract for {key}")
                app.add_api_websocket_route(route.path, _bind_socket(route.endpoint))
                continue
            http.routes.append(route)
            if route.path == feature.path:
                methods.update(route.methods)
            elif "GET" in route.methods and route.path.startswith(feature.path + "/{resource_id}/"):
                view = route.path.split("/")[-1]
                if view != "stream" and re.fullmatch(r"[a-z][a-z0-9-]*", view):
                    views.add(view)
            elif "POST" in route.methods:
                # Expose only installed, single-resource JSON actions. Webhooks
                # and nested routes require their own transport or review UI.
                parent = feature.path + "/{resource_id}/"
                if route.path.startswith(parent):
                    action = route.path[len(parent) :]
                    if re.fullmatch(r"[a-z][a-z0-9-]*", action) and not action.endswith("webhook"):
                        actions.add(action)
        if "GET" not in methods:
            raise RuntimeError(f"Missing collection endpoint for {key}")
        # Also guard the router itself, including auxiliary actions and aliases.
        app.include_router(http, dependencies=[Depends(guard)])
        available.append(
            {
                "id": key,
                "path": feature.path,
                "batch": (int(key[-2:]) - 1) // 5 + 1,
                "actions": sorted(actions),
                **(
                    {"forms": True, "views": sorted(views)}
                    if getattr(module, "TYPED_FORMS", False)
                    else {}
                ),
            }
        )

    @app.get("/api/v2/r42/catalog", tags=["R42"])
    async def catalog(principal: VerifiedPrincipal = Depends(guard)) -> dict:
        return {"features": available, "tenant": principal.tenant_id}
