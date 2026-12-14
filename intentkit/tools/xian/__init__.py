"""Xian blockchain tools powered by xian-tech-py / xian_py."""

from typing import TypedDict

from intentkit.tools.base import ToolsetConfig, ToolState
from intentkit.tools.xian.approve_tokens import XianApproveTokens
from intentkit.tools.xian.base import XianBaseTool
from intentkit.tools.xian.call_contract import XianCallContract
from intentkit.tools.xian.dex_quote import XianDexQuote
from intentkit.tools.xian.dex_trade import XianDexTrade
from intentkit.tools.xian.get_allowance import XianGetAllowance
from intentkit.tools.xian.get_chain_status import XianGetChainStatus
from intentkit.tools.xian.get_events_for_tx import XianGetEventsForTx
from intentkit.tools.xian.get_token_balance import XianGetTokenBalance
from intentkit.tools.xian.get_transaction import XianGetTransaction
from intentkit.tools.xian.get_wallet_details import XianGetWalletDetails
from intentkit.tools.xian.list_events import XianListEvents
from intentkit.tools.xian.read_contract_state import XianReadContractState
from intentkit.tools.xian.send_contract_transaction import (
    XianSendContractTransaction,
)
from intentkit.tools.xian.transfer_tokens import XianTransferTokens


class ToolStates(TypedDict):
    xian_get_wallet_details: ToolState
    xian_get_token_balance: ToolState
    xian_transfer_tokens: ToolState
    xian_approve_tokens: ToolState
    xian_get_allowance: ToolState
    xian_read_contract_state: ToolState
    xian_call_contract: ToolState
    xian_send_contract_transaction: ToolState
    xian_dex_quote: ToolState
    xian_dex_trade: ToolState
    xian_get_transaction: ToolState
    xian_get_events_for_tx: ToolState
    xian_list_events: ToolState
    xian_get_chain_status: ToolState


class Config(ToolsetConfig):
    """Configuration for Xian tools."""

    states: ToolStates


XIAN_TOOLS: dict[str, XianBaseTool] = {
    "xian_get_wallet_details": XianGetWalletDetails(),
    "xian_get_token_balance": XianGetTokenBalance(),
    "xian_transfer_tokens": XianTransferTokens(),
    "xian_approve_tokens": XianApproveTokens(),
    "xian_get_allowance": XianGetAllowance(),
    "xian_read_contract_state": XianReadContractState(),
    "xian_call_contract": XianCallContract(),
    "xian_send_contract_transaction": XianSendContractTransaction(),
    "xian_dex_quote": XianDexQuote(),
    "xian_dex_trade": XianDexTrade(),
    "xian_get_transaction": XianGetTransaction(),
    "xian_get_events_for_tx": XianGetEventsForTx(),
    "xian_list_events": XianListEvents(),
    "xian_get_chain_status": XianGetChainStatus(),
}


async def get_tools(
    config: Config,
    is_private: bool,
    **_,
) -> list[XianBaseTool]:
    tools: list[XianBaseTool] = []

    for tool_name, state in config["states"].items():
        if state == "disabled":
            continue
        if state == "public" or (state == "private" and is_private):
            tool = XIAN_TOOLS.get(tool_name)
            if tool is not None:
                tools.append(tool)

    return tools


def available() -> bool:
    return True
