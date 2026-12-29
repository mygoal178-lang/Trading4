from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Market
    coingecko_demo_api_key: str = ""
    market_refresh_seconds: int = 60
    top_asset_count: int = 50
    stale_data_seconds: int = 180

    # Binance public only (no keys).
    # data-api.binance.vision is reachable from regions where api.binance.com returns HTTP 451.
    binance_api_base: str = "https://data-api.binance.vision"
    binance_futures_base: str = "https://fapi.binance.com"
    binance_enabled: bool = True

    # FCS API (forex / multi-market REST + WebSocket)
    # WebSocket key is separate from REST on some plans; both can use the same value if your account allows it.
    fcs_api_key: str = "22pYxPL3fyfM4eT8hi1ITDgtafGga"
    fcs_ws_key: str = "22pYxPL3fyfM4eT8hi1ITDgtafGga"
    fcs_rest_base: str = "https://api-v4.fcsapi.com"
    fcs_ws_url: str = "wss://ws-v4.fcsapi.com/ws"
    fcs_enabled: bool = True

    # Scanner
    scanner_max_pairs: int = 200  # cap concurrent analysis for rate limits
    scanner_cache_ttl_seconds: int = 120
    scanner_default_interval: str = "1h"

    # CORS
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Supabase
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_enabled: bool = False

    # Optional LLM
    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_enabled: bool = False
    llm_budget_per_hour: int = 20

    # Paper trading
    paper_starting_balance: float = 1000.0
    paper_max_positions: int = 3
    paper_max_risk_pct: float = 0.5
    paper_daily_loss_limit_pct: float = 2.0
    paper_fee_bps: float = 10.0
    paper_slippage_bps: float = 5.0

    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_role_key and self.supabase_enabled)


settings = Settings()
