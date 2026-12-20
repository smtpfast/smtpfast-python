"""CrewAI tools for one SMTPfast inbox."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from typing_extensions import Unpack

from .. import SMTPfast
from ..agent_tools import ToolOptions, ToolSpec, build_tool_specs

if TYPE_CHECKING:
    from crewai.tools import BaseTool


def smtpfast_tools(client: SMTPfast, *, inbox: str, **options: Unpack[ToolOptions]) -> list[BaseTool]:
    """Return CrewAI tools. Writes are drafts unless allow_direct_send=True."""
    try:
        from crewai.tools.base_tool import Tool
        from pydantic import ConfigDict, Field, create_model
    except ImportError as exc:
        raise ImportError("Install CrewAI tools with pip install 'smtpfast[crewai]'") from exc

    def make_tool(spec: ToolSpec) -> BaseTool:
        # CrewAI needs a Pydantic model. Keep the constraints in the shared schema.
        types = {"string": str, "array": list[str], "integer": int, "boolean": bool}
        fields: dict[str, Any] = {}
        for key, prop in spec.schema["properties"].items():
            default = ... if key in spec.schema["required"] else None
            fields[key] = (types[prop["type"]], Field(default, description=prop["description"], json_schema_extra=prop))
        model = create_model(f"{spec.name}_args", __config__=ConfigDict(extra="forbid", strict=True), **fields)

        def invoke(**kwargs: Any) -> str:
            return json.dumps(spec.execute({k: v for k, v in kwargs.items() if v is not None or k in spec.schema["required"]}))

        return Tool(name=spec.name, description=spec.description, args_schema=model, func=invoke, cache_function=lambda *args: False)

    return [make_tool(spec) for spec in build_tool_specs(client, inbox=inbox, **options)]
