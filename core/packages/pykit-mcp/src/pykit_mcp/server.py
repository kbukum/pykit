"""MCP server — expose a pykit ToolRegistry as an MCP server."""

from __future__ import annotations

import inspect
import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from mcp.server import Server, ServerRequestContext
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import principal_components
from mcp.shared.exceptions import MCPError
from mcp.types import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    CallToolRequestParams,
    CallToolResult,
    GetPromptRequestParams,
    GetPromptResult,
    ListPromptsResult,
    ListResourcesResult,
    ListResourceTemplatesResult,
    ListToolsResult,
    PaginatedRequestParams,
    Prompt,
    ReadResourceRequestParams,
    ReadResourceResult,
    Resource,
    ResourceTemplate,
    TextContent,
)
from opentelemetry import trace
from opentelemetry.trace import Tracer

from pykit_ai import JsonValue
from pykit_ai.semconv import GENAI_OPERATION_MCP_REQUEST, GENAI_OPERATION_NAME, GENAI_TOOL_NAME
from pykit_authz import Decider, DecisionRequest
from pykit_mcp.convert import definition_to_mcp_tool, result_to_mcp_result
from pykit_schema import ValidationResult, validate
from pykit_tool.context import Context
from pykit_tool.definition import Definition
from pykit_tool.registry import HumanApprovalDeniedError, Registry, SensitivityDeniedError
from pykit_tool.result import Result
from pykit_tool.sensitivity import HumanApproval, ToolCall
from pykit_tool.tool import ToolInputError

_logger = logging.getLogger(__name__)

JsonObject = dict[str, JsonValue]

ToolAuthorizer = Callable[
    ["ToolAuthorizationRequest"],
    "ToolAuthorizationDecision | bool | Awaitable[ToolAuthorizationDecision | bool]",
]
ToolAuditSink = Callable[["ToolAuditEvent"], "None | Awaitable[None]"]
PromptHandler = Callable[
    [dict[str, str]],
    "GetPromptResult | Awaitable[GetPromptResult]",
]
ResourceHandler = Callable[
    [str],
    "ReadResourceResult | Awaitable[ReadResourceResult]",
]


@dataclass(frozen=True, slots=True)
class ToolAuthorizationRequest:
    """MCP tool invocation authorization input."""

    tool_name: str
    mcp_name: str
    arguments: JsonObject
    principal: str


@dataclass(frozen=True, slots=True)
class ToolAuthorizationDecision:
    """MCP tool authorization decision."""

    allowed: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class ToolAuditEvent:
    """Final MCP tool invocation outcome."""

    tool_name: str
    mcp_name: str
    outcome: str
    reason: str = ""
    error: str = ""
    principal: str = ""


@dataclass(frozen=True, slots=True)
class PromptEntry:
    """Static MCP prompt registration."""

    prompt: Prompt
    handler: PromptHandler


@dataclass(frozen=True, slots=True)
class ResourceEntry:
    """Static MCP resource registration."""

    resource: Resource
    handler: ResourceHandler


@dataclass(frozen=True, slots=True)
class ResourceTemplateEntry:
    """Static MCP resource-template registration."""

    resource_template: ResourceTemplate
    handler: ResourceHandler


