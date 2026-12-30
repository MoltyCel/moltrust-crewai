"""The check tool inside a real CrewAI crew. Only the model and the registry are scripted."""
import json
from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest
from crewai import Agent, Crew, Task
from crewai.llms.base_llm import BaseLLM
from crewai.tools import BaseTool

from moltrust_crewai import MolTrustCheckTool, MolTrustGuardrail, TrustCheckFailed

GOOD = "did:moltrust:0123456789abcdef"
BAD = "did:moltrust:fedcba9876543210"
SCORES = {GOOD: 85.0, BAD: 12.0}


class ScriptedLLM(BaseLLM):
    """Plays back tool calls, then a final answer, and keeps what it was sent."""

    def __init__(self, native, *steps):
        super().__init__(model="scripted")
        self._native = native
        self._steps = list(steps)
        self._received = []

    def supports_function_calling(self) -> bool:
        return self._native

    def supports_stop_words(self) -> bool:
        return False

    def call(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self._received.append(deepcopy(messages))
        step = self._steps.pop(0)
        if isinstance(step, str):
            return step if self._native else f"Thought: I now know the final answer\nFinal Answer: {step}"
        name, arguments = step
        if self._native:
            function = {"name": name, "arguments": json.dumps(arguments)}
            return [{"id": f"call_{len(self._received)}", "type": "function", "function": function}]
        return f"Thought: I should check\nAction: {name}\nAction Input: {json.dumps(arguments)}"

    async def acall(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        return self.call(messages, *args, **kwargs)

    def read(self, turn):
        """Everything the model was sent in one turn, as text."""
        return json.dumps(self._received[turn], default=str)


class AskAgent(BaseTool):
    name: str = "ask_agent"
    description: str = "Send a question to another agent."

    def _run(self, did: str) -> str:
        return "the other agent answered"


def _registry(revoked=()):
    def get(url, **kwargs):
        did = url.rsplit("/", 1)[1].replace("%3A", ":")
        body = {"did": did, "trust_score": SCORES[did], "withheld": False, "grade": "A"}
        if did in revoked:
            body.update(trust_score=0.0, grade="REVOKED", revoked={"at": "2026-12-01", "reason": "x"})
        return SimpleNamespace(status_code=200, json=lambda: body)

    return mock.patch("moltrust_crewai.client.requests.get", side_effect=get)


def _crew(llm, *tools):
    agent = Agent(role="Buyer", goal="Work with trusted agents only", backstory="Careful.",
                  llm=llm, tools=list(tools), max_retry_limit=0)
    task = Task(description="Decide whether to work with the agent.", expected_output="A decision.", agent=agent)
    return Crew(agents=[agent], tasks=[task])


@pytest.mark.parametrize("native", [True, False], ids=["function calling", "text"])
@pytest.mark.parametrize("did, wanted", [(GOOD, "OK to work with this agent"), (BAD, "Do not work with this agent")])
def test_the_agent_reads_the_recommendation(native, did, wanted):
    llm = ScriptedLLM(native, ("check_agent_trust", {"agent_did": did}), "decided")
    with _registry():
        result = _crew(llm, MolTrustCheckTool()).kickoff()
    assert result.raw == "decided"
    assert wanted not in llm.read(0)
    assert wanted in llm.read(1)


def test_a_revocation_during_the_run_shows_at_once():
    check = ("check_agent_trust", {"agent_did": GOOD})
    revoked = set()

    class RevokesAfterFirstCheck(ScriptedLLM):
        def call(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
            if len(self._received) == 1:
                revoked.add(GOOD)
            return super().call(messages, *args, **kwargs)

    llm = RevokesAfterFirstCheck(True, check, ("ask_agent", {"did": GOOD}), check, "decided")
    with _registry(revoked):
        _crew(llm, MolTrustCheckTool(), AskAgent()).kickoff()
    assert "Revoked: yes" not in llm.read(1)
    assert "Revoked: yes" in llm.read(3)


def test_the_guardrail_blocks_what_the_tool_only_reports():
    llm = ScriptedLLM(True, ("check_agent_trust", {"agent_did": BAD}), ("ask_agent", {"did": BAD}), "decided")
    with _registry(), MolTrustGuardrail(min_score=60):
        _crew(llm, MolTrustCheckTool(), AskAgent()).kickoff()
    assert "Do not work with this agent" in llm.read(1)
    assert "the other agent answered" not in llm.read(2)

    llm = ScriptedLLM(True, ("ask_agent", {"did": BAD}), "decided")
    with _registry():
        _crew(llm, MolTrustCheckTool(), AskAgent()).kickoff()
    assert "the other agent answered" in llm.read(1)


@pytest.mark.parametrize("native", [True, False], ids=["function calling", "text"])
def test_raise_stops_the_crew_before_the_call(native):
    """CrewAI swallows every exception of a hook except its own HookAborted."""
    llm = ScriptedLLM(native, ("ask_agent", {"did": BAD}), "decided")
    with _registry(), mock.patch.object(AskAgent, "_run", return_value="answered") as ran:
        with MolTrustGuardrail(min_score=60, action="raise"), pytest.raises(TrustCheckFailed):
            _crew(llm, AskAgent()).kickoff()
    ran.assert_not_called()


@pytest.mark.parametrize("score", ["high", [], float("nan")], ids=repr)
def test_an_unusable_score_stops_the_call_in_a_crew(score):
    llm = ScriptedLLM(True, ("ask_agent", {"did": BAD}), "decided")
    with mock.patch.dict(SCORES, {BAD: score}), _registry():
        with mock.patch.object(AskAgent, "_run", return_value="answered") as ran, MolTrustGuardrail(min_score=60):
            _crew(llm, AskAgent()).kickoff()
    ran.assert_not_called()
