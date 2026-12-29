"""RBAC + ABAC authorization engine with default-deny semantics."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from pykit_authz.errors import PermissionDeniedError
from pykit_authz.matcher import match_any
from pykit_errors import AppError

AttributeValue = str | int | float | bool
Attributes = Mapping[str, AttributeValue]
AttributeSource = Literal["subject", "resource"]
ConditionOperator = Literal["equals", "not_equals", "one_of"]
_SOURCES = ("subject", "resource")
_OPERATORS = ("equals", "not_equals", "one_of")


@dataclass(frozen=True, slots=True)
class Subject:
    """Authenticated subject."""

    subject_id: str
    roles: tuple[str, ...] = ()
    attributes: dict[str, AttributeValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Resource:
    """Authorization target."""

    resource_type: str
    resource_id: str = ""
    attributes: dict[str, AttributeValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """Authorization request."""

    subject: Subject
    action: str
    resource: Resource

    @property
    def permission(self) -> str:
        """Return the canonical ``resource:action`` permission."""

        return f"{self.resource.resource_type}:{self.action}"


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    """Authorization decision."""

    allowed: bool
    reason: str
    matched_policies: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Condition:
    """Structured ABAC condition matching a canonical attribute shape.

    Reads an attribute from *source* at *key* and applies *operator* against
    *values*.  Optionally compares against another attribute via *compare_source*
    and *compare_key* (``equals`` / ``not_equals``) instead of literal *values*.

    A condition on a missing attribute is indeterminate: it never satisfies an
    allow rule and never exempts a request from a deny rule.

    Raises:
        AppError: If the source, operator or operands are malformed.
    """

    source: AttributeSource
    key: str
    operator: ConditionOperator = "equals"
    values: tuple[AttributeValue, ...] = ()
    compare_source: AttributeSource | None = None
    compare_key: str | None = None

    def __post_init__(self) -> None:
        if self.source not in _SOURCES or self.compare_source not in (None, *_SOURCES):
            raise AppError.invalid_input("source", f"attribute source must be one of {_SOURCES}")
        if self.operator not in _OPERATORS:
            raise AppError.invalid_input("operator", f"operator must be one of {_OPERATORS}")
        if not self.key or self.compare_key == "":
            raise AppError.invalid_input("key", "attribute keys must be non-empty")
        if (self.compare_source is None) != (self.compare_key is None):
            raise AppError.invalid_input("compare_key", "compare_source and compare_key go together")
        if self.compare_source is not None:
            if self.values or self.operator == "one_of":
                raise AppError.invalid_input("values", "attribute comparison takes no literal values")
        elif not self.values or (self.operator != "one_of" and len(self.values) != 1):
            raise AppError.invalid_input("values", f"{self.operator} has the wrong number of values")

    def matches(self, request: AuthorizationRequest) -> bool:
        """Return ``True`` when the condition is satisfied by *request*."""

        return self._evaluate(request) is True

    def _evaluate(self, request: AuthorizationRequest) -> bool | None:
        actual = _attribute_value(request, self.source, self.key)
        if actual is None:
            return None

        if self.compare_source is not None and self.compare_key is not None:
            other = _attribute_value(request, self.compare_source, self.compare_key)
            if other is None:
                return None
            expected: tuple[AttributeValue, ...] = (other,)
        else:
            expected = self.values

        if self.operator == "not_equals":
            return actual != expected[0]
        return actual in expected


def _attribute_value(
    request: AuthorizationRequest, source: AttributeSource, key: str
) -> AttributeValue | None:
    if source == "subject":
        if key == "id":
            return request.subject.subject_id or None
        return request.subject.attributes.get(key)
    if key == "id":
        return request.resource.resource_id or None
    if key == "type":
        return request.resource.resource_type or None
    return request.resource.attributes.get(key)


@dataclass(frozen=True, slots=True)
class RoleBinding:
    """RBAC role definition with optional inheritance."""

    name: str
    permissions: tuple[str, ...]
    inherits: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ABACRule:
    """ABAC rule.

    Attribute matching is specified via *subject_attributes* / *resource_attributes*
    convenience dicts (equality only) or via the *conditions* tuple for full typed
    operator support (equals / not_equals / one_of) and cross-field comparisons.
    Both are evaluated; all must match.

    Deny rules fail closed: a missing attribute counts as matching, so callers
    must supply every attribute their deny rules read.

    Raises:
        AppError: If the effect is unknown or *actions* or *resources* is empty.
    """

    name: str
    effect: Literal["allow", "deny"] = "allow"
    actions: tuple[str, ...] = ("*",)
    resources: tuple[str, ...] = ("*",)
    subject_attributes: dict[str, AttributeValue] = field(default_factory=dict)
    resource_attributes: dict[str, AttributeValue] = field(default_factory=dict)
    conditions: tuple[Condition, ...] = ()

    def __post_init__(self) -> None:
        if self.effect not in ("allow", "deny"):
            raise AppError.invalid_input("effect", "effect must be 'allow' or 'deny'")
        if not self.actions or not self.resources:
            raise AppError.invalid_input("actions", "actions and resources must not be empty")

    def matches(self, request: AuthorizationRequest) -> bool:
        """Return ``True`` when this rule applies to *request*."""

        if not match_any(list(self.actions), request.action):
            return False
        if not match_any(list(self.resources), request.resource.resource_type):
            return False
        outcomes = [
            *_attribute_outcomes(self.subject_attributes, request.subject.attributes),
            *_attribute_outcomes(self.resource_attributes, request.resource.attributes),
            *(cond._evaluate(request) for cond in self.conditions),
        ]
        if self.effect == "deny":
            return all(outcome is not False for outcome in outcomes)
        return all(outcome is True for outcome in outcomes)


def _attribute_outcomes(expected: Attributes, actual: Attributes) -> list[bool | None]:
    return [actual[key] == value if key in actual else None for key, value in expected.items()]


@runtime_checkable
class Checker(Protocol):
    """Authorization checker protocol."""

    def authorize(self, request: AuthorizationRequest) -> AuthorizationDecision:
        """Return an :class:`AuthorizationDecision` for *request*."""

    def check(self, request: AuthorizationRequest) -> bool:
        """Return ``True`` if *request* is allowed, ``False`` otherwise."""


class CheckerFunc:
    """Adapt a callable into a :class:`Checker`."""

    def __init__(self, fn: Callable[[AuthorizationRequest], AuthorizationDecision | bool]) -> None:
        self._fn = fn

    def authorize(self, request: AuthorizationRequest) -> AuthorizationDecision:
        result = self._fn(request)
        if isinstance(result, AuthorizationDecision):
            return result
        reason = "callable_allow" if result else "callable_deny"
        return AuthorizationDecision(allowed=result, reason=reason)

    def check(self, request: AuthorizationRequest) -> bool:
        return self.authorize(request).allowed


class AuthorizationEngine:
    """Canonical RBAC + ABAC authorizer with default-deny semantics."""

    def __init__(
        self,
        roles: Sequence[RoleBinding] = (),
        rules: Sequence[ABACRule] = (),
    ) -> None:
        self._roles = {role.name: role for role in roles}
        self._rules = tuple(rules)

    def authorize(self, request: AuthorizationRequest) -> AuthorizationDecision:
        """Authorize *request*."""

        deny_matches = tuple(
            rule.name for rule in self._rules if rule.effect == "deny" and rule.matches(request)
        )
        if deny_matches:
            return AuthorizationDecision(False, "explicit_deny", deny_matches)

        allow_matches: list[str] = []

        # RBAC role grants checked before ABAC allow policies (canonical cross-kit order).
        for role_name in self._expand_roles(request.subject.roles):
            role = self._roles.get(role_name)
            if role and match_any(list(role.permissions), request.permission):
                allow_matches.append(f"rbac:{role.name}")

        for rule in self._rules:
            if rule.effect == "allow" and rule.matches(request):
                allow_matches.append(rule.name)

        if allow_matches:
            return AuthorizationDecision(True, "allow", tuple(allow_matches))
        return AuthorizationDecision(False, "default_deny")

    def check(self, request: AuthorizationRequest) -> bool:
        """Return ``True`` when *request* is allowed."""

        return self.authorize(request).allowed

    def require(self, request: AuthorizationRequest) -> None:
        """Raise when *request* is not allowed."""

        decision = self.authorize(request)
        if not decision.allowed:
            raise PermissionDeniedError(request.subject.subject_id, request.permission, decision.reason)

    def _expand_roles(self, roles: Sequence[str]) -> tuple[str, ...]:
        resolved: list[str] = []
        seen: set[str] = set()

        def visit(role_name: str) -> None:
            if role_name in seen:
                return
            seen.add(role_name)
            role = self._roles.get(role_name)
            if role is None:
                resolved.append(role_name)
                return
            for parent in role.inherits:
                visit(parent)
            resolved.append(role_name)

        for role_name in roles:
            visit(role_name)
        return tuple(resolved)