def create_server(
    name: str,
    version: str,
    registry: Registry,
    prefix: str = "",
    allowed_tools: Iterable[str] | None = None,
    tool_authorizer: ToolAuthorizer | None = None,
    tool_audit_sink: ToolAuditSink | None = None,
    decider: Decider | None = None,
    max_input_bytes: int = 0,
    max_result_bytes: int = 0,
    prompts: Iterable[PromptEntry] | None = None,
    resources: Iterable[ResourceEntry] | None = None,
    resource_templates: Iterable[ResourceTemplateEntry] | None = None,
    tracer: Tracer | None = None,
    human_approval: HumanApproval | None = None,
) -> Server[Any]:
    """Create an MCP Server backed by a pykit tool registry.

    Each tool in the registry is exposed as an MCP tool. Calls are delegated
    to ``registry.call()`` and results are converted to MCP format.

    The caller identity passed to ``tool_authorizer`` and ``decider`` is the
    authenticated access token's subject (or client id), else ``"anonymous"``.

    Args:
        name: Server name reported during MCP initialization.
        version: Server version reported during MCP initialization.
        registry: The pykit tool registry containing tools to expose.
        prefix: Optional prefix prepended to tool names (e.g. ``"myapp_"``).
        allowed_tools: Registry tool names to expose; an empty list exposes none.
            When ``None``, all registered tools are exposed.
        tool_authorizer: Optional per-call authorization hook.
        tool_audit_sink: Optional sink that records every tool invocation outcome.
        decider: Optional pykit-authz decider for per-invocation enforcement.
        max_input_bytes: Reject calls whose JSON arguments exceed this size.
        max_result_bytes: Reject results whose serialized output exceeds this size.
        prompts: Optional static MCP prompt registrations.
        resources: Optional static MCP resource registrations.
        resource_templates: Optional static MCP resource-template registrations.
        human_approval: Approver for calls whose decider requires human approval.
            Without one, those calls are denied.

    Returns:
        A configured ``mcp.server.Server`` ready to run.
    """
    if max_input_bytes < 0:
        raise ValueError("max_input_bytes must be >= 0")
    if max_result_bytes < 0:
        raise ValueError("max_result_bytes must be >= 0")
    prompt_entries = tuple(prompts or ())
    otel_tracer = tracer or trace.get_tracer("pykit_mcp")
    resource_entries = tuple(resources or ())
    resource_template_entries = tuple(resource_templates or ())
    prompt_map = {entry.prompt.name: entry for entry in prompt_entries}
    resource_map = {str(entry.resource.uri): entry for entry in resource_entries}

    allowed = None if allowed_tools is None else frozenset(allowed_tools)

    def is_allowed(tool_name: str) -> bool:
        return allowed is None or tool_name in allowed

    async def _list_prompts(
        _ctx: ServerRequestContext[Any], _params: PaginatedRequestParams | None
    ) -> ListPromptsResult:
        return ListPromptsResult(prompts=[entry.prompt for entry in prompt_entries])

    async def _get_prompt(_ctx: ServerRequestContext[Any], params: GetPromptRequestParams) -> GetPromptResult:
        entry = prompt_map.get(params.name)
        if entry is None:
            raise MCPError(INVALID_PARAMS, f"prompt not found: {params.name}")
        return await _run_handler("prompt", entry.handler, dict(params.arguments or {}))

    async def _list_resources(
        _ctx: ServerRequestContext[Any], _params: PaginatedRequestParams | None
    ) -> ListResourcesResult:
        return ListResourcesResult(resources=[entry.resource for entry in resource_entries])

    async def _list_resource_templates(
        _ctx: ServerRequestContext[Any], _params: PaginatedRequestParams | None
    ) -> ListResourceTemplatesResult:
        return ListResourceTemplatesResult(
            resource_templates=[entry.resource_template for entry in resource_template_entries]
        )

    async def _read_resource(
        _ctx: ServerRequestContext[Any], params: ReadResourceRequestParams
    ) -> ReadResourceResult:
        uri = str(params.uri)
        if uri in resource_map:
            return await _run_handler("resource", resource_map[uri].handler, uri)
        for entry in resource_template_entries:
            if _resource_template_matches(entry.resource_template.uri_template, uri):
                return await _run_handler("resource", entry.handler, uri)
        raise MCPError(INVALID_PARAMS, f"resource not found: {uri}")

    async def _list_tools(
        _ctx: ServerRequestContext[Any], _params: PaginatedRequestParams | None
    ) -> ListToolsResult:
        return ListToolsResult(
            tools=[definition_to_mcp_tool(d, prefix) for d in registry.list() if is_allowed(d.name)]
        )

    async def _call_tool(_ctx: ServerRequestContext[Any], params: CallToolRequestParams) -> CallToolResult:
        name = params.name
        arguments: JsonObject | None = params.arguments
        with otel_tracer.start_as_current_span("mcp.request") as span:
            # Strip prefix to get the registry tool name.
            tool_name = name
            if prefix and tool_name.startswith(prefix):
                tool_name = tool_name[len(prefix) :]
            span.set_attribute(GENAI_OPERATION_NAME, GENAI_OPERATION_MCP_REQUEST)
            span.set_attribute(GENAI_TOOL_NAME, tool_name)
            span.set_attribute("mcp.method", "tools/call")
            span.set_attribute("mcp.tool_name", name)
            input_data = arguments or {}
            outcome = "success"
            reason = ""
            error = ""
            principal, identity = _caller_identity()
            hitl_required = False

            try:
                if not is_allowed(tool_name):
                    outcome = "denied"
                    reason = "not in allow-list"
                    return CallToolResult(
                        content=[TextContent(type="text", text=f"tool not allowed: {tool_name!r}")],
                        is_error=True,
                    )

                tool = registry.get(tool_name)
                if tool is None:
                    outcome = "not_found"
                    error = f"tool not found: {tool_name!r}"
                    return CallToolResult(
                        content=[TextContent(type="text", text=error)],
                        is_error=True,
                    )

                decision = await _authorize_tool_call(
                    tool_authorizer,
                    ToolAuthorizationRequest(
                        tool_name=tool_name, mcp_name=name, arguments=input_data, principal=principal
                    ),
                )
                if decision.allowed and decider is not None:
                    authz_decision = await decider.decide(
                        DecisionRequest(
                            principal=principal,
                            action="tool:invoke",
                            resource=tool_name,
                            scopes=tuple(tool.definition.envelope.scopes),
                            context={"mcp_name": name, **identity},
                        )
                    )
                    decision = ToolAuthorizationDecision(authz_decision.allowed, authz_decision.reason)
                    hitl_required = bool(authz_decision.hitl_required)
                reason = decision.reason
                if not decision.allowed:
                    outcome = "denied"
                    return CallToolResult(
                        content=[TextContent(type="text", text=_denied_message(decision.reason))],
                        is_error=True,
                    )

                if max_input_bytes > 0 and _json_size_bytes(input_data) > max_input_bytes:
                    outcome = "input_too_large"
                    error = f"input size exceeds {max_input_bytes} bytes"
                    return CallToolResult(
                        content=[
                            TextContent(
                                type="text",
                                text=f"input too large: exceeds {max_input_bytes} bytes",
                            )
                        ],
                        is_error=True,
                    )

                # Validate input.
                validation = tool.validate(input_data)
                if not validation.valid:
                    error_text = "; ".join(str(e) for e in validation.errors)
                    outcome = "validation_error"
                    error = error_text
                    return CallToolResult(
                        content=[TextContent(type="text", text=f"validation error: {error_text}")],
                        is_error=True,
                    )

                if hitl_required and not (
                    human_approval is not None
                    and await human_approval.approve(
                        ToolCall(tool_name, input_data, tool.definition.envelope)
                    )
                ):
                    outcome = "denied"
                    reason = "human approval required"
                    return CallToolResult(
                        content=[TextContent(type="text", text=_denied_message(reason))],
                        is_error=True,
                    )

                ctx = Context()
                limit = max_result_bytes
                if limit > 0:
                    ctx.max_result_size = limit
                try:
                    result = await registry.call(tool_name, ctx, input_data)
                except (SensitivityDeniedError, HumanApprovalDeniedError) as exc:
                    outcome = "denied"
                    reason = str(exc)
                    return CallToolResult(
                        content=[TextContent(type="text", text=_denied_message(reason))],
                        is_error=True,
                    )
                except ToolInputError as exc:
                    outcome = "validation_error"
                    error = str(exc)
                    return CallToolResult(content=[TextContent(type="text", text=error)], is_error=True)
                if result.is_error:
                    outcome = "tool_error"
                    error = result.text()
                else:
                    if limit > 0 and _result_size_bytes(result) > limit:
                        outcome = "result_too_large"
                        error = f"result size exceeds {limit} bytes"
                        return CallToolResult(
                            content=[
                                TextContent(type="text", text=f"result too large: exceeds {limit} bytes")
                            ],
                            is_error=True,
                        )
                    output_validation = _validate_tool_output(tool.definition, result)
                    if not output_validation.valid:
                        error = "; ".join(str(e.message) for e in output_validation.errors)
                        outcome = "output_validation_error"
                        return CallToolResult(
                            content=[TextContent(type="text", text="output validation error")],
                            is_error=True,
                        )
                return result_to_mcp_result(result)
            except Exception as exc:
                # MCP reports tool failures in the result so the model can react. Exception
                # text may carry secrets, so it goes to the logs and audit sink only.
                outcome = "tool_error"
                error = str(exc)
                _logger.exception("tool %r failed", tool_name)
                return CallToolResult(
                    content=[TextContent(type="text", text=f"tool {tool_name!r} failed")],
                    is_error=True,
                )
            finally:
                event = ToolAuditEvent(
                    tool_name=tool_name,
                    mcp_name=name,
                    outcome=outcome,
                    reason=reason,
                    error=error,
                    principal=principal,
                )
                try:
                    await _audit_tool_call(tool_audit_sink, event)
                except Exception:
                    _logger.exception("tool audit sink failed for %r", tool_name)
                    raise MCPError(INTERNAL_ERROR, "internal error") from None

    has_resources = bool(resource_entries or resource_template_entries)
    return Server(
        name,
        version=version,
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
        on_list_prompts=_list_prompts if prompt_entries else None,
        on_get_prompt=_get_prompt if prompt_entries else None,
        on_list_resources=_list_resources if resource_entries else None,
        on_list_resource_templates=_list_resource_templates if resource_template_entries else None,
        on_read_resource=_read_resource if has_resources else None,
    )


