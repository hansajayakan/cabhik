-- CABHIK: login pakai nama ATAU email, ganti nama, XP & level.
-- Jalankan SEKALI di Supabase > SQL Editor. Aman diulang (idempotent).

-- 1) Pastikan tiap profil punya baris player_stats
insert into public.player_stats (id)
select id from public.profiles
on conflict (id) do nothing;

-- 2) Nama unik tanpa membedakan huruf besar/kecil (gagal bila sudah ada dua nama kembar beda huruf: ganti salah satu dulu)
create unique index if not exists profiles_username_lower_key on public.profiles (lower(username));

-- 3) Format nama baru (tidak memeriksa baris lama)
alter table public.profiles drop constraint if exists profiles_username_fmt;
alter table public.profiles add constraint profiles_username_fmt
  check (username ~ '^[A-Za-z0-9_]{3,16}$') not valid;

-- 4) Login dengan nama: ubah nama -> email. (Fungsi ini bisa dipanggil tanpa login; hanya mengembalikan
--    email milik nama yang diminta. Jika tidak mau membuka itu, batalkan langkah ini: login tetap bisa dengan email.)
create or replace function public.email_for_login(p_name text)
returns text
language sql
security definer
set search_path = public, auth
as $$
  select u.email::text
  from public.profiles p
  join auth.users u on u.id = p.id
  where lower(p.username) = lower(trim(p_name))
  limit 1;
$$;
revoke all on function public.email_for_login(text) from public;
grant execute on function public.email_for_login(text) to anon, authenticated;

-- 5) XP & koin: dicatat per game (satu klaim per pemain per game), batas maksimal per klaim,
--    level dihitung di server. Aturan level: dari level L ke L+1 butuh 100 + 40*(L-1) XP.
create table if not exists public.xp_log (
  user_id uuid not null references public.profiles(id) on delete cascade,
  game_id text not null,
  xp integer not null,
  coins integer not null default 0,
  won boolean not null default false,
  created_at timestamptz not null default now(),
  primary key (user_id, game_id)
);
alter table public.xp_log enable row level security;
drop policy if exists xp_log_select_own on public.xp_log;
create policy xp_log_select_own on public.xp_log for select using (auth.uid() = user_id);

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

-- 6) Kunci: klien TIDAK boleh mengubah player_stats langsung (hanya lewat award_xp).
drop policy if exists player_stats_update_own on public.player_stats;
drop policy if exists "User dapat mengupdate statistik sendiri" on public.player_stats;
revoke update, insert, delete on public.player_stats from anon, authenticated;
