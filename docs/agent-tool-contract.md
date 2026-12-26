# Agent Tool Contract

The catalog in `backend/app/agent/catalogue.py` lists every check. Nothing can extend it at run
time. Each action records its check type, target, provider, purpose and triggering evidence. The
backend validates the target, evidence reference, consent, quota and time before anything runs.

Order (`backend/app/agent/fallback.py`): local inspection, destination, reputation of the exact
final address, independent corroboration, then domain age and the addresses passed on the way. The
order is worked out again after every result.

## Proposer interface for Phase 3

`Proposer = Callable[[PlanningContext], list[Proposal]]`, in `backend/app/agent/context.py`.

- It receives facts as codes and IDs, the questions still open, and a menu of permitted follow-up
  checks. It never receives an address, a host name or provider text.
- It returns catalog check, target ID, provider ID, trigger evidence IDs and a purpose. Only answers
  that match the menu are used.
- It can change the order of follow-ups and state why. It cannot drop one, add a target, widen a
  permission or delay an essential check. An empty answer, an error or an invalid answer means the
  fixed order is used.

Model function names and JSON declarations are decided in P3-01.
