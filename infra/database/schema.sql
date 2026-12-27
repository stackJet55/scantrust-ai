-- QRShield private store, version 2026-12-27.
--
-- Applied by hand with the database owner's account. There is no migration tool:
-- see infra/database/README.md for the steps and the record of what was applied.
-- Run the whole file once, in one transaction, on an empty project.

begin;

create schema qrshield;
revoke all on schema qrshield from public;

-- The application's own role. Give it a password outside this file, then never use the
-- owner's account from the application.
do $$
begin
  if not exists (select from pg_roles where rolname = 'qrshield_backend') then
    create role qrshield_backend login noinherit;
  end if;
end
$$;
-- The role carries these settings because a connection pooler ignores what a client asks for.
alter role qrshield_backend set statement_timeout = '5s';
alter role qrshield_backend set timezone = 'UTC';

create table qrshield.sessions (
  session_id    text primary key,
  token_hash    text not null unique,
  last_seen_at  timestamptz not null,
  expires_at    timestamptz not null
);
create index sessions_expires_at on qrshield.sessions (expires_at);

create table qrshield.previews (
  preview_id    text primary key,
  session_id    text not null references qrshield.sessions on delete cascade,
  input_type    text not null check (input_type in ('image', 'url')),
  submitted_at  timestamptz not null,
  expires_at    timestamptz not null,
  unique (session_id, preview_id)
);
create index previews_expires_at on qrshield.previews (expires_at);

create table qrshield.candidates (
  preview_id          text not null references qrshield.previews on delete cascade,
  candidate_id        text not null,
  type                text not null,
  masked_label        text not null,
  selectable          boolean not null,
  reason              text not null,
  registrable_domain  text,
  disclosures         jsonb not null,
  raw_url             text,  -- private. Present only for an address that can be checked
  primary key (preview_id, candidate_id),
  check (selectable = (raw_url is not null))
);

create table qrshield.investigations (
  investigation_id    text primary key,
  session_id          text not null,
  preview_id          text not null,
  candidate_id        text not null,
  input_type          text not null check (input_type in ('image', 'url')),
  submitted_at        timestamptz not null,
  selected_target_id  text not null,
  policy              jsonb not null,  -- the snapshot in force when the scan started
  status              text not null check (status in
    ('queued', 'running', 'awaiting_consent', 'completed', 'cancelled', 'failed')),
  revision            integer not null check (revision >= 0),
  started_at          timestamptz not null,
  deadline_at         timestamptz not null check (deadline_at > started_at),
  stop_reason         text,
  unique (session_id, preview_id, investigation_id),
  foreign key (session_id, preview_id)
    references qrshield.previews (session_id, preview_id) on delete cascade,
  foreign key (preview_id, candidate_id) references qrshield.candidates on delete cascade
);
create unique index investigations_one_active on qrshield.investigations (session_id)
  where status in ('queued', 'running', 'awaiting_consent');
create index investigations_unfinished on qrshield.investigations (deadline_at)
  where status in ('queued', 'running', 'awaiting_consent');
create index investigations_preview on qrshield.investigations (preview_id, candidate_id);

create table qrshield.idempotency_keys (
  session_id           text not null,
  preview_id           text not null,
  idempotency_key      text not null,
  request_fingerprint  text not null,
  investigation_id     text not null unique,
  primary key (session_id, preview_id, idempotency_key),
  foreign key (session_id, preview_id, investigation_id)
    references qrshield.investigations (session_id, preview_id, investigation_id)
    on delete cascade
);

create table qrshield.targets (
  investigation_id    text not null references qrshield.investigations on delete cascade,
  target_id           text not null,
  scope               text not null check (scope in ('url', 'host', 'domain')),
  raw                 text not null,  -- private
  value               text not null,  -- private comparison form
  masked              text not null,
  host                text not null,
  registrable_domain  text,
  is_ip               boolean not null,
  primary key (investigation_id, target_id)
);
-- An address can be longer than a B-tree entry allows, so the index holds its hash.
create unique index targets_identity
  on qrshield.targets (investigation_id, scope, md5(value));

create table qrshield.consent_requests (
  investigation_id  text not null references qrshield.investigations on delete cascade,
  request_id        text not null,
  requested_at      timestamptz not null,
  reason            text not null,
  options           jsonb not null,
  revision          integer not null check (revision >= 0),
  status            text not null check (status in ('pending', 'closed')),
  primary key (investigation_id, request_id)
);
create unique index consent_requests_one_pending
  on qrshield.consent_requests (investigation_id) where status = 'pending';

create table qrshield.consent_decisions (
  investigation_id    text not null references qrshield.investigations on delete cascade,
  position            integer not null check (position >= 0),
  disclosure_id       text not null,
  disclosure_version  text not null,
  provider_id         text not null,
  target_scope        text not null,
  data_scope          text not null,
  fields              jsonb not null,
  decision            text not null check (decision in ('allow', 'deny')),
  decided_at          timestamptz not null,
  primary key (investigation_id, position)
);

