"""MolTrustCheckTool — lets a CrewAI agent check another agent before working with it.

The tool runs only when the agent decides to call it. To enforce a minimum score
on every tool call, use :class:`~moltrust_crewai.MolTrustGuardrail`.

Usage::

    from crewai import Agent
    from moltrust_crewai import MolTrustCheckTool

    Agent(role="Buyer", goal="...", backstory="...", tools=[MolTrustCheckTool()])
"""

from __future__ import annotations

import re
from typing import Any, List, Type

from crewai.tools import BaseTool, EnvVar
from pydantic import BaseModel, Field, PrivateAttr

from .client import TrustClient
from .exceptions import AgentNotRegistered, MolTrustCrewAIError

# The identifiers MolTrust issues. Anything else has no score to look up.
_DID = re.compile(r"did:moltrust:[0-9a-f]{16}")

_YES = "Recommendation: OK to work with this agent."
_NO = "Recommendation: Do not work with this agent."


def _never_cache(_args: Any = None, _result: Any = None) -> bool:
    """CrewAI caches tool results by default; a revocation must show at once."""
    return False


class MolTrustCheckInput(BaseModel):
    """Input of :class:`MolTrustCheckTool`."""

    # Not named "did": the guardrail reads tool_input["did"] and would block the
    # check of a low-rated agent before the tool can explain the result.
    agent_did: str = Field(
        ...,
        description=(
            "Full identifier (DID) of the agent to check, copied unchanged: "
            "did:moltrust: followed by 16 characters from 0-9 and a-f."
        ),
    )


class MolTrustCheckTool(BaseTool):
    """Report an agent's trust score, its revocation and a recommendation in words.

    ``min_score`` is the lowest score (0-100) that gets a positive recommendation.
    Whatever goes wrong, the answer says so and the recommendation is negative.
    """

    name: str = "Check agent trust"
    description: str = (
        "Checks another AI agent in the MolTrust registry before you work with it, "
        "send it data or pay it. Returns its trust score (0-100), whether its "
        "identity was revoked, and a recommendation."
    )
    args_schema: Type[BaseModel] = MolTrustCheckInput
    env_vars: List[EnvVar] = Field(
        default_factory=lambda: [
            EnvVar(
                name="MOLTRUST_API_KEY",
                description="Optional MolTrust API key for higher rate limits",
                required=False,
            )
        ]
    )
    min_score: float = Field(
        default=60,
        ge=0,
        le=100,
        description="Lowest trust score (0-100) that gets a positive recommendation",
    )
    _client: TrustClient = PrivateAttr(default_factory=TrustClient)

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("cache_function", _never_cache)
        super().__init__(**kwargs)

    def _run(self, agent_did: str) -> str:
        if not _DID.fullmatch(agent_did):
            # The rejected text is not repeated: it may come from the other agent.
            return _report(
                "not checked",
                "not checked",
                _NO,
                "The identifier is incomplete or altered. A MolTrust identifier is "
                "did:moltrust: followed by 16 characters from 0-9 and a-f.",
            )

        try:
            answer = self._client.lookup(agent_did)
            score = answer.score
            if score is not None and not 0 <= score <= 100:
                raise ValueError("score out of range")
        except AgentNotRegistered:
            return _report(
                "none",
                "unknown",
                _NO,
                "The MolTrust registry does not accept this identifier.",
            )
        except (MolTrustCrewAIError, TypeError, ValueError):
            return _report(
                "not available",
                "unknown",
                _NO,
                "The MolTrust registry gave no usable answer, so the agent is "
                "unchecked. Try again later.",
            )

        if answer.revoked:
            return _report("none", "yes", _NO, "The identity of this agent was revoked.")
        if score is None:
            return _report(
                "none",
                "no revocation on record",
                _NO,
                "The agent is unknown to MolTrust or its score is withheld, so "
                "there is nothing to base trust on.",
            )

        shown = f"{score:g} of 100 (minimum {self.min_score:g})"
        if score < self.min_score:
            return _report(shown, "no", _NO, "The trust score is below the minimum.")
        return _report(
            shown,
            "no",
            _YES,
            "The score describes past behavior and is no guarantee. This check does "
            "not prove that your counterpart controls this identifier.",
        )


def _report(score: str, revoked: str, recommendation: str, reason: str) -> str:
    return f"Trust score: {score}\nRevoked: {revoked}\n{recommendation} {reason}"
