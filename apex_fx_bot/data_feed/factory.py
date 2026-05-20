"""
Provider factory based on settings.MARKET_DATA_PROVIDER.
"""
from __future__ import annotations

from apex_fx_bot.config.settings import settings
from apex_fx_bot.data_feed.base import MarketDataProvider
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


def build_provider() -> MarketDataProvider:
    name = settings.MARKET_DATA_PROVIDER.lower()
    if name == "twelvedata":
        from apex_fx_bot.data_feed.providers.twelvedata_provider import TwelveDataProvider
        return TwelveDataProvider()
    if name == "oanda":
        from apex_fx_bot.data_feed.providers.oanda_provider import OandaProvider
        return OandaProvider()
    if name == "mock":
        from apex_fx_bot.data_feed.providers.mock_provider import MockProvider
        return MockProvider()
    log.warning("Unknown provider '%s' - falling back to MockProvider", name)
    from apex_fx_bot.data_feed.providers.mock_provider import MockProvider
    return MockProvider()
