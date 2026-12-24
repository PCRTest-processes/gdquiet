-- GD Quiet's Supabase project: what the Discord bot may read (/mystats, /level, /leaderboard).
--
-- Two functions, each answering only when given the bot's secret (the Worker's BOT_DATA_SECRET;
-- only its SHA-256 is kept here, in a schema nobody else can read). Without the secret they
-- refuse, so the publishable key the app ships with can't read anyone's levels through them.
--   gdquiet_bot_levels(secret, discord_id)  one player's synced levels (or null: not signed in), and
--                                           whether they're on the leaderboard (for /profile)
--   gdquiet_bot_leaderboard(secret)         levels and demons beaten, only for players who turned
--                                           on "Show me on the leaderboard" in GD Quiet (their
--                                           user_metadata gdquiet_leaderboard = true)
-- Applied to the project as a migration; the secret's hash is set separately (not in this file):
--   insert into gdquiet_private.bot_secret (id, secret_sha256) values (1, '<sha256 hex>')
--     on conflict (id) do update set secret_sha256 = excluded.secret_sha256;

create schema if not exists gdquiet_private;
revoke all on schema gdquiet_private from public, anon, authenticated;

create table if not exists gdquiet_private.bot_secret (
  id            int primary key default 1 check (id = 1),
  secret_sha256 text not null
);
alter table gdquiet_private.bot_secret enable row level security;

create or replace function public.gdquiet_bot_levels(p_secret text, p_discord_id text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  uid uuid;
begin
  if not exists (select 1 from gdquiet_private.bot_secret
                 where secret_sha256 = encode(extensions.digest(coalesce(p_secret, ''), 'sha256'), 'hex')) then
    raise exception 'not allowed' using errcode = '42501';
  end if;
  select i.user_id into uid from auth.identities i
   where i.provider = 'discord' and i.provider_id = p_discord_id
   limit 1;
  if uid is null then
    return null;
  end if;
  return jsonb_build_object(
    'levels', coalesce((select s.levels from public.gdquiet_level_sync s where s.user_id = uid), '{}'::jsonb),
    'leaderboard', coalesce((select u.raw_user_meta_data->>'gdquiet_leaderboard' from auth.users u where u.id = uid), '') = 'true');
end
$$;

create or replace function public.gdquiet_bot_leaderboard(p_secret text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
begin
  if not exists (select 1 from gdquiet_private.bot_secret
                 where secret_sha256 = encode(extensions.digest(coalesce(p_secret, ''), 'sha256'), 'hex')) then
    raise exception 'not allowed' using errcode = '42501';
  end if;
  return coalesce((
    select jsonb_agg(t)
    from (
      select i.provider_id as discord_id,
             count(*) filter (where b.best >= 100) as beaten,
             count(*) filter (where b.best >= 100 and right(coalesce(l.value->>'difficulty', ''), 6) = '_demon') as demons
        from auth.users u
        join auth.identities i on i.user_id = u.id and i.provider = 'discord'
        join public.gdquiet_level_sync s on s.user_id = u.id
        cross join lateral jsonb_each(s.levels) l
        cross join lateral (
          select greatest(
                   case when jsonb_typeof(l.value->'gd_best') = 'number' then (l.value->>'gd_best')::numeric else 0 end,
                   case when jsonb_typeof(l.value->'best_percent') = 'number' then (l.value->>'best_percent')::numeric else 0 end
                 ) as best
        ) b
       where coalesce(u.raw_user_meta_data->>'gdquiet_leaderboard', '') = 'true'
       group by i.provider_id
       order by demons desc, beaten desc
       limit 25
    ) t
  ), '[]'::jsonb);
end
$$;

revoke all on function public.gdquiet_bot_levels(text, text) from public;
revoke all on function public.gdquiet_bot_leaderboard(text) from public;
grant execute on function public.gdquiet_bot_levels(text, text) to anon, authenticated;
grant execute on function public.gdquiet_bot_leaderboard(text) to anon, authenticated;
