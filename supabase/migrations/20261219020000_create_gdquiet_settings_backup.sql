-- Applied to the "gdquiet" Supabase project on 2026-12-19.
-- One row per user: their GD Quiet settings (without anything tied to one PC), so a new
-- PC can get them back after signing in with Discord. Levels sync separately
-- (gdquiet_level_sync).
create table public.gdquiet_settings_backup (
  user_id uuid primary key default auth.uid() references auth.users (id) on delete cascade,
  settings jsonb not null default '{}'::jsonb,
  app_version text not null default '',
  saved_at timestamptz not null default now(),
  constraint gdquiet_settings_backup_settings_is_object check (jsonb_typeof(settings) = 'object'),
  constraint gdquiet_settings_backup_size_limit check (pg_column_size(settings) < 1000000),
  constraint gdquiet_settings_backup_version_length check (char_length(app_version) <= 40)
);

comment on table public.gdquiet_settings_backup is 'GD Quiet settings per user (minus sign-ins, devices and IDs tied to one PC), backed up online to restore on another PC.';

alter table public.gdquiet_settings_backup enable row level security;

create policy "gdquiet_settings_backup_select_own" on public.gdquiet_settings_backup
  for select to authenticated using ((select auth.uid()) = user_id);

create policy "gdquiet_settings_backup_insert_own" on public.gdquiet_settings_backup
  for insert to authenticated with check ((select auth.uid()) = user_id);

create policy "gdquiet_settings_backup_update_own" on public.gdquiet_settings_backup
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

create policy "gdquiet_settings_backup_delete_own" on public.gdquiet_settings_backup
  for delete to authenticated using ((select auth.uid()) = user_id);

revoke all on public.gdquiet_settings_backup from anon;
grant select, insert, update, delete on public.gdquiet_settings_backup to authenticated;
