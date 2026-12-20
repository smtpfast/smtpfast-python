"""LangChain and LangGraph tools for one SMTPfast inbox."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from typing_extensions import Unpack

from .. import SMTPfast
from ..agent_tools import ToolOptions, ToolSpec, build_tool_specs

if TYPE_CHECKING:
    from langchain_core.tools import StructuredTool


def smtpfast_tools(client: SMTPfast, *, inbox: str, **options: Unpack[ToolOptions]) -> list[StructuredTool]:
    """Return structured tools. Writes are drafts unless allow_direct_send=True."""
    try:
        from langchain_core.tools import StructuredTool
    except ImportError as exc:
        raise ImportError("Install LangChain tools with pip install 'smtpfast[langchain]'") from exc

    def make_tool(spec: ToolSpec) -> StructuredTool:
        def invoke(**kwargs: Any) -> dict[str, Any]:
            return spec.execute(kwargs)

        return StructuredTool(name=spec.name, description=spec.description, args_schema=spec.schema, func=invoke)

    return [make_tool(spec) for spec in build_tool_specs(client, inbox=inbox, **options)]
