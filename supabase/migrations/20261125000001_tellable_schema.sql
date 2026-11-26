-- Tellable: schema, Row Level Security, RPCs, Storage.
--
-- Who is who:
--   family account  one Supabase Auth user per family (email + password).
--                   Owns families.owner_id. Reads everything of its family,
--                   inserts messages and questions, changes rules via RPCs.
--   Pupper device   an anonymous Supabase Auth user that claimed a pairing code
--                   (claim_device). devices.auth_user_id. Its refresh token is
--                   the "scoped device token": it can only reach its own
--                   family's rows, and it writes only through the device_* RPCs.
--   service role    never used by the app, the robot or the simulator.
--
-- Grandma has no account: she acts through Pupper, by voice.

create schema if not exists private;
grant usage on schema private to authenticated;

-- ------------------------------------------------------------------ types
create type public.message_status as enum
  ('queued', 'offered', 'playing', 'delivered', 'deferred', 'declined', 'interrupted', 'failed', 'expired');
create type public.offer_policy as enum ('when_free', 'at_time');
create type public.question_status as enum ('pending', 'asked', 'answered', 'skipped');
create type public.help_status as enum ('open', 'seen', 'help_coming', 'closed');
create type public.change_status as enum ('pending', 'approved', 'declined');

-- ------------------------------------------------------------------ tables
create table public.families (
  id            uuid primary key default gen_random_uuid(),
  owner_id      uuid not null unique references auth.users (id) on delete cascade,
  name          text not null check (char_length(name) between 1 and 80),
  grandma_name  text not null default 'Grandma' check (char_length(grandma_name) between 1 and 40),
  grandma_phone text check (grandma_phone is null or char_length(grandma_phone) <= 30),
  created_at    timestamptz not null default now()
);

create table public.devices (
  id                 uuid primary key default gen_random_uuid(),
  family_id          uuid not null unique references public.families (id) on delete cascade, -- one Pupper per family
  auth_user_id       uuid unique references auth.users (id) on delete set null,
  name               text not null default 'Pupper',
  pairing_code_hash  text,
  pairing_expires_at timestamptz,
  paired_at          timestamptz,
  last_seen          timestamptz,
  battery_pct        real,
  created_at         timestamptz not null default now()
);

create table public.messages (
  id            uuid primary key default gen_random_uuid(),
  family_id     uuid not null references public.families (id) on delete cascade,
  sender_name   text not null default 'Your family' check (char_length(sender_name) between 1 and 40),
  audio_path    text not null,
  duration_s    real not null check (duration_s > 0 and duration_s <= 61),
  offer_policy  public.offer_policy not null default 'when_free',
  offer_at      timestamptz,
  status        public.message_status not null default 'queued',
  next_offer_at timestamptz,          -- not offered (again) before this
  offer_count   int not null default 0,
  offered_at    timestamptz,
  delivered_at  timestamptz,
  decided_at    timestamptz,          -- her yes / not now / no
  outcome_note  text,
  expires_at    timestamptz not null default now() + interval '3 days',
  created_at    timestamptz not null default now(),
  check (offer_policy <> 'at_time' or offer_at is not null)
);
create index on public.messages (family_id, status);

create table public.replies (
  id          uuid primary key default gen_random_uuid(),
  family_id   uuid not null references public.families (id) on delete cascade,
  message_id  uuid references public.messages (id) on delete set null,
  audio_path  text not null,
  duration_s  real not null check (duration_s > 0),
  listened_at timestamptz,
  created_at  timestamptz not null default now()
);
create index on public.replies (family_id, created_at desc);

create table public.questions (
  id          uuid primary key default gen_random_uuid(),
  family_id   uuid not null references public.families (id) on delete cascade,
  text        text not null check (char_length(text) between 3 and 200),
  asked_by    text check (asked_by is null or char_length(asked_by) <= 40),
  category    text check (category in ('recipes', 'childhood', 'songs')),
  status      public.question_status not null default 'pending',
  asked_at    timestamptz,
  answered_at timestamptz,
  created_at  timestamptz not null default now()
);
create index on public.questions (family_id, status);

