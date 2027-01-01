# moltrust-crewai: keep your crew away from untrusted agents

Install one guardrail and a CrewAI tool call is skipped when the agent behind it has a trust score that is too low or unknown.

```bash
pip install moltrust-crewai
```

```python
from types import SimpleNamespace
from moltrust_crewai import MolTrustGuardrail

guard = MolTrustGuardrail(min_score=60)

# CrewAI makes this call for you; here it is made by hand so you see the block.
call = SimpleNamespace(tool_name="ask_agent", tool_input={"did": "did:moltrust:0000000000000000"}, agent=None)
print("tool allowed:", guard.before_tool_call(call) is not False)
```

In your crew: `MolTrustGuardrail(min_score=60).install()` before `crew.kickoff()`. Calls with no DID pass (`pass_without_did=False` blocks them). From 0.2.0 on, a call is also blocked when the registry cannot be reached.

## Let an agent check another agent

`MolTrustCheckTool` takes the identifier of an agent and answers with its trust score, whether its identity was revoked, and a recommendation.

```python
from moltrust_crewai import MolTrustCheckTool

print(MolTrustCheckTool(min_score=60).run(agent_did="did:moltrust:d34ed796a4dc4698"))
```

```
Trust score: 85 of 100 (minimum 60)
Revoked: no
Recommendation: OK to work with this agent. The score describes past behavior and is no guarantee. This check does not prove that your counterpart controls this identifier.
```

In your crew: `Agent(..., tools=[MolTrustCheckTool()])`. The answer is `Do not work with this agent` when the score is too low, missing or withheld, when the identity was revoked, when the identifier does not have the expected form, and when the registry cannot be reached. The reason follows in the same line.

The guardrail checks every tool call it can match to an identifier, while the tool checks only when the agent decides to call it. To block calls, install the guardrail.

## Usage Tiers

**Tier 1 — No account required**

```python
pip install moltrust-crewai

guard = MolTrustGuardrail(min_score=60)
guard.install()
# Reads trust scores without an API key. Rate-limited.
```

**Tier 2 — Free account**

```python
guard = MolTrustGuardrail(min_score=60, api_key="mt_...")
# Higher rate limits + interaction feedback (score improvement over time)
```

The API key (arg or `MOLTRUST_API_KEY` env) is sent as the `X-API-Key` header
only when present.

> **Note on the API:** CrewAI 1.x wires middleware through its **hook system**
> (`crewai.hooks`), not a `Crew(callbacks=[...])` argument. `install()`
> registers the `before_tool_call` / `before_llm_call` hooks for you. Call
> `guard.uninstall()` (or use it as a context manager) to remove them.

### Options

```python
MolTrustGuardrail(
    min_score=60,          # min trust score, 0-100 scale (see below)
    action="block",        # "block" | "warn" | "log" | "raise"
    agent_did_map={         # map a CrewAI agent role → its MolTrust DID
        "Researcher": "did:moltrust:0123456789abcdef",
    },
    did_key="did",         # or read the DID from tool_input["did"]
    pass_without_did=True,  # allow calls with no resolvable DID
    fail_open=False,        # True: allow calls when the lookup fails
    cache_ttl=60,           # seconds a score is reused without a new lookup
    cache_stale_grace=300,  # seconds a score may still decide in an outage
)
```

## What it does

Before every tool call, `MolTrustGuardrail` resolves the calling agent's
MolTrust DID (via `agent_did_map` or a `did` in the tool input) and reads its
trust score from `GET /skill/trust-score/{did}`. If the calling agent is in
`agent_did_map`, its own DID decides, and a `did` in the tool input is not
checked. `min_score` is on the
**MolTrust trust score scale (0–100, behavioral trust)** — **not** the 0–5
reputation/rating scale. The CrewAI hook contract is simple: the hook returns
`False` to block the tool call, or `None`/`True` to allow it.

You can check the on-chain solvency component of a trust score yourself:

```
https://api.moltrust.ch/credits/solvency/{did}
```

## Difference from Microsoft AGT

[Microsoft's Agent Governance Toolkit](https://github.com/microsoft/agent-governance-toolkit)
enforces **policies** — *what an agent may do* (scope, sandboxing, zero-trust
identity). MolTrust verifies **behavioral trust** — *is this agent trustworthy,
based on verifiable history*. They are **complementary, not competing**: use AGT
to bound authority, use MolTrust to decide who has earned it.

## Honest limitations

- CrewAI agents have no MolTrust DID by default — you map them explicitly via
  `agent_did_map`, or carry a `did` in the tool input. There is no magic
  auto-binding yet.
- `min_score` is on the **0–100 MolTrust trust score** (`trust_score` from
  `/skill/trust-score/{did}`), the phase-2 behavioral score — not the 0–5
  reputation/rating average.
- A **withheld** score (registered agent with too few endorsements → API
  returns `trust_score: null, withheld: true`) is treated like an unregistered
  agent: fail-closed in `block` and `raise`, also with `fail_open=True`, and
  fail-open in `warn`/`log`.
- If the registry cannot be reached, a score up to `cache_stale_grace` seconds
  old still decides. Without one, `action="block"` **blocks the call** and
  so does `raise`, with a `TrustCheckFailed` for CrewAI; `warn` and `log` report
  it and let it through. `fail_open=True`, or `MOLTRUST_FAIL_OPEN=1` in the environment,
  allows calls during an outage.
- With `block` and `raise`, the call is also blocked when the registry does not
  know the DID, refuses it or reports it as revoked. `warn` and `log` never block,
  not even for a revoked agent. If an outage follows, the guardrail remembers the
  refusal for `cache_stale_grace` seconds. While the registry answers, a revocation reaches the
  guardrail within `cache_ttl` seconds. During an outage it can take up to
  `cache_stale_grace` seconds, and with `fail_open=True` as long as the outage lasts.
- `before_llm_call` is a no-op placeholder (a hook point for injecting trust
  context into prompts); extend it as needed.

## License

MIT © CryptoKRI GmbH — see [LICENSE](LICENSE).
