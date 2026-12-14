import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from xian_py import Wallet

from intentkit.tools.xian import bridge
from intentkit.wallets.xian import XianWalletProvider


def test_catalog_matches_python_tools():
    path = Path(__file__).parents[2] / "server/toolsets/xian/catalog.json"
    assert json.loads(path.read_text()) == bridge.catalog()


@pytest.mark.asyncio
async def test_bridge_uses_only_the_selected_wallet(monkeypatch):
    wallet = Wallet()
    balance = AsyncMock(return_value=123)
    monkeypatch.setenv("XIAN_LOCALNET_PRICE_STRATEGY", "fixed_usd")
    monkeypatch.setenv("XIAN_LOCALNET_PRICE_FIXED_USD", "2.5")
    monkeypatch.setattr(XianWalletProvider, "get_balance", balance)
    data = dict(
        name="xian_get_wallet_details",
        arguments={},
        network="xian-localnet",
        private_key=wallet.private_key,
        wallet_address=wallet.public_key,
    )
    result = await bridge.invoke(data)
    assert wallet.public_key in result and "123 XIAN" in result
    assert "307.5 USD" in result
    assert wallet.private_key not in result
    with pytest.raises(ValueError):
        await bridge.invoke(dict(data, wallet_address=Wallet().public_key))
    with pytest.raises(ValueError):
        await bridge.invoke(dict(data, name="unknown"))
    balance.assert_awaited_once()


@pytest.mark.asyncio
async def test_x402_signs_only_the_expected_payment():
    from xian_py import XianX402PaymentPayload, XianX402PaymentRequirement, verify_xian_x402_payment

    wallet = Wallet()
    requirement = XianX402PaymentRequirement(
        network="xian:xian-localnet-1",
        asset="currency",
        amount="0.001",
        pay_to=Wallet().public_key,
        resource="https://seller.test/data",
    )
    args = dict(
        challenge=requirement.to_payment_required(),
        max_amount="0.001",
        pay_to=requirement.pay_to,
        asset="currency",
        resource=requirement.resource,
    )
    data = dict(
        name="sign_x402",
        arguments=args,
        network="xian-localnet",
        private_key=wallet.private_key,
        wallet_address=wallet.public_key,
    )
    header = await bridge.invoke(data)
    payload = XianX402PaymentPayload.from_header(header)
    assert payload.payer == wallet.public_key
    assert verify_xian_x402_payment(payload, requirement).valid
    for changes in (
        dict(max_amount="0.0009"),
        dict(pay_to="other"),
        dict(asset="other"),
        dict(resource="https://other.test"),
    ):
        with pytest.raises(ValueError):
            await bridge.invoke(dict(data, arguments=args | changes))
