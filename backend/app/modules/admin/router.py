"""Cost and quality metrics: the numbers the design doc says to measure from week 1."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, require_role
from app.db.session import get_db

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/metrics")
async def metrics(user: CurrentUser = Depends(require_role("owner", "admin")), db: AsyncSession = Depends(get_db)):
    row = (
        await db.execute(
            text("""
        SELECT
          (SELECT COALESCE(SUM(cost_usd), 0) FROM provider_calls pc
             JOIN shoots s ON s.id = pc.shoot_id WHERE s.workspace_id = :ws)                     AS ai_cost_usd,
          (SELECT COUNT(*) FROM outputs WHERE workspace_id = :ws AND status IN ('ready','needs_review')) AS generated,
          (SELECT COUNT(*) FROM outputs WHERE workspace_id = :ws AND kept_at IS NOT NULL)          AS kept,
          (SELECT COALESCE(SUM(redo_count), 0) FROM outputs WHERE workspace_id = :ws)              AS redos,
          (SELECT AVG(qa_score) FROM outputs WHERE workspace_id = :ws AND qa_score IS NOT NULL)    AS avg_qa
    """),
            {"ws": user.workspace_id},
        )
    ).one()
    reasons = (
        await db.execute(
            text("""
        SELECT r->>'reason' AS reason, COUNT(*) AS n
        FROM outputs, jsonb_array_elements(redo_reasons) r
        WHERE workspace_id = :ws GROUP BY 1 ORDER BY 2 DESC
    """),
            {"ws": user.workspace_id},
        )
    ).all()
    kept = row.kept or 0
    return {
        "ai_cost_usd": float(row.ai_cost_usd),
        "images_generated": row.generated,
        "images_kept": kept,
        "keep_rate": round(kept / row.generated, 3) if row.generated else None,
        "cost_per_kept_image_usd": round(float(row.ai_cost_usd) / kept, 4) if kept else None,
        "redos": int(row.redos),
        "redo_reasons": {r.reason: r.n for r in reasons},
        "avg_qa_score": round(float(row.avg_qa), 3) if row.avg_qa is not None else None,
    }
