from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.tools.base import ToolException

from intentkit.tools.xian.dex_quote import XianDexQuote
from intentkit.tools.xian.dex_trade import XianDexTrade
from intentkit.tools.xian.get_events_for_tx import XianGetEventsForTx
from intentkit.tools.xian.get_wallet_details import XianGetWalletDetails
from intentkit.tools.xian.read_contract_state import XianReadContractState
from intentkit.tools.xian.send_contract_transaction import (
    XianSendContractTransaction,
)
from intentkit.tools.xian.utils import format_xian_amount
from intentkit.wallets.xian import get_wallet_provider


def _mock_xian_env(monkeypatch) -> None:
    def _load(key: str, default: str | None = None) -> str | None:
        mapping = {
            "XIAN_LOCALNET_RPC_URL": "http://127.0.0.1:27657",
            "XIAN_LOCALNET_CHAIN_ID": "xian-localnet-1",
        }
        return mapping.get(key, default)

    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", _load)


def _mock_context() -> MagicMock:
    mock_agent = MagicMock()
    mock_agent.network_id = "xian-localnet"
    mock_agent.id = "agent-xian"
    mock_agent.wallet_provider = "xian"
    ctx = MagicMock()
    ctx.agent = mock_agent
    return ctx


def _provider(monkeypatch):
    _mock_xian_env(monkeypatch)
    provider = get_wallet_provider(
        {
            "private_key": "7cef134072db25484d4f5384bd6cec5b4a1fce84a371680e0d218c51ff2adafc",
            "network_id": "xian-localnet",
        }
    )
    return provider


def test_format_xian_amount_preserves_integer_zeroes():
    assert format_xian_amount(Decimal("40")) == "40"
    assert format_xian_amount("400") == "400"
    assert format_xian_amount(Decimal("0.4000")) == "0.4"


@pytest.mark.asyncio
async def test_xian_get_wallet_details(monkeypatch):
    tool = XianGetWalletDetails()
    ctx = _mock_context()
    provider = _provider(monkeypatch)
    provider.get_balance = AsyncMock(return_value="42")

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        result = await tool._arun()

    assert "Xian wallet address" in result
    assert "xian-localnet" in result
    assert "42 XIAN" in result


@pytest.mark.asyncio
async def test_xian_read_contract_state(monkeypatch):
    tool = XianReadContractState()
    ctx = _mock_context()
    provider = _provider(monkeypatch)
    provider.get_state = AsyncMock(return_value={"balance": "5"})

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        result = await tool._arun("currency", "balances", ["alice"])

    assert "currency.balances:alice" in result
    assert '"balance": "5"' in result


@pytest.mark.asyncio
async def test_xian_send_contract_transaction(monkeypatch):
    tool = XianSendContractTransaction()
    ctx = _mock_context()
    provider = _provider(monkeypatch)
    provider.send_contract_transaction = AsyncMock(
        return_value=SimpleNamespace(
            tx_hash="tx-123",
            mode="checktx",
            accepted=True,
            finalized=True,
            message=None,
            receipt=None,
        )
    )

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        result = await tool._arun(
            contract="submission",
            function="submit_contract",
            kwargs={"name": "hello"},
        )

    assert "submission.submit_contract" in result
    assert "tx-123" in result
    assert "Finalized: True" in result


@pytest.mark.asyncio
async def test_xian_get_events_for_tx(monkeypatch):
    tool = XianGetEventsForTx()
    ctx = _mock_context()
    provider = _provider(monkeypatch)
    provider.get_events_for_transaction = AsyncMock(
        return_value=[
            SimpleNamespace(
                raw={
                    "id": 12,
                    "tx_hash": "tx-123",
                    "contract": "currency",
                    "event": "Transfer",
                    "data": {"to": "bob", "amount": 25},
                }
            )
        ]
    )

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        result = await tool._arun("tx-123")

    assert "Indexed events for transaction tx-123" in result
    assert '"event": "Transfer"' in result
    assert '"amount": 25' in result


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_cls", [XianDexQuote, XianDexTrade])
@pytest.mark.parametrize("amount", ["Infinity", "-Infinity", "NaN", "sNaN"])
async def test_xian_dex_rejects_nonfinite_amount_before_quoting(tool_cls, amount):
    with (
        patch.object(tool_cls, "get_xian_provider", new_callable=AsyncMock),
        patch(f"{tool_cls.__module__}.quote_trade", new_callable=AsyncMock) as quote,
        pytest.raises(ToolException, match="amount must be finite"),
    ):
        await tool_cls()._arun(
            side="sell", buy_token="con_token", sell_token="currency", amount=amount
        )

    quote.assert_not_awaited()


@pytest.mark.asyncio
async def test_xian_dex_quote_sell(monkeypatch):
    tool = XianDexQuote()
    ctx = _mock_context()
    provider = _provider(monkeypatch)

    async def get_state(contract: str, variable: str, *keys):
        if (contract, variable, keys) == (
            "con_pairs",
            "toks_to_pair",
            ("con_token", "currency"),
        ):
            return 7
        if (contract, variable, keys) == (
            "con_pairs",
            "pairs",
            ("7", "reserve0"),
        ):
            return 500
        if (contract, variable, keys) == (
            "con_pairs",
            "pairs",
            ("7", "reserve1"),
        ):
            return 1000
        if (contract, variable, keys) == (
            "con_dex",
            "zero_fee_signers",
            (provider.address,),
        ):
            return None
        if contract == "con_dex" and variable == "fee_on_transfer_tokens":
            return None
        raise AssertionError(f"unexpected get_state: {contract}.{variable} {keys}")

    provider.get_state = AsyncMock(side_effect=get_state)
    provider.call_contract = AsyncMock()

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        result = await tool._arun(
            side="sell",
            buy_token="con_token",
            sell_token="currency",
            amount="100",
        )

    assert "Xian DEX quote (sell)" in result
    assert "Pair: 7" in result
    assert "Expected output:" in result
    assert "Minimum output with slippage:" in result
    assert "Router execution path: con_dex.swapExactTokenForToken(...)" in result
    assert "Approval target for execution: con_dex" in result
    provider.call_contract.assert_not_awaited()


