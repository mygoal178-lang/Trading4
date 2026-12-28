from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..research.sizing import position_size, risk_reward

router = APIRouter(prefix="/api/research", tags=["research"])


class SizeRequest(BaseModel):
    account_equity: float = Field(gt=0, examples=[1000])
    risk_percent: float = Field(gt=0, le=100, examples=[0.5])
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    side: str = Field(default="LONG", pattern="^(LONG|SHORT)$")
    step_size: float | None = None
    min_qty: float | None = None
    min_notional: float | None = None


class RRRequest(BaseModel):
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    take_profit: float = Field(gt=0)
    side: str = Field(default="LONG", pattern="^(LONG|SHORT)$")


@router.post("/position-size")
async def api_position_size(body: SizeRequest):
    """Research-only position size from equity risk % and stop distance."""
    result = position_size(
        account_equity=body.account_equity,
        risk_percent=body.risk_percent,
        entry=body.entry,
        stop=body.stop,
        side=body.side,  # type: ignore
        step_size=body.step_size,
        min_qty=body.min_qty,
        min_notional=body.min_notional,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "invalid"))
    return result


@router.post("/risk-reward")
async def api_risk_reward(body: RRRequest):
    result = risk_reward(body.entry, body.stop, body.take_profit, side=body.side)  # type: ignore
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "invalid"))
    return result


@router.get("/position-size")
async def api_position_size_get(
    account_equity: float = Query(1000, gt=0),
    risk_percent: float = Query(0.5, gt=0, le=100),
    entry: float = Query(..., gt=0),
    stop: float = Query(..., gt=0),
    side: str = Query("LONG", pattern="^(LONG|SHORT)$"),
):
    result = position_size(
        account_equity=account_equity,
        risk_percent=risk_percent,
        entry=entry,
        stop=stop,
        side=side,  # type: ignore
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "invalid"))
    return result
