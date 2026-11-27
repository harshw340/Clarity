from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from ..deps import Container, container
from ..schemas import FeedbackIn
from ..services import feedback as svc
from ..services.learning import IMPROVEMENT_REASONS

router = APIRouter(prefix="/api/messages", tags=["feedback"])


@router.post("/{mid}/feedback")
def submit(mid: str, body: FeedbackIn, c: Container = Depends(container)):
    with c.db.session() as conn:
        try:
            result = svc.submit_feedback(conn, mid, body.rating)
        except svc.FeedbackError as exc:
            raise HTTPException(exc.status, str(exc))
    if body.rating == "bad":
        result["reason_options"] = IMPROVEMENT_REASONS
    return result


@router.delete("/{mid}/feedback", status_code=204)
def clear(mid: str, c: Container = Depends(container)):
    with c.db.session() as conn:
        svc.clear_feedback(conn, mid)
    return Response(status_code=204)