@pytest.mark.asyncio
async def test_xian_dex_trade_buy_with_auto_approve(monkeypatch):
    tool = XianDexTrade()
    ctx = _mock_context()
    provider = _provider(monkeypatch)

    async def get_state(contract: str, variable: str, *keys):
        if (contract, variable, keys) == (
            "con_pairs",
            "toks_to_pair",
            ("con_token", "currency"),
        ):
            return 11
        if (contract, variable, keys) == (
            "con_pairs",
            "pairs",
            ("11", "reserve0"),
        ):
            return 500
        if (contract, variable, keys) == (
            "con_pairs",
            "pairs",
            ("11", "reserve1"),
        ):
            return 1000
        if (contract, variable, keys) == (
            "con_dex",
            "zero_fee_signers",
            (provider.address,),
        ):
            return None
        if contract == "con_dex" and variable == "fee_on_transfer_tokens":
            return None
        raise AssertionError(f"unexpected get_state: {contract}.{variable} {keys}")

    provider.get_state = AsyncMock(side_effect=get_state)
    provider.call_contract = AsyncMock()
    provider.get_allowance = AsyncMock(return_value=0)
    provider.approve = AsyncMock(
        return_value=SimpleNamespace(
            tx_hash="approve-123",
            mode="commit",
            accepted=True,
            finalized=True,
            message=None,
            receipt=None,
        )
    )
    provider.send_contract_transaction = AsyncMock(
        return_value=SimpleNamespace(
            tx_hash="trade-123",
            mode="commit",
            accepted=True,
            finalized=True,
            message=None,
            receipt=None,
        )
    )

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        result = await tool._arun(
            side="buy",
            buy_token="con_token",
            sell_token="currency",
            amount="50.5",
            slippage=0.5,
        )

    provider.approve.assert_awaited_once()
    provider.send_contract_transaction.assert_awaited_once()
    approval_call = provider.approve.await_args
    trade_call = provider.send_contract_transaction.await_args
    assert approval_call is not None
    assert trade_call is not None
    assert approval_call.kwargs["spender"] == "con_dex"
    approve_amount = approval_call.kwargs["amount"]
    assert approve_amount > Decimal("110")
    assert not isinstance(approve_amount, float)
    trade_kwargs = trade_call.kwargs["kwargs"]
    assert trade_call.kwargs["contract"] == "con_dex"
    assert trade_call.kwargs["function"] == "swapExactTokenForToken"
    assert trade_kwargs["amountIn"] > Decimal("110")
    assert trade_kwargs["amountOutMin"] == Decimal("50.2475")
    assert trade_kwargs["pair"] == 11
    assert trade_kwargs["src"] == "currency"
    assert trade_kwargs["to"] == provider.address
    assert isinstance(trade_kwargs["deadline"], dict)
    assert "__time__" in trade_kwargs["deadline"]
    assert "approve-123" in result
    assert "trade-123" in result
    provider.call_contract.assert_not_awaited()


@pytest.mark.asyncio
async def test_xian_dex_trade_requires_allowance_when_auto_approve_disabled(
    monkeypatch,
):
    tool = XianDexTrade()
    ctx = _mock_context()
    provider = _provider(monkeypatch)

    async def call_contract(contract: str, function: str, kwargs: dict):
        if contract == "con_pairs" and function == "getReserves":
            return [1000, 500, 0]
        if contract == "con_dex" and function == "getTradeFeeBps":
            return 30
        if contract == "con_dex" and function == "getAmountOut":
            return 40
        raise AssertionError(f"unexpected call: {contract}.{function} {kwargs}")

    async def get_state(contract: str, variable: str, *keys):
        if (contract, variable, keys) == (
            "con_pairs",
            "toks_to_pair",
            ("con_token", "currency"),
        ):
            return 5
        if (contract, variable, keys) == (
            "con_pairs",
            "pairs",
            ("5", "reserve0"),
        ):
            return 500
        if (contract, variable, keys) == (
            "con_pairs",
            "pairs",
            ("5", "reserve1"),
        ):
            return 1000
        if (contract, variable, keys) == (
            "con_dex",
            "zero_fee_signers",
            (provider.address,),
        ):
            return None
        if contract == "con_dex" and variable == "fee_on_transfer_tokens":
            return None
        raise AssertionError(f"unexpected get_state: {contract}.{variable} {keys}")

    provider.get_state = AsyncMock(side_effect=get_state)
    provider.call_contract = AsyncMock(side_effect=call_contract)
    provider.get_allowance = AsyncMock(return_value=0)

    with (
        patch("intentkit.tools.base.IntentKitTool.get_context", return_value=ctx),
        patch(
            "intentkit.tools.xian.base.get_wallet_provider",
            new=AsyncMock(return_value=provider),
        ),
    ):
        with pytest.raises(Exception, match="Allowance to the DEX router is insufficient"):
            await tool._arun(
                side="sell",
                buy_token="con_token",
                sell_token="currency",
                amount="25",
                auto_approve=False,
            )
