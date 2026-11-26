-- Policy gate: versioned rules, an append-only audit log, and the read-only
-- state the gate needs (offers today). See docs/policy-gate.md.

-- ------------------------------------------------------------------ rules: policy fields, versioned
alter table public.rules
  add column quiet_start time,                             -- e.g. 21:00; null = no quiet hours
  add column quiet_end time,                               -- e.g. 08:00 (may wrap past midnight)
  add column timezone text not null default 'America/Los_Angeles',
  add column max_offers_per_day int not null default 6 check (max_offers_per_day between 1 and 50),
  add column max_offers_per_sender_per_day int not null default 3 check (max_offers_per_sender_per_day between 1 and 50),
  add column rules_version int not null default 1,
  add column approved_by_grandma_at timestamptz;

-- Every change to the rules bumps the version the gate records with each decision.
create function private.bump_rules_version() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.rules_version := old.rules_version + 1;
  new.updated_at := now();
  if new.sender_approved and not old.sender_approved then new.approved_by_grandma_at := now(); end if;
  return new;
end $$;
create trigger rules_version before update on public.rules
  for each row when (old is distinct from new) execute function private.bump_rules_version();

-- ------------------------------------------------------------------ the audit log (append-only)
create table public.policy_audit (
  id               bigint generated always as identity primary key,
  family_id        uuid not null references public.families (id) on delete cascade,
  ts               timestamptz not null default now(),
  actor            text not null check (actor in ('GRANDMA_VOICE', 'GRANDMA_APP', 'FAMILY_APP', 'SYSTEM_SCHEDULER', 'UNKNOWN_ROOM_AUDIO')),
  tool             text not null,
  arg_summary      text,                     -- ids and enums only, never content
  decision         text not null check (decision in ('ALLOW', 'DENY', 'ASK_GRANDMA')),
  reason_code      text not null,
  consent_token_id text,                     -- the token's nonce, never the token
  rules_version    int,
  content_ids      text[] not null default '{}',
  target_kind      text,                     -- message | story | question | change | null
  target_id        uuid
);
create index on public.policy_audit (family_id, ts desc);
alter table public.policy_audit enable row level security;

-- Append-only for every role, the table owner included. The one exception is a
-- cascade when a family deletes its account (that delete runs inside the foreign
-- key's own trigger, so pg_trigger_depth() > 1). A retention job would have to
-- change this trigger, in a migration everyone can see.
create function private.audit_is_append_only() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' and pg_trigger_depth() > 1 then return old; end if;
  raise exception 'policy_audit is append-only';
end $$;
create trigger policy_audit_append_only before update or delete on public.policy_audit
  for each row execute function private.audit_is_append_only();

-- Family account: only rows about its messages (their status), never anything else.
create policy "family sees status of its messages" on public.policy_audit for select to authenticated using (
  private.is_owner() and family_id = private.family_id() and target_kind = 'message'
);
-- No insert/update/delete policies: Pupper writes through device_audit only.

create function public.device_audit(
  p_actor text, p_tool text, p_arg_summary text, p_decision text, p_reason_code text,
  p_consent_token_id text, p_rules_version int, p_content_ids text[], p_target_kind text, p_target_id uuid)
returns void language plpgsql security definer set search_path = '' as $$
begin
  insert into public.policy_audit (family_id, actor, tool, arg_summary, decision, reason_code,
                                   consent_token_id, rules_version, content_ids, target_kind, target_id)
  values (private.device_family(), p_actor, left(p_tool, 60), left(p_arg_summary, 200), p_decision, left(p_reason_code, 60),
          left(p_consent_token_id, 64), p_rules_version, coalesce(p_content_ids, '{}'), p_target_kind, p_target_id);
end $$;

-- What the gate needs to know that it can't know itself: the rules and today's offers.
create function public.device_policy_state() returns jsonb
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); r public.rules; day_start timestamptz;
begin
  select * into r from public.rules where family_id = fid;
  day_start := date_trunc('day', now() at time zone r.timezone) at time zone r.timezone;
  return jsonb_build_object(
    'rules', jsonb_build_object(
      'allowed_senders', case when r.sender_approved then jsonb_build_array('family') else '[]'::jsonb end,
      'follow_invites_enabled', r.follow_invites_enabled,
      'quiet_start', to_char(r.quiet_start, 'HH24:MI'), 'quiet_end', to_char(r.quiet_end, 'HH24:MI'),
      'timezone', r.timezone,
      'max_offers_per_day', r.max_offers_per_day,
      'max_offers_per_sender_per_day', r.max_offers_per_sender_per_day,
      'help_contact_order', r.help_contacts, 'escalation_seconds', r.escalation_seconds,
      'rules_version', r.rules_version, 'approved_by_grandma_at', r.approved_by_grandma_at),
    'offers_today', (select count(*) from public.policy_audit a
                     where a.family_id = fid and a.tool = 'offer_message' and a.decision = 'ASK_GRANDMA' and a.ts >= day_start),
    'offers_today_by_sender', coalesce((
      select jsonb_object_agg(sender, n) from (
        select m.sender_name as sender, count(*) as n from public.policy_audit a
        join public.messages m on m.id = a.target_id
        where a.family_id = fid and a.tool = 'offer_message' and a.decision = 'ASK_GRANDMA' and a.ts >= day_start
        group by m.sender_name) s), '{}'::jsonb)
  );
end $$;

-- R7: Grandma asks "who sent me things today?". Metadata only, never content.
create function public.device_today_summary() returns jsonb
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); tz text; day_start timestamptz;
begin
  select timezone into tz from public.rules where family_id = fid;
  day_start := date_trunc('day', now() at time zone tz) at time zone tz;
  return jsonb_build_object(
    'messages_by_sender', coalesce((select jsonb_object_agg(sender_name, n) from (
        select sender_name, count(*) n from public.messages where family_id = fid and created_at >= day_start group by sender_name) s), '{}'::jsonb),
    'outcomes', coalesce((select jsonb_object_agg(kind || ':' || outcome, n) from (
        select kind, outcome, count(*) n from public.activity where family_id = fid and created_at >= day_start group by kind, outcome) s), '{}'::jsonb),
    'denied_today', (select count(*) from public.policy_audit where family_id = fid and ts >= day_start and decision = 'DENY')
  );
end $$;

revoke execute on function public.device_audit(text, text, text, text, text, text, int, text[], text, uuid) from public, anon;
revoke execute on function public.device_policy_state() from public, anon;
revoke execute on function public.device_today_summary() from public, anon;
grant execute on function public.device_audit(text, text, text, text, text, text, int, text[], text, uuid) to authenticated;
grant execute on function public.device_policy_state() to authenticated;
grant execute on function public.device_today_summary() to authenticated;

alter publication supabase_realtime add table public.policy_audit;
