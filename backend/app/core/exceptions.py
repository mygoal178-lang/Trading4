class GrokTradeError(Exception):
    """Base application error."""


class MarketDataError(GrokTradeError):
    """Market provider or data quality failure."""


class DatabaseError(GrokTradeError):
    """Supabase / persistence failure."""


class AgentError(GrokTradeError):
    """Agent execution failure."""


class RiskVetoError(GrokTradeError):
    """Risk analyst rejected a signal."""


class PaperTradingError(GrokTradeError):
    """Paper trading engine error."""
