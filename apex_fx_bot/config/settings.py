"""
Apex FX Bot - Central configuration.

All runtime configuration is loaded from environment variables via Pydantic
settings, with sane defaults for development. In production every secret MUST
come from the environment (see .env.example / docker-compose.yml).
"""
from __future__ import annotations

from functools import lru_cache
from typing import List, Literal, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ------------------------------------------------------------------ Core
    APP_NAME: str = "apex-fx-bot"
    ENV: Literal["dev", "staging", "prod"] = "prod"
    DEBUG: bool = False
    TIMEZONE: str = "UTC"
    LOG_LEVEL: str = "INFO"
    LOG_DIR: str = "logs"

    # ----------------------------------------------------------- Market data
    # Comma-separated list in env, parsed to list of symbols.
    SYMBOLS: List[str] = Field(
        default_factory=lambda: [
            "EURUSD",
            "GBPUSD",
            "USDJPY",
            "GBPJPY",
            "EURJPY",
            "XAUUSD",
            "US30",
            "NAS100",
        ]
    )
    TIMEFRAMES: List[str] = Field(default_factory=lambda: ["4H", "1H", "15M", "5M"])
    ANALYSIS_REFRESH_SECONDS: int = 5
    HISTORY_BARS: int = 1000  # bars to keep in memory per (symbol, tf)

    # Market data provider.
    # Supported: "twelvedata", "polygon", "oanda", "finnhub", "mock"
    MARKET_DATA_PROVIDER: Literal[
        "twelvedata", "polygon", "oanda", "finnhub", "mock"
    ] = "twelvedata"

    TWELVEDATA_API_KEY: Optional[str] = None
    POLYGON_API_KEY: Optional[str] = None
    OANDA_API_KEY: Optional[str] = None
    OANDA_ACCOUNT_ID: Optional[str] = None
    OANDA_ENV: Literal["practice", "live"] = "practice"
    FINNHUB_API_KEY: Optional[str] = None

    # Economic calendar
    # Supported: "tradingeconomics", "finnhub", "forexfactory_scrape", "mock"
    NEWS_PROVIDER: Literal[
        "tradingeconomics", "finnhub", "forexfactory_scrape", "mock"
    ] = "finnhub"
    TRADINGECONOMICS_API_KEY: Optional[str] = None
    NEWS_PAUSE_MINUTES_BEFORE: int = 60
    NEWS_PAUSE_MINUTES_AFTER: int = 30
    NEWS_HIGH_IMPACT_ONLY: bool = True

    # ----------------------------------------------------------------- Risk
    ACCOUNT_CURRENCY: str = "USD"
    ACCOUNT_BALANCE: float = 100_000.0  # used for sizing display only
    MAX_RISK_USD: float = 250.0
    MIN_RR_RATIO: float = 2.0
    MAX_OPEN_SIGNALS: int = 5
    DAILY_MAX_SIGNALS: int = 10

    # ---------------------------------------------------------- Signal gating
    MIN_CONFIDENCE: int = 75  # 0-100
    SESSIONS_ALLOWED: List[str] = Field(
        default_factory=lambda: ["LONDON", "NEW_YORK", "LONDON_NY_OVERLAP"]
    )

    # ---------------------------------------------------------------- Telegram
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    TELEGRAM_CHAT_ID: Optional[str] = None  # signal channel/chat
    TELEGRAM_ADMIN_CHAT_ID: Optional[str] = None  # ops/alerts
    TELEGRAM_PARSE_MODE: str = "HTML"

    # ---------------------------------------------------------------- Database
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "apexfx"
    POSTGRES_USER: str = "apexfx"
    POSTGRES_PASSWORD: str = "apexfx"
    DATABASE_URL: Optional[str] = None  # if set, overrides discrete vars

    # ---------------------------------------------------------------- Redis
    REDIS_URL: Optional[str] = "redis://redis:6379/0"
    USE_REDIS: bool = True

    # ---------------------------------------------------------------- API
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8080
    API_KEY: Optional[str] = None  # bearer token for admin endpoints

    # -------------------------------------------------------------- Watchdog
    WATCHDOG_INTERVAL_SECONDS: int = 30
    STALE_DATA_THRESHOLD_SECONDS: int = 90

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @field_validator("SYMBOLS", "TIMEFRAMES", "SESSIONS_ALLOWED", mode="before")
    @classmethod
    def _split_csv(cls, v):
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return v

    @property
    def sqlalchemy_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def sqlalchemy_url_sync(self) -> str:
        # For Alembic / sync utilities
        if self.DATABASE_URL:
            return self.DATABASE_URL.replace("+asyncpg", "+psycopg")
        return (
            f"postgresql+psycopg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
