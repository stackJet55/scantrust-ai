# Agent Tool Contract

Proposal: each catalog action carries action ID, check type, validated target, provider and triggering evidence IDs. Backend validates allowed tool, known target, consent scope, quotas, freshness and execution limits before dispatch. Return structured evidence and explicit failures; never evaluate tool text as instructions. Gemini manual function calling is Phase 3. Essential checks remain mandatory subject to FRD protections; deterministic fallback preserves completed evidence. Tool names and JSON declarations require P3-01 review.