create table qrshield.actions (
  investigation_id      text not null references qrshield.investigations on delete cascade,
  action_id             text not null,
  "check"               text not null,
  target_id             text not null,
  provider_id           text,
  trigger_evidence_ids  jsonb not null,
  purpose               text not null,
  attempt               integer not null check (attempt >= 1),
  status                text not null,
  started_at            timestamptz not null,
  ended_at              timestamptz,
  result_ids            jsonb not null,
  outcome               text,
  primary key (investigation_id, action_id),
  unique (investigation_id, action_id, target_id),
  unique nulls not distinct (investigation_id, "check", target_id, provider_id, attempt),
  foreign key (investigation_id, target_id) references qrshield.targets on delete cascade
);

create table qrshield.evidence (
  investigation_id    text not null references qrshield.investigations on delete cascade,
  evidence_id         text not null,
  action_id           text not null,
  target_id           text not null,
  scope               text not null check (scope in ('url', 'host', 'domain')),
  "check"             text not null,
  source              text not null,
  independence_group  text,
  observed_at         timestamptz not null,
  recorded_at         timestamptz not null,
  status              text not null,
  value               jsonb,
  reason_code         text,
  reason              text not null,
  simulated           boolean not null,
  primary key (investigation_id, evidence_id),
  -- The action and the evidence must be about the same target.
  foreign key (investigation_id, action_id, target_id)
    references qrshield.actions (investigation_id, action_id, target_id) on delete cascade
);
create index evidence_lookup
  on qrshield.evidence (investigation_id, target_id, source, observed_at);

create table qrshield.reports (
  investigation_id  text primary key references qrshield.investigations on delete cascade,
  analysis_time     timestamptz not null,
  revision          integer not null,
  body              jsonb not null
);

create table qrshield.work_claims (
  investigation_id   text primary key references qrshield.investigations on delete cascade,
  ready_at           timestamptz not null,
  lease_id           text,
  locked_until       timestamptz,
  expected_revision  integer not null,
  check ((lease_id is null) = (locked_until is null))
);
create index work_claims_ready_at on qrshield.work_claims (ready_at);
create index work_claims_locked_until on qrshield.work_claims (locked_until);

-- Shared counters. They hold no target or session, so they outlive every scan.
create table qrshield.quota_buckets (
  provider          text not null,
  credential_alias  text not null,
  window_type       text not null check (window_type in ('minute', 'day')),
  window_start      timestamptz not null,
  request_limit     integer not null check (request_limit > 0),
  used              integer not null check (used >= 0),
  blocked_until     timestamptz,
  primary key (provider, credential_alias, window_type, window_start)
);

create table qrshield.quota_reservations (
  reservation_id    text primary key,
  provider          text not null,
  credential_alias  text not null,
  reserved_at       timestamptz not null,
  dispatch_state    text not null check (dispatch_state in ('dispatched', 'answered'))
);
create index quota_reservations_window
  on qrshield.quota_reservations (provider, credential_alias, reserved_at);

-- Allowlisted diagnostics. No address, host, evidence or token has a column here.
create table qrshield.operational_logs (
  event_id          bigint generated always as identity primary key,
  occurred_at       timestamptz not null,
  investigation_id  text,
  action_id         text,
  policy_version    text,
  "check"           text,
  provider          text,
  attempt           integer,
  duration_ms       integer,
  outcome           text not null,
  code              text
);
create index operational_logs_occurred_at on qrshield.operational_logs (occurred_at);
create index operational_logs_provider on qrshield.operational_logs (provider, occurred_at);

-- Row level security is on everywhere, with a policy only for the backend role.
do $$
declare t text;
begin
  for t in select tablename from pg_tables where schemaname = 'qrshield' loop
    execute format('alter table qrshield.%I enable row level security', t);
    execute format(
      'create policy backend_only on qrshield.%I to qrshield_backend using (true) with check (true)',
      t);
  end loop;
end
$$;

-- Only the operations the backend performs. Deleting a parent removes its children through
-- foreign keys, so evidence, decisions and reports can be added but never changed.
grant usage on schema qrshield to qrshield_backend;
grant select, insert, update, delete on qrshield.sessions, qrshield.work_claims,
  qrshield.quota_buckets, qrshield.quota_reservations to qrshield_backend;
grant select, insert, delete on qrshield.previews, qrshield.operational_logs to qrshield_backend;
grant select, insert, update on qrshield.investigations, qrshield.consent_requests,
  qrshield.actions to qrshield_backend;
grant select, insert on qrshield.candidates, qrshield.idempotency_keys, qrshield.targets,
  qrshield.consent_decisions, qrshield.evidence, qrshield.reports to qrshield_backend;

-- Supabase's browser roles, where they exist.
do $$
declare r text;
begin
  for r in select rolname from pg_roles
           where rolname in ('anon', 'authenticated', 'service_role') loop
    execute format('revoke all on schema qrshield from %I', r);
    execute format('revoke all on all tables in schema qrshield from %I', r);
  end loop;
end
$$;

commit;