create table public.stories (
  id          uuid primary key default gen_random_uuid(),
  family_id   uuid not null references public.families (id) on delete cascade,
  question_id uuid references public.questions (id) on delete set null,
  title       text not null,
  asked_by    text,
  category    text,
  audio_path  text,                     -- null once deleted: the audio is gone
  duration_s  real,
  visibility  text not null default 'family' check (visibility in ('family', 'private')),
  deleted_at  timestamptz,
  deleted_via text check (deleted_via in ('voice', 'app')),
  created_at  timestamptz not null default now()
);
create index on public.stories (family_id, created_at desc);

create table public.rules (
  family_id              uuid primary key references public.families (id) on delete cascade,
  sender_approved        boolean not null default false,  -- Grandma's OK for this family account
  sender_approved_at     timestamptz,
  follow_invites_enabled boolean not null default false,
  help_contacts          jsonb not null default '[]' check (jsonb_typeof(help_contacts) = 'array'),
  escalation_seconds     int not null default 120 check (escalation_seconds between 30 and 3600),
  updated_at             timestamptz not null default now()
);

-- Changes that affect Grandma wait for her yes, asked by Pupper.
create table public.rule_changes (
  id         uuid primary key default gen_random_uuid(),
  family_id  uuid not null references public.families (id) on delete cascade,
  kind       text not null check (kind in ('approve_sender', 'enable_follow_invites')),
  summary    text not null,
  status     public.change_status not null default 'pending',
  created_at timestamptz not null default now(),
  decided_at timestamptz
);

create table public.help_requests (
  id               uuid primary key default gen_random_uuid(),
  family_id        uuid not null references public.families (id) on delete cascade,
  said             text check (said is null or char_length(said) <= 300),
  status           public.help_status not null default 'open',
  seen_at          timestamptz,
  escalation_level int not null default 0,  -- index into rules.help_contacts
  escalated_at     timestamptz,
  help_coming_at   timestamptz,
  spoken_at        timestamptz,             -- Pupper told her "help is coming"
  closed_at        timestamptz,
  created_at       timestamptz not null default now()
);
create index on public.help_requests (family_id, created_at desc);

-- Terminal outcomes, written by every device RPC (the "report_outcome" log).
create table public.activity (
  id         bigint generated always as identity primary key,
  family_id  uuid not null references public.families (id) on delete cascade,
  kind       text not null check (kind in ('message', 'reply', 'question', 'story', 'help', 'rule', 'device')),
  ref_id     uuid,
  outcome    text not null,
  detail     text,
  created_at timestamptz not null default now()
);
create index on public.activity (family_id, created_at desc);

create table public.starter_questions (
  id       smallint generated always as identity primary key,
  text     text not null unique,
  category text check (category in ('recipes', 'childhood', 'songs'))
);

-- ------------------------------------------------------------------ helpers
create function private.family_id() returns uuid
language sql stable security definer set search_path = '' as $$
  select id from public.families where owner_id = auth.uid()
  union all
  select family_id from public.devices where auth_user_id = auth.uid()
  limit 1
$$;

create function private.is_owner() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.families where owner_id = auth.uid())
$$;

create function private.is_device() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.devices where auth_user_id = auth.uid())
$$;

create function private.device_family() returns uuid
language plpgsql stable security definer set search_path = '' as $$
declare fid uuid;
begin
  select family_id into fid from public.devices where auth_user_id = auth.uid();
  if fid is null then raise exception 'not a paired Pupper' using errcode = '42501'; end if;
  return fid;
end $$;

create function private.owner_family() returns uuid
language plpgsql stable security definer set search_path = '' as $$
declare fid uuid;
begin
  select id into fid from public.families where owner_id = auth.uid();
  if fid is null then raise exception 'no family for this account' using errcode = '42501'; end if;
  return fid;
