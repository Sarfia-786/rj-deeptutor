"""Authenticated downloads of local study material."""

import asyncio
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.plans import PlanEntitlementError, require_feature_entitlement
from deeptutor.multi_user.usage_metering import record_pro_export
from deeptutor.services.exports.render import MEDIA, Format, render
from deeptutor.services.exports.sources import Source, read_guide
from deeptutor.services.workspace.context import current_workspace_id

router = APIRouter()


@router.get("/{source}/{key}")
async def download(source: Source, key: str, format: Format = Query(...)) -> Response:
    try:
        require_feature_entitlement("pro_exports")
        guide = await read_guide(source, key)
        if guide is None:
            raise HTTPException(404, "Study material not found")
        identity = repr((get_current_user().id, current_workspace_id(), source, key))
        data = await asyncio.to_thread(render, guide, format, identity)
        record_pro_export()
    except PlanEntitlementError as exc:
        return JSONResponse(
            {"upgrade_url": "/settings/billing", **exc.to_payload()}, status_code=402
        )
    return Response(
        data,
        media_type=MEDIA[format],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(guide.title[:100], safe='')}.{format}",
            "Cache-Control": "private, no-store",
        },
    )
