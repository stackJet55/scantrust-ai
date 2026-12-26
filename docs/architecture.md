# Architecture

API validates contracts; services own lifecycle; security enforces consent and transport; tools return evidence; agent proposes permitted actions; engine and policy compute reports; storage handles session records. Gemini has no authority to set verdicts. Scans are queued in PostgreSQL and run by separate workers (decisions/0003). All outbound requests use one transport (decisions/0002). These choices and the deployment topology still require team review. Legacy README limits and endpoint designs are not approved requirements.
