from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from app.api.deps import get_current_user
from app.models.user import User
from app.core.files import MAX_UPLOAD, read_file
from app.core.analytics import profile_result, suggest_chart

router = APIRouter(prefix="/files", tags=["File analytics"])


@router.post("/analyze/{kind}")
async def analyze(kind: Literal["csv", "xlsx"], request: Request, user: User = Depends(get_current_user)):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "File exceeds the 2 MiB limit")
        content.extend(chunk)
    try:
        result = await run_in_threadpool(read_file, bytes(content), kind)
    except Exception:
        raise HTTPException(422, "Invalid or unsupported CSV/XLSX file") from None
    profile = profile_result(result)
    return {"result": result, "profile": profile, "chart": suggest_chart(result, profile)}
