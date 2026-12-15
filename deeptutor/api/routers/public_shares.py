"""Owner controls and anonymous reads use separate route policies."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_auth
from deeptutor.core.errors import AccessError
from deeptutor.services.auth import TokenPayload
from deeptutor.services.exports.sources import Source
from deeptutor.services.shares import snapshots


async def signed_in(payload: TokenPayload | None = Depends(require_auth)):
    if payload is None:
        raise HTTPException(401, "Sign in to manage public links")


router = APIRouter(dependencies=[Depends(signed_in)])
public_router = APIRouter()


class SourceRequest(BaseModel):
    source: Source
    key: str = Field(min_length=1, max_length=250)


class PublishRequest(SourceRequest):
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")


@router.post("/preview")
async def preview(body: SourceRequest):
    snap = await snapshots.preview(body.source, body.key)
    return {"snapshot": snap, "fingerprint": snapshots.fingerprint(snap)}


@router.post("", status_code=201)
async def publish(body: PublishRequest):
    snap = await snapshots.preview(body.source, body.key)
    return await asyncio.to_thread(snapshots.publish, body.source, body.key, snap, body.fingerprint)


@router.get("")
def list_owned():
    return snapshots.owned()


@router.delete("/{token}", status_code=204)
def revoke(token: str):
    snapshots.revoke(token)


@public_router.get("/{token}", response_model=snapshots.Snapshot)
def read_public(token: str, response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        return snapshots.public(token)
    except AccessError as exc:
        raise HTTPException(
            exc.status_code, exc.detail, headers={"Cache-Control": "no-store"}
        ) from exc
