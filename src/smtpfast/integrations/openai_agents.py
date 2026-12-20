"""OpenAI Agents SDK function tools for one SMTPfast inbox."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from typing_extensions import Unpack

from .. import SMTPfast
from ..agent_tools import ToolOptions, ToolSpec, build_tool_specs

if TYPE_CHECKING:
    from agents import FunctionTool


def smtpfast_tools(client: SMTPfast, *, inbox: str, **options: Unpack[ToolOptions]) -> list[FunctionTool]:
    """Return strict function tools. Writes are drafts unless allow_direct_send=True."""
    try:
        from agents import FunctionTool
    except ImportError as exc:
        raise ImportError("Install the OpenAI Agents SDK with pip install 'smtpfast[openai-agents]'") from exc

    def make_tool(spec: ToolSpec) -> FunctionTool:
        # Strict mode requires every property. Null represents an omitted optional input.
        properties = spec.schema["properties"].copy()
        optional = properties.keys() - set(spec.schema["required"])
        for key in optional:
            properties[key] = {"anyOf": [properties[key], {"type": "null"}]}
        schema = {**spec.schema, "properties": properties, "required": list(properties)}

        async def invoke(context: Any, raw: str) -> str:
            args = json.loads(raw)
            if isinstance(args, dict):
                args = {k: v for k, v in args.items() if v is not None or k not in optional}
            return json.dumps(await asyncio.to_thread(spec.execute, args))

        return FunctionTool(
            name=spec.name, description=spec.description, params_json_schema=schema, on_invoke_tool=invoke, strict_json_schema=True
        )

    return [make_tool(spec) for spec in build_tool_specs(client, inbox=inbox, **options)]
