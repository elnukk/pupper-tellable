-- Audit log test: append-only for everyone, family sees only message-status rows,
-- rules edits bump the version, a family delete still cascades. Always rolls back.
-- Success prints: ERROR: ALL AUDIT CHECKS PASSED (8 checks)
do $$
declare fam uuid := gen_random_uuid(); dev uuid := gen_random_uuid(); fid uuid; code text; n int; failed boolean; checks int := 0;
begin
  insert into auth.users (id, aud, role, email, is_anonymous) values (fam,'authenticated','authenticated','p@test.invalid',false),(dev,'authenticated','authenticated',null,true);
  perform set_config('request.jwt.claims', json_build_object('sub', fam, 'role','authenticated','is_anonymous',false)::text, true);
  set local role authenticated;
  fid := public.create_family('Audit test'); code := public.create_pairing_code();
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', dev, 'role','authenticated','is_anonymous',true)::text, true);
  set local role authenticated;
  perform public.claim_device(code);
  perform public.device_audit('GRANDMA_VOICE','delete_story','story=ab12','DENY','UNTRUSTED_ORIGIN',null,1,'{}','story',gen_random_uuid());
  perform public.device_audit('GRANDMA_VOICE','offer_message','message=cd34','ASK_GRANDMA','ASK_CONSENT',null,1,'{}','message',gen_random_uuid());
  assert (public.device_policy_state() ->> 'offers_today')::int = 1, 'offers today counted'; checks := checks + 1;
  reset role;
  begin update public.policy_audit set decision = 'ALLOW'; failed := false; exception when others then failed := true; end;
  assert failed, 'even the table owner cannot update the audit log'; checks := checks + 1;
  begin delete from public.policy_audit where family_id = fid; failed := false; exception when others then failed := true; end;
  assert failed, 'even the table owner cannot delete audit rows'; checks := checks + 1;
  perform set_config('request.jwt.claims', json_build_object('sub', fam, 'role','authenticated','is_anonymous',false)::text, true);
  set local role authenticated;
  select count(*) into n from public.policy_audit; assert n = 1, 'family sees only its message-status row'; checks := checks + 1;
  begin perform public.device_audit('GRANDMA_VOICE','x','','ALLOW','OK',null,1,'{}',null,null); failed := false; exception when others then failed := true; end;
  assert failed, 'family cannot write audit rows'; checks := checks + 1;
  update public.rules set follow_invites_enabled = true; get diagnostics n = row_count;
  assert n = 0, 'family cannot edit rules directly'; checks := checks + 1;
  reset role;
  update public.rules set quiet_start = '21:00' where family_id = fid;
  assert (select rules_version from public.rules where family_id = fid) = 2, 'rule edits bump the version'; checks := checks + 1;
  delete from public.families where id = fid;
  assert not exists (select 1 from public.policy_audit where family_id = fid), 'deleting a family cascades through the audit log'; checks := checks + 1;
  raise exception 'ALL AUDIT CHECKS PASSED (% checks)', checks;
exception when others then
  if sqlerrm like 'ALL AUDIT%' then raise; end if;
  raise exception 'FAILED after % checks: %', checks, sqlerrm;
end $$;