end $$;

create function private.log(fid uuid, k text, ref uuid, outcome text, detail text default null) returns void
language sql security definer set search_path = '' as $$
  insert into public.activity (family_id, kind, ref_id, outcome, detail) values (fid, k, ref, outcome, detail)
$$;

revoke execute on all functions in schema private from public, anon;
grant execute on function private.family_id(), private.is_owner(), private.is_device(),
  private.device_family(), private.owner_family() to authenticated;  -- used in policies; private.log is not

-- ------------------------------------------------------------------ RLS
alter table public.families          enable row level security;
alter table public.devices           enable row level security;
alter table public.messages          enable row level security;
alter table public.replies           enable row level security;
alter table public.questions         enable row level security;
alter table public.stories           enable row level security;
alter table public.rules             enable row level security;
alter table public.rule_changes      enable row level security;
alter table public.help_requests     enable row level security;
alter table public.activity          enable row level security;
alter table public.starter_questions enable row level security;

-- Reads: your own family only. Writes: only where listed; everything else goes through RPCs.
create policy "family reads" on public.families      for select to authenticated using (id = private.family_id());
create policy "family reads" on public.devices       for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.messages      for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.replies       for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.questions     for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.rules         for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.rule_changes  for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.help_requests for select to authenticated using (family_id = private.family_id());
create policy "family reads" on public.activity      for select to authenticated using (family_id = private.family_id());
create policy "anyone signed in" on public.starter_questions for select to authenticated using (true);
-- Deleted stories are gone for everyone; private ones only reach Pupper (for Grandma).
create policy "family reads" on public.stories for select to authenticated using (
  family_id = private.family_id() and deleted_at is null and (visibility = 'family' or private.is_device())
);

create policy "owner edits names" on public.families for update to authenticated
  using (owner_id = auth.uid()) with check (owner_id = auth.uid());

create policy "owner sends" on public.messages for insert to authenticated with check (
  private.is_owner() and family_id = private.family_id() and status = 'queued'
  and offer_count = 0 and offered_at is null and delivered_at is null
  and audio_path like family_id::text || '/messages/%'
);

create policy "owner asks" on public.questions for insert to authenticated with check (
  private.is_owner() and family_id = private.family_id() and status = 'pending'
);

-- ------------------------------------------------------------------ RPCs: family account
create function public.create_family(p_name text, p_grandma_name text default 'Grandma')
returns uuid language plpgsql security definer set search_path = '' as $$
declare fid uuid;
begin
  if auth.uid() is null or coalesce((auth.jwt() ->> 'is_anonymous')::boolean, false) then
    raise exception 'sign in with a family account first' using errcode = '42501';
  end if;
  if private.family_id() is not null then raise exception 'this account already has a family'; end if;
  insert into public.families (owner_id, name, grandma_name) values (auth.uid(), p_name, coalesce(nullif(trim(p_grandma_name), ''), 'Grandma'))
    returning id into fid;
  insert into public.rules (family_id) values (fid);
  return fid;
end $$;

create function public.create_pairing_code() returns text
language plpgsql security definer set search_path = '' as $$
declare
  fid uuid := private.owner_family();
  alphabet text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';  -- no 0/O, 1/I
  code text := '';
  b bytea := extensions.gen_random_bytes(8);
begin
  for i in 0..7 loop code := code || substr(alphabet, (get_byte(b, i) % 32) + 1, 1); end loop;
  insert into public.devices (family_id, pairing_code_hash, pairing_expires_at)
    values (fid, encode(extensions.digest(code, 'sha256'), 'hex'), now() + interval '15 minutes')
  on conflict (family_id) do update
    set pairing_code_hash = excluded.pairing_code_hash, pairing_expires_at = excluded.pairing_expires_at;
  return code;
end $$;

