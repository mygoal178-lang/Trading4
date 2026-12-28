from fastapi import APIRouter

router = APIRouter(prefix="/api/signals", tags=["signals"])

# In-memory until DB-backed
_SIGNAL_LOG: list[dict] = []


@router.get("")
async def list_signals(limit: int = 50):
    return {"signals": _SIGNAL_LOG[-limit:], "count": len(_SIGNAL_LOG)}


@router.get("/{signal_id}")
async def get_signal(signal_id: str):
    for s in _SIGNAL_LOG:
        if s.get("id") == signal_id:
            return s
    return {"error": "Signal not found"}
