from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..paper_trading import paper_engine

router = APIRouter(prefix="/api/paper", tags=["paper"])


class OrderRequest(BaseModel):
    symbol: str
    side: str = Field(pattern="^(BUY|SELL)$")
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)
    reason: str = ""


@router.get("/portfolio")
async def portfolio():
    return paper_engine.status()


@router.get("/orders")
async def orders():
    return {"orders": paper_engine.orders[-100:]}


@router.get("/positions")
async def positions():
    return {"positions": list(paper_engine.positions.values())}


@router.post("/start")
async def start():
    return paper_engine.start()


@router.post("/pause")
async def pause():
    return paper_engine.pause()


@router.post("/reset")
async def reset():
    return paper_engine.reset()


@router.post("/order")
async def place_order(body: OrderRequest):
    return paper_engine.place_order(
        body.symbol.upper(),
        body.side,  # type: ignore
        body.quantity,
        body.price,
        reason=body.reason,
    )
