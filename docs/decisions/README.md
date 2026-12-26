# Decisions

- [0001 Hosted storage and temporary uploads](0001-hosted-storage.md)
- [0002 Outbound path](0002-outbound-path.md)
- [0003 Worker, leases and quotas](0003-worker-and-quotas.md)
- [0004 Live checks and their providers](0004-live-checks.md)
- [0005 Gemini as an optional planner](0005-gemini.md)
- [0006 What each provider learns](0006-provider-disclosures.md)

All of them are proposals until the team approves them.

Record proposals as numbered ADR files with context, options, decision, approval owner/date and consequences. Pending: API lifecycle, async execution, session identity, database deletion, provider selection/independence/quotas, pinned reference snapshots and deployment topology. FRD amendments need explicit approval; architecture choices cannot silently alter consent. FRD Draft 1.1 remains pending team approval.

The preserved backend/.env.example contains MAX_TOOL_CALLS=8 from the earlier skeleton. This is an unapproved legacy proposal, unused by the foundation; P1.1 does not prescribe that limit. Review it before implementing orchestration.
