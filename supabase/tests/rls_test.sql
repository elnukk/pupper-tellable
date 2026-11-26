-- RLS and RPC test. Runs as one DO block that impersonates users and always
-- ends with an exception, so every change rolls back: nothing is left behind.
-- Success prints: ERROR: ALL RLS CHECKS PASSED (n checks)
-- Run it in the SQL editor (or via the Supabase MCP execute_sql).
do $$
declare
  fam_a uuid := gen_random_uuid(); fam_b uuid := gen_random_uuid();
  dev_a uuid := gen_random_uuid(); stranger uuid := gen_random_uuid();
  fid_a uuid; fid_b uuid; code text; msg uuid; q uuid; st uuid; st_priv uuid; h1 uuid; h2 uuid; ch uuid;
  n int; inbox jsonb; failed boolean; checks int := 0;
begin
  insert into auth.users (id, aud, role, email, is_anonymous) values
    (fam_a, 'authenticated', 'authenticated', 'a@test.invalid', false),
    (fam_b, 'authenticated', 'authenticated', 'b@test.invalid', false),
    (dev_a, 'authenticated', 'authenticated', null, true),
    (stranger, 'authenticated', 'authenticated', null, true);

  -- ---- family A sets up, gets a pairing code
  perform set_config('request.jwt.claims', json_build_object('sub', fam_a, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  fid_a := public.create_family('Test family', 'Grandma');
  code := public.create_pairing_code();
  assert length(code) = 8, 'pairing code has 8 characters'; checks := checks + 1;
  begin perform public.create_family('again'); failed := false; exception when others then failed := true; end;
  assert failed, 'one family per account'; checks := checks + 1;
  reset role;

  -- ---- family B
  perform set_config('request.jwt.claims', json_build_object('sub', fam_b, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  fid_b := public.create_family('Other family');
  reset role;

  -- ---- an anonymous user can't make a family; a wrong code doesn't pair
  perform set_config('request.jwt.claims', json_build_object('sub', stranger, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  begin perform public.create_family('sneaky'); failed := false; exception when others then failed := true; end;
  assert failed, 'anonymous users cannot create a family'; checks := checks + 1;
  begin perform public.claim_device('WRONGCOD'); failed := false; exception when others then failed := true; end;
  assert failed, 'wrong pairing code is refused'; checks := checks + 1;
  select count(*) into n from public.families; assert n = 0, 'a stranger sees no families'; checks := checks + 1;
  begin perform public.device_inbox(); failed := false; exception when others then failed := true; end;
  assert failed, 'a stranger has no inbox'; checks := checks + 1;
  reset role;

  -- ---- Pupper pairs with A's code; the code then stops working
  perform set_config('request.jwt.claims', json_build_object('sub', dev_a, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  perform public.claim_device(lower(code), 'Pupper');
  inbox := public.device_inbox();
  assert inbox ->> 'family_name' = 'Test family', 'device sees its family'; checks := checks + 1;
  assert jsonb_array_length(inbox -> 'rule_changes') = 1, 'pairing asks Grandma to approve the family'; checks := checks + 1;
  ch := (inbox -> 'rule_changes' -> 0 ->> 'id')::uuid;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', stranger, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  begin perform public.claim_device(code); failed := false; exception when others then failed := true; end;
  assert failed, 'a pairing code works once'; checks := checks + 1;
  reset role;

  -- ---- A sends a message; B can't see it or send into A
  perform set_config('request.jwt.claims', json_build_object('sub', fam_a, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  insert into public.messages (family_id, sender_name, audio_path, duration_s)
    values (fid_a, 'Joe', fid_a || '/messages/m1.webm', 8) returning id into msg;
  begin
    insert into public.messages (family_id, audio_path, duration_s, status) values (fid_a, fid_a || '/messages/m2.webm', 8, 'delivered');
    failed := false; exception when others then failed := true; end;
  assert failed, 'family cannot insert a message as already delivered'; checks := checks + 1;
  begin
    insert into public.messages (family_id, audio_path, duration_s) values (fid_a, 'elsewhere/m3.webm', 8);
    failed := false; exception when others then failed := true; end;
  assert failed, 'message audio must be in the family folder'; checks := checks + 1;
  update public.messages set status = 'delivered' where id = msg;
  get diagnostics n = row_count; assert n = 0, 'family cannot fake a status'; checks := checks + 1;
  begin perform public.device_message_update(msg, 'offered'); failed := false; exception when others then failed := true; end;
  assert failed, 'family cannot call device RPCs'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', fam_b, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  select count(*) into n from public.messages; assert n = 0, 'B sees none of A''s messages'; checks := checks + 1;
  select count(*) into n from public.devices; assert n = 0, 'B sees none of A''s devices'; checks := checks + 1;
  begin
    insert into public.messages (family_id, audio_path, duration_s) values (fid_a, fid_a || '/messages/x.webm', 8);
    failed := false; exception when others then failed := true; end;
  assert failed, 'B cannot send into A'; checks := checks + 1;
  reset role;

  -- ---- Pupper: nothing offered before Grandma approves; then the offer lifecycle
  perform set_config('request.jwt.claims', json_build_object('sub', dev_a, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  inbox := public.device_inbox();
  assert jsonb_array_length(inbox -> 'messages') = 0, 'no messages before Grandma approves the family'; checks := checks + 1;
  perform public.device_decide_change(ch, true);
  inbox := public.device_inbox();
  assert jsonb_array_length(inbox -> 'messages') = 1, 'the message waits for her once approved'; checks := checks + 1;
  begin perform public.device_message_update(msg, 'playing'); failed := false; exception when others then failed := true; end;
  assert failed, 'cannot play before offering'; checks := checks + 1;
  perform public.device_message_update(msg, 'offered');
  perform public.device_message_update(msg, 'deferred', 'not now', 30);
  inbox := public.device_inbox();
  assert jsonb_array_length(inbox -> 'messages') = 0, 'a deferred message waits until its retry time'; checks := checks + 1;
  perform public.device_message_update(msg, 'offered');
  perform public.device_message_update(msg, 'playing');
  perform public.device_message_update(msg, 'delivered');
  begin perform public.device_message_update(msg, 'playing'); failed := false; exception when others then failed := true; end;
  assert failed, 'delivered is final'; checks := checks + 1;
  perform public.device_save_reply(msg, fid_a || '/replies/r1.m4a', 12);
  begin perform public.device_save_reply(msg, fid_b || '/replies/r1.m4a', 12); failed := false; exception when others then failed := true; end;
  assert failed, 'reply audio must be in its own family folder'; checks := checks + 1;
  reset role;

  -- ---- questions and stories, private stories, deletion
  perform set_config('request.jwt.claims', json_build_object('sub', fam_a, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  insert into public.questions (family_id, text, asked_by, category) values (fid_a, 'What was your first kitchen like?', 'Joe', 'recipes') returning id into q;
  select count(*) into n from public.replies; assert n = 1, 'family sees the reply'; checks := checks + 1;
  select count(*) into n from public.activity where outcome = 'delivered'; assert n = 1, 'delivery is in the activity log'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', dev_a, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  inbox := public.device_inbox();
  assert (inbox -> 'next_question' ->> 'id')::uuid = q, 'device gets the next question'; checks := checks + 1;
  perform public.device_question_update(q, 'asked');
  st := public.device_save_story(q, fid_a || '/stories/s1.m4a', 161);
  begin
    insert into public.questions (family_id, text) values (fid_a, 'device question');
    failed := false; exception when others then failed := true; end;
  assert failed, 'Pupper cannot add questions'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', fam_a, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  insert into public.questions (family_id, text) values (fid_a, 'Who taught you to swim?') returning id into q;
  select count(*) into n from public.stories; assert n = 1, 'family sees the story'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', dev_a, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  perform public.device_question_update(q, 'asked');
  st_priv := public.device_save_story(q, fid_a || '/stories/s2.m4a', 30, 'private');
  select count(*) into n from public.stories; assert n = 2, 'Pupper sees private stories too'; checks := checks + 1;
  h1 := public.device_send_help('Pupper, I need help');
  h2 := public.device_send_help('Pupper, I need help');
  assert h1 = h2, 'saying help twice sends one request'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', fam_a, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  select count(*) into n from public.stories; assert n = 1, 'family does not see the private story'; checks := checks + 1;
  assert public.delete_story(st, 'app') is not null, 'family deletes a story'; checks := checks + 1;
  select count(*) into n from public.stories; assert n = 0, 'a deleted story is gone'; checks := checks + 1;
  perform public.help_seen(h1);
  perform public.help_coming(h1);
  begin perform public.device_help_spoken(h1); failed := false; exception when others then failed := true; end;
  assert failed, 'family cannot mark help as spoken'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', fam_b, 'role', 'authenticated', 'is_anonymous', false)::text, true);
  set local role authenticated;
  select count(*) into n from public.help_requests; assert n = 0, 'B sees none of A''s help requests'; checks := checks + 1;
  assert public.delete_story(st_priv, 'app') is null, 'B cannot delete A''s story'; checks := checks + 1;
  reset role;

  perform set_config('request.jwt.claims', json_build_object('sub', dev_a, 'role', 'authenticated', 'is_anonymous', true)::text, true);
  set local role authenticated;
  inbox := public.device_inbox();
  assert (inbox -> 'help' -> 0 ->> 'help_coming')::boolean, 'Pupper learns help is coming'; checks := checks + 1;
  assert public.delete_story(st_priv, 'voice') is not null, 'Grandma deletes a story by voice'; checks := checks + 1;
  select count(*) into n from public.stories; assert n = 0, 'deleted stories are gone for Pupper too'; checks := checks + 1;
  reset role;

  raise exception 'ALL RLS CHECKS PASSED (% checks)', checks;
exception when others then
  if sqlerrm like 'ALL RLS%' then raise; end if;
  raise exception 'FAILED after % checks: %', checks, sqlerrm;
end $$;