create function public.set_follow_invites(p_enabled boolean) returns text
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.owner_family();
begin
  if not p_enabled then
    update public.rules set follow_invites_enabled = false, updated_at = now() where family_id = fid;
    update public.rule_changes set status = 'declined', decided_at = now()
      where family_id = fid and kind = 'enable_follow_invites' and status = 'pending';
    return 'off';
  end if;
  if (select follow_invites_enabled from public.rules where family_id = fid) then return 'on'; end if;
  if not exists (select 1 from public.rule_changes where family_id = fid and kind = 'enable_follow_invites' and status = 'pending') then
    insert into public.rule_changes (family_id, kind, summary)
      values (fid, 'enable_follow_invites', 'Your family would like to be able to invite me to come and say hi. You always decide whether I follow.');
  end if;
  return 'pending';  -- waits for Grandma's yes, asked by Pupper
end $$;

create function public.update_help_settings(p_contacts jsonb, p_escalation_seconds int, p_grandma_phone text)
returns void language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.owner_family();
begin
  if jsonb_typeof(p_contacts) <> 'array' or jsonb_array_length(p_contacts) > 5 then
    raise exception 'help contacts: a list of at most 5';
  end if;
  if exists (select 1 from jsonb_array_elements(p_contacts) c
             where jsonb_typeof(c) <> 'object' or coalesce(trim(c ->> 'name'), '') = '') then
    raise exception 'every help contact needs a name';
  end if;
  update public.rules set help_contacts = p_contacts, escalation_seconds = p_escalation_seconds, updated_at = now()
    where family_id = fid;
  update public.families set grandma_phone = nullif(trim(p_grandma_phone), '') where id = fid;
end $$;

create function public.help_seen(p_id uuid) returns void
language sql security definer set search_path = '' as $$
  update public.help_requests set status = 'seen', seen_at = now()
  where id = p_id and family_id = private.owner_family() and status = 'open'
$$;

