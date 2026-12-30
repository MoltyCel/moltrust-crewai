"""moltrust-crewai — trust verification middleware for CrewAI.

Add MolTrust trust checks to any CrewAI crew via CrewAI's hook system::

    from moltrust_crewai import MolTrustGuardrail

    MolTrustGuardrail(min_score=60).install()

or give an agent a tool to check others with::

    from moltrust_crewai import MolTrustCheckTool

    Agent(..., tools=[MolTrustCheckTool()])
"""

__version__ = "0.3.0"

from .guardrail import MolTrustGuardrail
from .tool import MolTrustCheckTool
from .exceptions import (
    MolTrustCrewAIError,
    AgentNotRegistered,
    TrustCheckFailed,
)

__all__ = [
    "MolTrustGuardrail",
    "MolTrustCheckTool",
    "MolTrustCrewAIError",
    "AgentNotRegistered",
    "TrustCheckFailed",
    "__version__",
]
