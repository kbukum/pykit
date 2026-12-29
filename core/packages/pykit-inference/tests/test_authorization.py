"""Injected deciders gate predictions, including required human approval."""

from __future__ import annotations

import pytest

from pykit_authz import Decision, DecisionRequest, HitlSource
from pykit_inference import InferenceAuthorizationError, PredictRequest
from pykit_inference._runtime import authorize_prediction
from pykit_inference.echo import Echo


class _HitlDecider:
    async def decide(self, request: DecisionRequest) -> Decision:
        return Decision(True, hitl_required=(HitlSource.SKILL_HUMAN_APPROVAL,))


async def test_required_approval_denies_prediction() -> None:
    request = PredictRequest(model_name="m", inputs={})

    with pytest.raises(InferenceAuthorizationError, match="human approval"):
        await authorize_prediction(_HitlDecider(), Echo().descriptor(), request)
