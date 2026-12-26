# Agent Tool Contract

The catalog in `backend/app/agent/catalogue.py` lists every check. Nothing can extend it at run
time. Each action records its check type, target, provider, purpose and triggering evidence. The
backend validates the target, evidence reference, consent, quota and time before anything runs.

Order (`backend/app/agent/fallback.py`): local inspection, destination, reputation of the exact
final address, independent corroboration, then domain age and the addresses passed on the way. The
order is worked out again after every result.

## Optional planning model

The interface is in `backend/app/agent/context.py`, and Gemini implements it in
`backend/app/agent/gemini.py` ([decision 0005](decisions/0005-gemini.md)).

1. The model gets a `PlanningContext`: known targets, facts as codes, open questions and a menu of
   permitted follow-ups. Only sites the user approved for the model are in it.
2. It answers with function calls. `check_registration` and `check_reputation` are the only functions
   that exist. Their arguments are `target_id`, `provider_id`, `trigger_evidence_ids` and `purpose`.
3. Each call becomes a `Proposal` and passes the same validator as our own planner's proposals.
4. The next request returns one structured result for each call: the new facts, or the code it was
   refused with.

The model can change the order of follow-ups. It cannot drop one, add a target, widen a permission or
delay an essential check. Its own wording is never shown, stored or logged.