def _caller_identity() -> tuple[str, dict[str, object]]:
    """Identify the caller from the request's authenticated access token."""
    token = get_access_token()
    if token is None:
        return "anonymous", {}
    client_id, issuer, subject = principal_components(token)
    return subject or client_id, {"client_id": client_id, "issuer": issuer}


async def _authorize_tool_call(
    authorizer: ToolAuthorizer | None,
    request: ToolAuthorizationRequest,
) -> ToolAuthorizationDecision:
    if authorizer is None:
        return ToolAuthorizationDecision(allowed=True, reason="no_authorizer")
    result = authorizer(request)
    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, ToolAuthorizationDecision):
        return result
    return ToolAuthorizationDecision(allowed=bool(result))


async def _audit_tool_call(sink: ToolAuditSink | None, event: ToolAuditEvent) -> None:
    if sink is None:
        return
    result = sink(event)
    if inspect.isawaitable(result):
        await result


def _denied_message(reason: str) -> str:
    if not reason:
        return "tool call denied"
    return f"tool call denied: {reason}"


def _effective_result_limit(server_limit: int, tool_limit: int) -> int:
    if server_limit > 0 and tool_limit > 0:
        return min(server_limit, tool_limit)
    if server_limit > 0:
        return server_limit
    return tool_limit


