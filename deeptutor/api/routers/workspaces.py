"""Seat-backed Team/Classroom workspaces, separate from personal content workspaces."""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints

from deeptutor.multi_user import workspaces

router = APIRouter()
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class Named(BaseModel):
    name: Name


class Membership(BaseModel):
    role: workspaces.MemberRole = "member"


class Invitation(BaseModel):
    token: str = Field(min_length=1, max_length=128)


@router.get("")
def list_classrooms():
    return workspaces.list_classrooms()


@router.post("", status_code=201)
def create_classroom(body: Named):
    return workspaces.create(body.name)


@router.post("/join")
def join(body: Invitation):
    return workspaces.accept(body.token)


@router.get("/{room}")
def overview(room: str):
    return workspaces.details(room)


@router.patch("/{room}", status_code=204)
def rename(room: str, body: Named):
    workspaces.rename(room, body.name)


@router.delete("/{room}", status_code=204)
def remove(room: str):
    workspaces.delete(room)


@router.post("/{room}/invites", status_code=201)
def create_invite(room: str, body: Membership):
    return workspaces.invite(room, body.role)


@router.delete("/{room}/invites/{key}", status_code=204)
def revoke_invite(room: str, key: str):
    workspaces.revoke(room, key)


@router.patch("/{room}/members/{account}", status_code=204)
def change_role(room: str, account: str, body: Membership):
    workspaces.change_role(room, account, body.role)


@router.delete("/{room}/members/{account}", status_code=204)
def remove_member(room: str, account: str):
    workspaces.remove_member(room, account)


@router.post("/{room}/shares", status_code=201)
def share_library(room: str, body: Named):
    return workspaces.share(room, body.name)


@router.delete("/{room}/shares/{key}", status_code=204)
def unshare(room: str, key: str):
    workspaces.unshare(room, key)


@router.get("/{room}/shares/{key}/documents")
def documents(room: str, key: str):
    return workspaces.documents(room, key)


@router.get("/{room}/shares/{key}/file", response_class=FileResponse)
def download(room: str, key: str, name: str = Query(min_length=1, max_length=2048)):
    path = workspaces.document(room, key, name)
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=path.name,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
