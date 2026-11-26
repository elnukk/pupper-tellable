-- The family app subscribes to families too (name changes). Realtime rejects a
-- whole channel if any of its tables is missing from the publication.
alter publication supabase_realtime add table public.families;