create function public.help_coming(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.owner_family();
begin
  update public.help_requests set status = 'help_coming', help_coming_at = now(), seen_at = coalesce(seen_at, now())
    where id = p_id and family_id = fid and status in ('open', 'seen');
  if found then perform private.log(fid, 'help', p_id, 'help_coming', 'Family said help is coming'); end if;
end $$;

create function public.help_close(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.family_id();
begin
  update public.help_requests set status = 'closed', closed_at = now()
    where id = p_id and family_id = fid and status <> 'closed';
  if found then perform private.log(fid, 'help', p_id, 'closed'); end if;
end $$;

create function public.mark_reply_listened(p_id uuid) returns void
language sql security definer set search_path = '' as $$
  update public.replies set listened_at = coalesce(listened_at, now())
  where id = p_id and family_id = private.owner_family()
$$;

-- Owner (app) or Pupper (voice). Delete the Storage object first (the caller
-- does it, with its own token); this then forgets the path for good.
create function public.delete_story(p_id uuid, p_via text) returns text
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.family_id(); t text;
begin
  if fid is null then raise exception 'not allowed' using errcode = '42501'; end if;
  if p_via not in ('voice', 'app') then raise exception 'via must be voice or app'; end if;
  update public.stories set deleted_at = now(), deleted_via = p_via, audio_path = null
    where id = p_id and family_id = fid and deleted_at is null returning title into t;
  if t is null then return null; end if;
  perform private.log(fid, 'story', p_id, 'deleted', 'Deleted by ' || case p_via when 'voice' then 'Grandma, by voice' else 'the family app' end || ': ' || t);
  return t;
end $$;

-- ------------------------------------------------------------------ RPCs: Pupper device
create function public.claim_device(p_code text, p_name text default 'Pupper') returns jsonb
language plpgsql security definer set search_path = '' as $$
declare d public.devices; f public.families;
begin
  if auth.uid() is null then raise exception 'sign in first' using errcode = '42501'; end if;
  if private.is_owner() then raise exception 'a family account cannot be a Pupper'; end if;
  update public.devices
    set auth_user_id = auth.uid(), name = coalesce(nullif(trim(p_name), ''), 'Pupper'), paired_at = now(),
        pairing_code_hash = null, pairing_expires_at = null, last_seen = now()
    where pairing_code_hash = encode(extensions.digest(upper(trim(p_code)), 'sha256'), 'hex')
      and pairing_expires_at > now()
    returning * into d;
  if d.id is null then raise exception 'pairing code is wrong or expired' using errcode = '42501'; end if;
  select * into f from public.families where id = d.family_id;
  if not (select sender_approved from public.rules where family_id = f.id)
     and not exists (select 1 from public.rule_changes where family_id = f.id and kind = 'approve_sender' and status = 'pending') then
    insert into public.rule_changes (family_id, kind, summary)
      values (f.id, 'approve_sender', f.name || ' would like to send you voice messages and questions through me.');
  end if;
  perform private.log(f.id, 'device', d.id, 'paired');
  return jsonb_build_object('family_id', f.id, 'family_name', f.name, 'grandma_name', f.grandma_name, 'device_id', d.id);
end $$;

create function public.device_heartbeat(p_battery real default null) returns void
language sql security definer set search_path = '' as $$
  update public.devices set last_seen = now(), battery_pct = p_battery where id = (
    select id from public.devices where family_id = private.device_family())
$$;

-- Everything Pupper needs to know, in one call. Also expires old messages and
-- moves unseen help requests to the next contact.
create function public.device_inbox() returns jsonb
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); r public.rules; f public.families;
begin
  select * into r from public.rules where family_id = fid;
  select * into f from public.families where id = fid;

  with gone as (
    update public.messages set status = 'expired', outcome_note = 'not delivered within 3 days'
    where family_id = fid and status in ('queued', 'deferred', 'offered') and expires_at < now() returning id)
  insert into public.activity (family_id, kind, ref_id, outcome) select fid, 'message', id, 'expired' from gone;

  -- An offer she never answered (Pupper was interrupted, the session dropped) goes back in line.
  update public.messages set status = 'deferred', next_offer_at = now() + interval '10 minutes'
    where family_id = fid and status = 'offered' and offered_at < now() - interval '10 minutes';
  update public.questions set status = 'pending'
    where family_id = fid and status = 'asked' and asked_at < now() - interval '30 minutes';

  update public.help_requests h set escalation_level = escalation_level + 1, escalated_at = now()
    where h.family_id = fid and h.status = 'open'
      and now() - coalesce(h.escalated_at, h.created_at) > make_interval(secs => r.escalation_seconds)
      and h.escalation_level < greatest(jsonb_array_length(r.help_contacts) - 1, 0);

  return jsonb_build_object(
    'family_name', f.name,
    'grandma_name', f.grandma_name,
    'sender_approved', r.sender_approved,
    'follow_invites_enabled', r.follow_invites_enabled,
    'messages', coalesce((select jsonb_agg(jsonb_build_object(
        'id', m.id, 'sender_name', m.sender_name, 'duration_s', m.duration_s, 'status', m.status,
        'offer_policy', m.offer_policy, 'created_at', m.created_at) order by m.created_at)
      from public.messages m
      where m.family_id = fid and r.sender_approved
        and m.status in ('queued', 'deferred', 'offered')
        and (m.next_offer_at is null or m.next_offer_at <= now() or m.status = 'offered')
        and (m.offer_policy = 'when_free' or m.offer_at <= now())), '[]'),
    'questions_waiting', (select count(*) from public.questions q where q.family_id = fid and q.status = 'pending' and r.sender_approved),
    'next_question', (select jsonb_build_object('id', q.id, 'text', q.text, 'asked_by', q.asked_by)
      from public.questions q where q.family_id = fid and r.sender_approved and q.status in ('pending', 'asked')
      order by (q.status = 'asked') desc, q.created_at limit 1),
    'rule_changes', coalesce((select jsonb_agg(jsonb_build_object('id', c.id, 'kind', c.kind, 'summary', c.summary))
      from public.rule_changes c where c.family_id = fid and c.status = 'pending'), '[]'),
    'help', coalesce((select jsonb_agg(jsonb_build_object(
        'id', h.id, 'status', h.status, 'created_at', h.created_at, 'seen', h.seen_at is not null,
        'help_coming', h.help_coming_at is not null, 'spoken', h.spoken_at is not null,
        'escalation_level', h.escalation_level, 'escalated_at', h.escalated_at,
        'contact', r.help_contacts -> h.escalation_level ->> 'name'))
      from public.help_requests h where h.family_id = fid and h.status <> 'closed'), '[]')
  );
end $$;

create function public.device_message_update(p_id uuid, p_status public.message_status, p_note text default null, p_retry_minutes int default 30)
returns text language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); m public.messages; ok boolean;
begin
  select * into m from public.messages where id = p_id and family_id = fid for update;
  if m.id is null then raise exception 'no such message'; end if;
  ok := case
    when p_status = 'offered'     then m.status in ('queued', 'deferred', 'offered')
    when p_status in ('playing', 'declined', 'deferred') then m.status = 'offered'
    when p_status in ('delivered', 'interrupted') then m.status = 'playing'
    when p_status = 'failed'      then m.status in ('offered', 'playing')
    else false end;
  if not ok then raise exception 'message is %, it cannot become %', m.status, p_status; end if;
  update public.messages set
    status        = p_status,
    offered_at    = case when p_status = 'offered' then now() else offered_at end,
    offer_count   = offer_count + (p_status = 'offered')::int,
    decided_at    = case when p_status in ('playing', 'declined', 'deferred') then now() else decided_at end,
    delivered_at  = case when p_status = 'delivered' then now() else delivered_at end,
    next_offer_at = case when p_status = 'deferred' then now() + make_interval(mins => greatest(p_retry_minutes, 5)) else next_offer_at end,
    outcome_note  = coalesce(p_note, outcome_note)
  where id = p_id;
  if p_status in ('delivered', 'declined', 'deferred', 'interrupted', 'failed') then
    perform private.log(fid, 'message', p_id, p_status::text, p_note);
  end if;
  return p_status::text;
