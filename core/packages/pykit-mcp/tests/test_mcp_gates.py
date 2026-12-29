"""MCP server gates: human approval, caller identity, allow-lists and remote safety defaults."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from mcp import Client
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.types import CallToolResult, Tool, ToolAnnotations

from pykit_authz import Decision, DecisionRequest, HitlSource
from pykit_mcp import ToolAuthorizationRequest, create_server, mcp_tool_to_definition
from pykit_tool import Context, HumanApproval, Registry, Safety, ToolCall, tool

executed: list[str] = []


@tool(description="Delete a record")
async def delete(ctx: Context, key: str) -> str:
    executed.append(key)
    return "deleted"


def _registry() -> Registry:
    registry = Registry()
    registry.register(delete.as_callable())
    executed.clear()
    return registry


class _HitlDecider:
    def __init__(self) -> None:
        self.requests: list[DecisionRequest] = []

    async def decide(self, request: DecisionRequest) -> Decision:
        self.requests.append(request)
        return Decision(True, hitl_required=(HitlSource.SKILL_HUMAN_APPROVAL,))


class _Approver:
    def __init__(self, approved: bool) -> None:
        self.approved = approved
        self.calls: list[ToolCall] = []

    async def approve(self, call: ToolCall) -> bool:
        self.calls.append(call)
        return self.approved


@contextmanager
def _authenticated(token: AccessToken) -> Iterator[None]:
    reset = auth_context_var.set(AuthenticatedUser(token))
    try:
        yield
    finally:
        auth_context_var.reset(reset)


async def _call(server: object) -> CallToolResult:
    async with Client(server) as client:  # type: ignore[arg-type]
        return await client.session.call_tool("delete", {"key": "k"})


@pytest.mark.parametrize("approver", [None, _Approver(False)])
async def test_required_approval_denies_without_an_approving_human(approver: HumanApproval | None) -> None:
    server = create_server("t", "1", _registry(), decider=_HitlDecider(), human_approval=approver)

    result = await _call(server)

    assert result.is_error
    assert "human approval" in result.content[0].text  # type: ignore[union-attr]
    assert executed == []


async def test_required_approval_runs_once_approved() -> None:
    approver = _Approver(True)
    server = create_server("t", "1", _registry(), decider=_HitlDecider(), human_approval=approver)

    result = await _call(server)

    assert not result.is_error
    assert executed == ["k"]
    assert [call.arguments for call in approver.calls] == [{"key": "k"}]


async def test_decider_and_authorizer_receive_the_authenticated_principal() -> None:
    decider = _HitlDecider()
    seen: list[ToolAuthorizationRequest] = []

    def authorize(request: ToolAuthorizationRequest) -> bool:
        seen.append(request)
        return True

    server = create_server("t", "1", _registry(), decider=decider, tool_authorizer=authorize)
    token = AccessToken(token="t", client_id="cli", scopes=[], subject="alice", claims={"iss": "idp"})

    with _authenticated(token):
        await _call(server)
    await _call(server)

    assert [r.principal for r in decider.requests] == ["alice", "anonymous"]
    assert decider.requests[0].context["client_id"] == "cli"
    assert decider.requests[0].context["issuer"] == "idp"
    assert [r.principal for r in seen] == ["alice", "anonymous"]


async def test_empty_allow_list_exposes_nothing() -> None:
    server = create_server("t", "1", _registry(), allowed_tools=[])

    async with Client(server) as client:
        listed = await client.session.list_tools()
        result = await client.session.call_tool("delete", {"key": "k"})

    assert listed.tools == []
    assert result.is_error
    assert executed == []


@pytest.mark.parametrize(
    ("annotations", "safety"),
    [
        (None, Safety.DESTRUCTIVE),
        (ToolAnnotations(), Safety.DESTRUCTIVE),
        (ToolAnnotations(destructive_hint=False), Safety.MUTATING),
        (ToolAnnotations(read_only_hint=True), Safety.READ_ONLY),
    ],
)
def test_remote_safety_follows_mcp_defaults(annotations: ToolAnnotations | None, safety: Safety) -> None:
    remote = Tool(name="x", input_schema={"type": "object"}, annotations=annotations)

    assert mcp_tool_to_definition(remote).envelope.safety is safety
