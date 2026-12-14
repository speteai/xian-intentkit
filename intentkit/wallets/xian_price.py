"""Deployment-specific valuation shared by Xian assets and wallet tools."""

import logging
from decimal import Decimal

import httpx

from intentkit.wallets.xian_networks import XianPriceConfig, get_xian_price_config

logger = logging.getLogger(__name__)

JUPITER_PRICE_API_URL = "https://api.jup.ag/price/v3"


def _decimal_to_string(value: Decimal) -> str:
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


async def _get_solana_jupiter_price_usd(solana_mint: str) -> Decimal | None:
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                JUPITER_PRICE_API_URL,
                params={"ids": solana_mint},
                timeout=30.0,
            )
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:  # pragma: no cover - log path only
        logger.error(
            "Error getting Jupiter USD price for Solana mint %s: %s",
            solana_mint,
            exc,
        )
        return None

    result_data = payload
    if "data" in payload and isinstance(payload["data"], dict):
        result_data = payload["data"]

    token_data = result_data.get(solana_mint)
    if not isinstance(token_data, dict) or token_data.get("usdPrice") is None:
        return None

    try:
        return Decimal(str(token_data["usdPrice"]))
    except Exception as exc:  # pragma: no cover - log path only
        logger.error(
            "Invalid Jupiter USD price for Solana mint %s: %s",
            solana_mint,
            exc,
        )
        return None


async def get_xian_net_worth(
    network_id: str | None,
    native_balance: Decimal | None,
) -> str:
    if not network_id or native_balance is None or native_balance <= 0:
        return "0"

    try:
        price_config = get_xian_price_config(network_id)
    except Exception as exc:  # pragma: no cover - log path only
        logger.error("Error loading Xian price config for %s: %s", network_id, exc)
        return "0"

    usd_price = await _usd_price(price_config)
    return _decimal_to_string(native_balance * usd_price) if usd_price is not None else "0"


async def _usd_price(price_config: XianPriceConfig) -> Decimal | None:
    if price_config.strategy == "fixed_usd":
        return price_config.fixed_usd
    if price_config.strategy == "solana_jupiter" and price_config.solana_mint is not None:
        return await _get_solana_jupiter_price_usd(price_config.solana_mint)
    return None
