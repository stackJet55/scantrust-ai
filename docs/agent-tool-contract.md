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

`backend/app/agent/advisor.py` decides when to ask and which answers count. Each request is an action
of type `ai_planning` without evidence. When a suggestion is accepted, the reason shown to the user
is our own sentence about the evidence the model cited, for example "because the link redirected
there".

### Refusals

Nothing runs for a refused call. The code goes to the diagnostics, which are kept for seven days. If
other calls in the same reply were accepted, the model gets the code with its next request. If none
was, it is not asked again. Examples are in `backend/tests/fixtures/model_replies.json`.

| Code | Meaning |
|---|---|
| `unknown_function` | The function does not exist. This includes the essential checks and anything about scores, verdicts or permissions. |
| `unexpected_argument`, `invalid_arguments` | An argument that is not on the list, such as an address, or one that is missing or has the wrong type |
| `unknown_target`, `unsuitable_target` | The model was never shown this ID, or it is of the wrong kind |
| `unknown_provider` | The source does not exist for this check |
| `no_evidence`, `unknown_evidence`, `unrelated_evidence` | No evidence cited, evidence the model was never shown, or evidence about another site that does not lead to the target |
| `no_purpose` | The reason is empty |
| `already_ran` | The same check of the same target by the same source has a result |
| `not_permitted` | The user declined it |
| `not_needed` | It would answer no open question |
