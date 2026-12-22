-- CABHIK: tambah KOIN akhir game. Jalankan SEKALI di Supabase > SQL Editor SETELAH xp_and_login.sql.
-- (Jika xp_and_login.sql versi terbaru baru dijalankan, file ini tidak perlu.)
alter table public.xp_log add column if not exists coins integer not null default 0;

-- ganti fungsi lama (3 argumen) dengan versi yang juga menambah koin (maks 8000 per game)
drop function if exists public.award_xp(text, integer, boolean);
create or replace function public.award_xp(p_game text, p_xp integer, p_win boolean default false, p_coins integer default 0)
returns json
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
  total integer;
  tcoins integer;
  lvl integer := 1;
  need integer;
begin
  if uid is null then raise exception 'not authenticated'; end if;
  if p_xp is null or p_xp < 0 or p_xp > 300 then raise exception 'xp out of range'; end if;
  if p_coins is null or p_coins < 0 or p_coins > 8000 then raise exception 'coins out of range'; end if;
  if p_game is null or length(p_game) < 3 or length(p_game) > 80 then raise exception 'bad game id'; end if;

  begin
    insert into public.xp_log (user_id, game_id, xp, coins, won) values (uid, p_game, p_xp, p_coins, coalesce(p_win, false));
  exception when unique_violation then
    -- sudah pernah diklaim untuk game ini: kembalikan keadaan saat ini
    select xp, level, coins into total, lvl, tcoins from public.player_stats where id = uid;
    return json_build_object('xp', coalesce(total, 0), 'level', coalesce(lvl, 1), 'coins', coalesce(tcoins, 0), 'dup', true);
  end;

  insert into public.player_stats (id, xp, coins, total_matches, total_wins)
  values (uid, p_xp, p_coins, 1, case when p_win then 1 else 0 end)
  on conflict (id) do update
    set xp = public.player_stats.xp + excluded.xp,
        coins = public.player_stats.coins + excluded.coins,
        total_matches = public.player_stats.total_matches + 1,
        total_wins = public.player_stats.total_wins + excluded.total_wins
  returning xp, coins into total, tcoins;

  need := 100;
  while total >= need loop
    total := total - need;
    lvl := lvl + 1;
    need := 100 + 40 * (lvl - 1);
  end loop;
  update public.player_stats set level = lvl where id = uid;
  select xp into total from public.player_stats where id = uid;
  return json_build_object('xp', total, 'level', lvl, 'coins', tcoins, 'dup', false);
end;
$$;
revoke all on function public.award_xp(text, integer, boolean, integer) from public;
grant execute on function public.award_xp(text, integer, boolean, integer) to authenticated;