def _json_size_bytes(value: object) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def _result_size_bytes(result: Result) -> int:
    if result.output is not None:
        return _json_size_bytes(result.output)
    return len(result.text().encode())


def _validate_tool_output(definition: Definition, result: Result) -> ValidationResult:
    if definition.output_schema is None or result.is_error:
        return ValidationResult(valid=True)
    candidate: object = result.output if result.output is not None else result.text()
    return validate(definition.output_schema, candidate)


async def _await_if_needed[T](value: T | Awaitable[T]) -> T:
    if inspect.isawaitable(value):
        return await value
    return value


async def _run_handler[A, T](kind: str, handler: Callable[[A], T | Awaitable[T]], argument: A) -> T:
    """Run an application handler, keeping its exception text off the wire."""
    try:
        return await _await_if_needed(handler(argument))
    except MCPError:
        raise
    except Exception as exc:
        _logger.exception("%s handler failed", kind)
        raise MCPError(INTERNAL_ERROR, f"{kind} handler failed") from exc


def _resource_template_matches(template: str, uri: str) -> bool:
    literals = _template_literals(template)
    if not literals:
        return template == uri
    if not uri.startswith(literals[0]):
        return False
    index = len(literals[0])
    for literal in literals[1:]:
        if literal == "":
            continue
        next_index = uri.find(literal, index)
        if next_index == -1:
            return False
        index = next_index + len(literal)
    if template and not template.endswith("}") and literals[-1] != "":
        return uri.endswith(literals[-1])
    return True


def _template_literals(template: str) -> list[str]:
    literals: list[str] = []
    current: list[str] = []
    depth = 0
    for char in template:
        if char == "{":
            if depth == 0:
                literals.append("".join(current))
                current = []
            depth += 1
            continue
        if char == "}":
            if depth > 0:
                depth -= 1
                if depth == 0:
                    continue
            current.append(char)
            continue
        if depth == 0:
            current.append(char)
    literals.append("".join(current))
    return literals
