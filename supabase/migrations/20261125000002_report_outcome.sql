-- report_outcome: terminal outcomes that have no row of their own to update
-- (a reply that was interrupted, a recording with no speech, a story she
-- stopped). Pupper only; outcomes from a fixed list.
create function public.device_report_outcome(p_kind text, p_ref uuid, p_outcome text, p_detail text default null)
returns void language plpgsql security definer set search_path = '' as $$
declare fid uuid := private.device_family();
begin
  if p_kind not in ('message', 'reply', 'question', 'story', 'help', 'rule', 'device') then
    raise exception 'unknown kind %', p_kind;
  end if;
  if p_outcome not in ('interrupted', 'failed', 'nothing_heard', 'played', 'cancelled') then
    raise exception 'unknown outcome %', p_outcome;
  end if;
  perform private.log(fid, p_kind, p_ref, p_outcome, left(p_detail, 300));
end $$;

revoke execute on function public.device_report_outcome(text, uuid, text, text) from public, anon;
grant execute on function public.device_report_outcome(text, uuid, text, text) to authenticated;
