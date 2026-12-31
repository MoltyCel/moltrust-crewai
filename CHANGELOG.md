# Changelog

## 0.3.0

### Added

- `MolTrustCheckTool`, a CrewAI tool with which an agent checks another agent. It
  takes the full DID and answers with the trust score, the revocation and a
  recommendation. A missing or withheld score, an outage, a DID that does not
  have the expected form and an answer for another DID never lead to a positive
  recommendation.

### Fixed

- `MolTrustGuardrail(action="raise")` blocks the tool call. CrewAI swallowed
  `TrustCheckFailed` and ran the call. The exception now derives from CrewAI's
  `HookAborted`: CrewAI skips the call and the crew goes on, as with
  `action="block"`. If your CrewAI version has no `HookAborted`, the guardrail
  refuses `action="raise"` when you create it. Use `action="block"` there.
- A score that is not a number from 0 to 100 counts as a failed lookup. Before,
  the guardrail let the call through.
- The guardrail treats a revoked agent as one without a score, also with
  `min_score=0`.
- Once the registry has refused a DID, an older score no longer decides in a
  later outage. The refusal is kept for `cache_ttl` seconds, like a score.
- `MolTrustGuardrail` raises a `ValueError` if `min_score` is not a number from 0
  to 100.

### Changed

- The source moved to `src/moltrust_crewai`. Imports stay the same.
  `import moltrust_crewai` now imports CrewAI as well.

## 0.2.0

### Changed — behaviour, not API (read before upgrading)

**A failed trust lookup now denies instead of allowing.**

Until 0.1.x, a registry or transport error let the call through. A gate that
opens when the registry is unreachable does not gate anything, so the default is
now to deny.

No call site has to be touched. `action="warn"` and `"log"` still let every call
through. What changes is what happens during an outage: previously every agent
passed, now every agent is refused unless one of the two release valves applies.

**A score counts only for the DID that was asked for.** The DID is encoded in the
request, and an answer that names a different DID is refused. So is a DID the
registry rejects as malformed. `fail_open` does not apply to either.

**Two release valves.**

1. A short cache. A successful lookup is reused for `cache_ttl` seconds
   (default 60) with no network call. If a live lookup then fails, a score up
   to `cache_stale_grace` seconds old (default 300) is still used and the
   decision is made on it. The log then says "using cached score". A registry
   blip of a few minutes therefore changes nothing for agents that were seen
   recently.

2. Per-integration opt-out:

   ```python
   MolTrustGuardrail(..., fail_open=True)
   ```

   or, without a code change, `MOLTRUST_FAIL_OPEN=1` in the environment. The
   explicit argument wins over the environment variable.

### Migration

- Upgrading and doing nothing gets you fail-closed. Decide whether that is what
  you want **before** deploying: during a MolTrust outage your agents stop
  rather than continue.
- If continuity matters more than enforcement for your integration, set
  `fail_open=True` at construction and keep it in code review rather than in
  the environment.
- The cache is per process. A fleet that restarts often gets less benefit from
  it; raise `cache_stale_grace` if that matters.
- Authoritative negatives are unchanged: unregistered agents and scores below
  the threshold blocked before and block now, and `fail_open` does not affect
  them.

## 0.1.x

Initial releases. Lookup errors allowed the call through.
