-- Starter questions (Questions screen, "Or pick a starter"). Safe to run twice.
insert into public.starter_questions (text, category) values
  ('How did you learn to cook your best dish?', 'recipes'),
  ('What was your first kitchen like?', 'recipes'),
  ('What did your family eat on holidays?', 'recipes'),
  ('What did you do for fun as a child?', 'childhood'),
  ('What was your street like when you were little?', 'childhood'),
  ('Who was your best friend at school?', 'childhood'),
  ('Teach us a song you remember', 'songs'),
  ('What was your favorite song growing up?', 'songs'),
  ('What music did you dance to when you were young?', 'songs')
on conflict (text) do nothing;
