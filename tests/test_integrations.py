import asyncio
import json
import sys

import pytest
from conftest import make, ok
from jsonschema import Draft202012Validator

from smtpfast.agent_tools import build_tool_specs
from smtpfast.integrations import crewai, langchain, openai_agents

NEW = {"to": ["bob@example.org"], "subject": "Hello", "text": "Hi Bob"}
DEFAULT = ["create_draft", "list_inbox_threads", "get_thread", "reply_to_thread"]


@pytest.mark.parametrize(
    "adapter,module,extra",
    [
        (openai_agents, "agents", "openai-agents"),
        (langchain, "langchain_core.tools", "langchain"),
        (crewai, "crewai.tools.base_tool", "crewai"),
    ],
)
def test_optional_imports(monkeypatch, adapter, module, extra):
    client, rec = make()
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ImportError) as err:
        adapter.smtpfast_tools(client, inbox="in_1")
    assert f"smtpfast[{extra}]" in str(err.value)
    assert rec.calls == []


def test_openai_agents_strict_tools():
    agents = pytest.importorskip("agents")
    client, rec = make([ok({"id": "dr_1"})])
    tools = openai_agents.smtpfast_tools(client, inbox="in_1")
    assert [t.name for t in tools] == DEFAULT
    for tool in tools:
        assert isinstance(tool, agents.FunctionTool) and tool.strict_json_schema
        schema = tool.params_json_schema
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
    args = {**NEW, "cc": None, "bcc": None, "html": None}
    Draft202012Validator(tools[0].params_json_schema).validate(args)
    result = asyncio.run(tools[0].on_invoke_tool(None, json.dumps(args)))
    assert json.loads(result)["draft_id"] == "dr_1"
    assert rec.body() == args


def test_openai_agents_refusal():
    pytest.importorskip("agents")
    client, rec = make([ok({"error": "Denied", "code": "recipient_not_allowed", "recipients": NEW["to"]}, 403)])
    (send,) = openai_agents.smtpfast_tools(client, inbox="in_1", tools=["send_email"], allow_direct_send=True, from_="a@example.org")
    result = asyncio.run(send.on_invoke_tool(None, json.dumps({**NEW, "cc": None, "bcc": None, "html": None})))
    assert json.loads(result)["error"]["recipients"] == NEW["to"]
    assert rec.body() == {**NEW, "from": "a@example.org"}


def test_langchain_tools():
    lc = pytest.importorskip("langchain_core.tools")
    client, rec = make([ok({"id": "dr_1"}), ok({"data": []})])
    tools = langchain.smtpfast_tools(client, inbox="in_1")
    assert [t.name for t in tools] == DEFAULT
    for tool, spec in zip(tools, build_tool_specs(client, inbox="in_1"), strict=True):
        assert isinstance(tool, lc.StructuredTool)
        assert tool.description == spec.description and tool.args_schema == spec.schema
    assert tools[0].invoke(NEW)["draft_id"] == "dr_1"
    assert rec.calls[0].url.path.endswith("/in_1/drafts")
    assert asyncio.run(tools[1].ainvoke({"unread_only": True}))["threads"] == []
    assert rec.calls[1].url.params["query"] == "is:unread"


def test_langchain_thread_reply_as_tool_call():
    pytest.importorskip("langchain_core.tools")
    client, rec = make([ok({"subject": "Hello"}), ok({"id": "em_1", "from": "bob@example.org"}), ok({"id": "dr_1"})])
    (reply,) = langchain.smtpfast_tools(client, inbox="in_1", tools=["send_email", "reply_to_thread"])
    args = {"thread_id": "th_1", "email_id": "em_1", "text": "Hi Bob"}
    message = reply.invoke({"type": "tool_call", "name": reply.name, "id": "call_1", "args": args})
    assert message.tool_call_id == "call_1"
    assert json.loads(message.content)["status"] == "draft"
    assert rec.calls[-1].url.path.endswith("/in_1/drafts")


def test_crewai_tools():
    crew = pytest.importorskip("crewai.tools")
    client, rec = make([ok({"id": "dr_1"}), ok({"data": []})])
    tools = crewai.smtpfast_tools(client, inbox="in_1")
    assert [t.name for t in tools] == DEFAULT
    assert all(isinstance(t, crew.BaseTool) for t in tools)
    schema = tools[0].args_schema.model_json_schema()
    assert schema["required"] == ["to", "subject", "text"]
    assert schema["properties"]["to"]["maxItems"] == 50
    assert json.loads(tools[0].run(**NEW))["draft_id"] == "dr_1"
    assert rec.calls[0].url.path.endswith("/in_1/drafts")
    assert json.loads(tools[1].run())["threads"] == []
