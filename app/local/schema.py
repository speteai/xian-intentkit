"""Local schema module — re-exports common schema helpers."""

from app.common.schema import schema_router
from app.common.schema import simplify_tool_schema as _simplify_skill_schema

__all__ = ["schema_router", "_simplify_skill_schema"]
