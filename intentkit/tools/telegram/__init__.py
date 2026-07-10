"""Telegram tools."""

import logging
from typing import TypedDict

from intentkit.tools.base import ToolsetConfig, ToolState
from intentkit.tools.telegram.base import TelegramBaseTool
from intentkit.tools.telegram.send_message import TelegramSendMessage

_cache: dict[str, TelegramBaseTool] = {}

logger = logging.getLogger(__name__)


class ToolStates(TypedDict):
    send_message: ToolState


class Config(ToolsetConfig):
    """Configuration for Telegram tools."""

    states: ToolStates
    bot_token: str
    default_chat_id: str
    api_base_url: str


async def get_tools(
    config: "Config",
    is_private: bool,
    **_,
) -> list[TelegramBaseTool]:
    available_tools: list[str] = []
    for tool_name, state in config["states"].items():
        if state == "disabled":
            continue
        if state == "public" or (state == "private" and is_private):
            available_tools.append(tool_name)

    result: list[TelegramBaseTool] = []
    for name in available_tools:
        tool = get_telegram_tool(name)
        if tool is not None:
            result.append(tool)
    return result


def get_telegram_tool(name: str) -> TelegramBaseTool | None:
    if name == "send_message":
        if name not in _cache:
            _cache[name] = TelegramSendMessage()
        return _cache[name]
    logger.warning("Unknown Telegram tool: %s", name)
    return None


def available() -> bool:
    return True
