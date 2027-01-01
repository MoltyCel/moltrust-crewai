"""What 0.2.0 promises about answers from the registry."""
import importlib.metadata
import pathlib
import re
from unittest import mock

import pytest

import moltrust_crewai
from moltrust_crewai.client import TrustClient
from moltrust_crewai.exceptions import AgentNotRegistered, MolTrustCrewAIError

DID = "did:moltrust:0123456789abcdef"
OTHER = "did:moltrust:fedcba9876543210"


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _answer(status_code=200, payload=None):
    return mock.patch("moltrust_crewai.client.requests.get", return_value=_Response(status_code, payload))


def test_version_is_the_same_everywhere():
    text = (pathlib.Path(__file__).parent.parent / "pyproject.toml").read_text()
    declared = re.search(r'^version = "(.+)"$', text, re.M).group(1)
    assert moltrust_crewai.__version__ == declared == importlib.metadata.version("moltrust-crewai")


def test_the_wheel_carries_the_license():
    text = (pathlib.Path(__file__).parent.parent / "LICENSE").read_text()
    assert (pathlib.Path(moltrust_crewai.__file__).parent / "LICENSE").read_text() == text


def test_a_score_for_another_did_is_not_used():
    with _answer(payload={"did": OTHER, "trust_score": 90, "withheld": False}):
        with pytest.raises(AgentNotRegistered):
            TrustClient().get_trust_score(DID)


def test_an_answer_without_a_did_is_not_used():
    with _answer(payload={"trust_score": 90, "withheld": False}):
        with pytest.raises(AgentNotRegistered):
            TrustClient().get_trust_score(DID)


def test_an_answer_that_is_not_an_object_is_an_error():
    with _answer(payload=[90]):
        with pytest.raises(MolTrustCrewAIError):
            TrustClient().get_trust_score(DID)


@pytest.mark.parametrize("status", [400, 404, 410, 414, 422])
def test_a_refused_did_is_a_no(status):
    with _answer(status):
        with pytest.raises(AgentNotRegistered):
            TrustClient().get_trust_score(DID)


@pytest.mark.parametrize("status", [401, 403, 408, 429, 500, 503])
def test_an_outage_is_not_a_no(status):
    with _answer(status):
        with pytest.raises(MolTrustCrewAIError) as caught:
            TrustClient().get_trust_score(DID)
    assert not isinstance(caught.value, AgentNotRegistered)


# -- the guardrail on top of it ---------------------------------------------


class _Context:
    tool_name = "ask_agent"
    tool_input = {"did": DID}
    agent = None


def _runs(**options):
    """True if CrewAI would run the tool."""
    return moltrust_crewai.MolTrustGuardrail(**options).before_tool_call(_Context()) is not False


def test_guardrail_blocks_during_an_outage(monkeypatch):
    monkeypatch.delenv("MOLTRUST_FAIL_OPEN", raising=False)
    with _answer(503):
        assert not _runs()


@pytest.mark.parametrize("status", [400, 404])
def test_fail_open_does_not_cover_a_refused_did(status):
    with _answer(status):
        assert not _runs(fail_open=True)


@pytest.mark.parametrize("action", ["warn", "log"])
def test_warn_and_log_never_block(action, monkeypatch):
    monkeypatch.delenv("MOLTRUST_FAIL_OPEN", raising=False)
    with _answer(503):
        assert _runs(action=action)


# -- a score that is no usable number ---------------------------------------

UNUSABLE = [float("nan"), float("inf"), float("-inf"), -1, 100.5, 500, True, False, "NaN", "85", "high", [], {"value": 90}]


@pytest.mark.parametrize("score", UNUSABLE, ids=repr)
def test_an_unusable_score_is_an_error(score):
    with _answer(payload={"did": DID, "trust_score": score}):
        with pytest.raises(MolTrustCrewAIError):
            TrustClient().get_trust_score(DID)


@pytest.mark.parametrize("score", UNUSABLE, ids=repr)
def test_guardrail_blocks_on_an_unusable_score(score, monkeypatch):
    monkeypatch.delenv("MOLTRUST_FAIL_OPEN", raising=False)
    with _answer(payload={"did": DID, "trust_score": score}):
        assert not _runs(min_score=0)


@pytest.mark.parametrize("score", [0, 60, 85.0, 100])
def test_guardrail_allows_every_score_on_the_scale(score):
    with _answer(payload={"did": DID, "trust_score": score}):
        assert _runs(min_score=0)


def test_guardrail_blocks_a_revoked_agent_at_any_minimum():
    with _answer(payload={"did": DID, "trust_score": 90, "grade": "REVOKED"}):
        assert not _runs(min_score=0)


# -- a revocation or refusal is not lost ------------------------------------


@pytest.mark.parametrize("score", UNUSABLE, ids=repr)
def test_a_revocation_counts_whatever_the_score_says(score):
    with _answer(payload={"did": DID, "trust_score": score, "grade": "REVOKED"}):
        assert not _runs(fail_open=True)
        answer = TrustClient().lookup(DID)
    assert answer.revoked and answer.score is None


@pytest.mark.parametrize(
    "refusal",
    [(200, {"did": DID, "trust_score": "invalid", "grade": "REVOKED"}), (404, None)],
    ids=["revoked", "unknown"],
)
def test_an_old_score_does_not_outlive_a_refusal(refusal):
    guard = moltrust_crewai.MolTrustGuardrail(cache_ttl=0, cache_stale_grace=300)
    with _answer(payload={"did": DID, "trust_score": 90}):
        assert guard.before_tool_call(_Context()) is None
    with _answer(503):  # an outage alone: the old score still decides
        assert guard.before_tool_call(_Context()) is None
    with _answer(*refusal):
        assert guard.before_tool_call(_Context()) is False
    with _answer(503):
        assert guard.before_tool_call(_Context()) is False


# -- settings with which the guardrail could not block ----------------------


@pytest.mark.parametrize("minimum", [*UNUSABLE, None], ids=repr)
def test_guardrail_refuses_an_unusable_minimum(minimum):
    with pytest.raises(ValueError):
        moltrust_crewai.MolTrustGuardrail(min_score=minimum)


def test_guardrail_refuses_raise_if_crewai_would_swallow_it(monkeypatch):
    monkeypatch.setattr("moltrust_crewai.guardrail.HookAborted", Exception, raising=False)
    with pytest.raises(MolTrustCrewAIError, match="block"):
        moltrust_crewai.MolTrustGuardrail(action="raise")
    moltrust_crewai.MolTrustGuardrail(action="block")
