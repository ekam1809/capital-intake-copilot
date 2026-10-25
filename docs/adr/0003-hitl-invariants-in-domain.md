# ADR 0003: Enforce human-in-the-loop invariants in the domain state machine

* Status: Accepted
* Date: 2026-11-09

## Context

Approval rules could be enforced in the UI (Teams card), the flow, the API layer or the agent graph. Any
of those can be bypassed by another client (CLI, direct API call, a new flow, a future agent with tools).

## Decision

A single transition table in `app/domain/state_machine.py` is the only way to change a request's state.
It checks actor type (human / ai / system), role, ownership, segregation of duties and the DOA limit on
estimate + contingency. Agent nodes call it for their own transitions. Every denial raises
`TransitionDenied` with a code and is audited by the service.

## Consequences

* "AI can never approve" is a property of the code path, verified by 20 invariant checks in the eval gate
  and by unit tests, independent of prompts.
* Power Automate and Copilot Studio are presentation layers; the API remains the authority even if a flow
  is misconfigured (it gets a 403).
