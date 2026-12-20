"""FastAPI router for R42-F22 R11 CRDT Multiplayer Co-Editing & Presence."""

from __future__ import annotations

from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse

from collab.crdt.r11_crdt_multiplayer_co_editing_presence_adapter import (
    CrdtPresenceRequest,
    CrdtPresenceResponse,
    CrdtRoomCreateRequest,
    CrdtRoomResponse,
    CrdtRoomUpdateRequest,
    CrdtSnapshotResponse,
    CrdtSyncDeltaRequest,
    CrdtSyncDeltaResponse,
    get_f22_service,
)
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/r11-crdt-multiplayer-co-editing-presence"
ALIAS_PREFIX = "/api/v2/r42/f22/crdt-collab"

router = APIRouter(tags=["r42-f22-crdt-collab"])


def _raise_domain(exc: R42DomainError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
        headers=NO_STORE_HEADERS,
    ) from exc


def _register_routes(prefix: str) -> None:
    @router.get(f"{prefix}/healthz")
    async def healthz(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f22_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f22_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=CrdtRoomResponse)
    async def create_item(
        body: CrdtRoomCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> CrdtRoomResponse:
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "MISSING_IDEMPOTENCY_KEY",
                    "message": "Idempotency-Key header is required.",
                },
                headers=NO_STORE_HEADERS,
            )
        try:
            res, created = get_f22_service().create_room(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[CrdtRoomResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[CrdtRoomResponse]:
        try:
            return get_f22_service().list_rooms(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=CrdtRoomResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> CrdtRoomResponse:
        try:
            return get_f22_service().get_room(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=CrdtRoomResponse)
    async def update_item(
        resource_id: str,
        body: CrdtRoomUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> CrdtRoomResponse:
        try:
            return get_f22_service().update_room(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.delete(f"{prefix}/{{resource_id}}")
    async def delete_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("admin",))),
    ) -> dict[str, Any]:
        try:
            return get_f22_service().delete_room(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/sync-delta", response_model=CrdtSyncDeltaResponse)
    async def sync_delta_item(
        resource_id: str,
        body: CrdtSyncDeltaRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> CrdtSyncDeltaResponse:
        try:
            return get_f22_service().sync_delta(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/presence", response_model=CrdtPresenceResponse)
    async def presence_item(
        resource_id: str,
        body: CrdtPresenceRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> CrdtPresenceResponse:
        try:
            return get_f22_service().update_presence(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/snapshot", response_model=CrdtSnapshotResponse)
    async def snapshot_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> CrdtSnapshotResponse:
        try:
            return get_f22_service().get_snapshot(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/stream")
    async def stream_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StreamingResponse:
        try:
            gen = get_f22_service().stream_collab_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.websocket(f"{prefix}/{{resource_id}}/ws")
    async def crdt_websocket(websocket: WebSocket, resource_id: str) -> None:
        await websocket.accept()
        try:
            while True:
                msg = await websocket.receive_json()
                tenant_id = str(msg.get("tenant_id") or "")
                actor_id = str(msg.get("actor_id") or "ws_peer")
                if not tenant_id:
                    await websocket.send_json({"error": "MISSING_TENANT_ID"})
                    continue
                req = CrdtSyncDeltaRequest(
                    client_id=str(msg.get("client_id") or actor_id),
                    lamport_clock=int(msg.get("lamport_clock", 1)),
                    updates=dict(msg.get("updates") or {}),
                    expected_version=msg.get("expected_version"),
                )
                try:
                    res = get_f22_service().sync_delta(
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        resource_id=resource_id,
                        request=req,
                    )
                    await websocket.send_json(res.model_dump())
                except R42DomainError as exc:
                    await websocket.send_json({"error": exc.code, "message": exc.message})
        except WebSocketDisconnect:
            return


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