end $$;

create function public.device_save_reply(p_message_id uuid, p_path text, p_duration real) returns uuid
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); rid uuid;
begin
  if p_path not like fid::text || '/replies/%' then raise exception 'reply audio must be in this family''s replies folder'; end if;
  insert into public.replies (family_id, message_id, audio_path, duration_s)
    values (fid, (select id from public.messages where id = p_message_id and family_id = fid), p_path, p_duration)
    returning id into rid;
  perform private.log(fid, 'reply', rid, 'recorded');
  return rid;
end $$;

create function public.device_question_update(p_id uuid, p_status public.question_status) returns text
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); q public.questions;
begin
  select * into q from public.questions where id = p_id and family_id = fid for update;
  if q.id is null then raise exception 'no such question'; end if;
  if not (p_status = 'asked' and q.status in ('pending', 'asked')
       or p_status in ('pending', 'skipped') and q.status = 'asked') then
    raise exception 'question is %, it cannot become %', q.status, p_status;
  end if;
  update public.questions set status = p_status, asked_at = case when p_status = 'asked' then now() else asked_at end
    where id = p_id;
  if p_status = 'skipped' then perform private.log(fid, 'question', p_id, 'skipped', q.text); end if;
  return p_status::text;
end $$;

create function public.device_save_story(p_question_id uuid, p_path text, p_duration real, p_visibility text default 'family')
returns uuid language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); q public.questions; sid uuid;
begin
  if p_path not like fid::text || '/stories/%' then raise exception 'story audio must be in this family''s stories folder'; end if;
  select * into q from public.questions where id = p_question_id and family_id = fid for update;
  if q.id is null then raise exception 'no such question'; end if;
  insert into public.stories (family_id, question_id, title, asked_by, category, audio_path, duration_s, visibility)
    values (fid, q.id, q.text, q.asked_by, q.category, p_path, p_duration, coalesce(p_visibility, 'family'))
    returning id into sid;
  update public.questions set status = 'answered', answered_at = now() where id = q.id;
  perform private.log(fid, 'story', sid, 'answered', q.text);
  return sid;
end $$;

create function public.device_decide_change(p_id uuid, p_approved boolean) returns text
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); c public.rule_changes;
begin
  update public.rule_changes set status = case when p_approved then 'approved' else 'declined' end::public.change_status, decided_at = now()
    where id = p_id and family_id = fid and status = 'pending' returning * into c;
  if c.id is null then raise exception 'no pending change with that id'; end if;
  if p_approved and c.kind = 'approve_sender' then
    update public.rules set sender_approved = true, sender_approved_at = now(), updated_at = now() where family_id = fid;
  elsif p_approved and c.kind = 'enable_follow_invites' then
    update public.rules set follow_invites_enabled = true, updated_at = now() where family_id = fid;
  end if;
  perform private.log(fid, 'rule', c.id, c.status::text, c.summary);
  return c.status::text;
end $$;

create function public.device_send_help(p_said text default null) returns uuid
language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family(); hid uuid;
begin
  -- Saying it twice doesn't send twice.
  select id into hid from public.help_requests
    where family_id = fid and status in ('open', 'seen') and created_at > now() - interval '10 minutes'
    order by created_at desc limit 1;
  if hid is not null then return hid; end if;
  insert into public.help_requests (family_id, said) values (fid, left(p_said, 300)) returning id into hid;
  perform private.log(fid, 'help', hid, 'sent', p_said);
  return hid;
end $$;

create function public.device_help_spoken(p_id uuid) returns void
language sql security definer set search_path = '' as $$
  update public.help_requests set spoken_at = now() where id = p_id and family_id = private.device_family()
$$;

-- Only signed-in users may call RPCs; each one checks who it is for.
revoke execute on all functions in schema public from public, anon;
grant execute on all functions in schema public to authenticated;

-- ------------------------------------------------------------------ Realtime
alter publication supabase_realtime add table
  public.devices, public.messages, public.replies, public.questions, public.stories,
  public.rules, public.rule_changes, public.help_requests, public.activity;

-- ------------------------------------------------------------------ Storage
-- One private bucket. Paths: <family_id>/messages|replies|stories/<uuid>.<ext>
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('audio', 'audio', false, 10485760, array['audio/webm', 'audio/ogg', 'audio/mp4', 'audio/mpeg', 'audio/wav', 'audio/x-m4a', 'audio/aac'])
on conflict (id) do nothing;

create policy "family reads its audio" on storage.objects for select to authenticated using (
  bucket_id = 'audio' and (storage.foldername(name))[1] = private.family_id()::text
  and (
    private.is_device() or (storage.foldername(name))[2] <> 'stories'
    or exists (select 1 from public.stories s where s.audio_path = objects.name and s.visibility = 'family' and s.deleted_at is null)
  )
);

create policy "family uploads messages, Pupper uploads replies and stories" on storage.objects for insert to authenticated with check (
  bucket_id = 'audio' and (storage.foldername(name))[1] = private.family_id()::text
  and (
    private.is_owner() and (storage.foldername(name))[2] = 'messages'
    or private.is_device() and (storage.foldername(name))[2] in ('replies', 'stories')
  )
);

create policy "stories can be deleted by family or Pupper" on storage.objects for delete to authenticated using (
  bucket_id = 'audio' and (storage.foldername(name))[1] = private.family_id()::text
  and (storage.foldername(name))[2] = 'stories'
);
