-- CABHIK: Shop skin karakter. Jalankan SEKALI di Supabase > SQL Editor SETELAH xp_and_login.sql.
-- Aman diulang (idempotent).
--
-- Harga ditentukan di SERVER (tabel shop_skins); klien hanya menampilkan. Pembelian lewat buy_skin():
-- baris koin dikunci (FOR UPDATE), saldo dicek, koin dipotong, kepemilikan dicatat -- satu transaksi,
-- jadi klik ganda / dua tab tidak bisa memotong koin dua kali atau membeli dengan saldo minus.
-- Skin yang dipakai per role disimpan di player_loadout (ikut ke perangkat lain).

-- 1) Katalog (SAMAKAN dengan core/shop.py: CATALOG). Ubah harga cukup di sini + di CATALOG.
create table if not exists public.shop_skins (
  id text primary key,
  role text not null,
  price integer not null check (price >= 0)
);
insert into public.shop_skins (id, role, price) values
  ('villager_merah',   'villager',  2000),
  ('seer_putih',       'seer',      3000),
  ('bodyguard_jawara', 'bodyguard', 3000),
  ('hunter_rimba',     'hunter',    3000),
  ('mayor_beskap',     'mayor',     3000),
  ('cindaku_bodas',    'cindaku',   5000)
on conflict (id) do update set role = excluded.role, price = excluded.price;

create table if not exists public.player_skins (
  user_id uuid not null references public.profiles(id) on delete cascade,
  skin_id text not null references public.shop_skins(id) on delete cascade,
  price_paid integer not null default 0,
  bought_at timestamptz not null default now(),
  primary key (user_id, skin_id)
);

create table if not exists public.player_loadout (
  user_id uuid not null references public.profiles(id) on delete cascade,
  role text not null,
  skin_id text not null references public.shop_skins(id) on delete cascade,
  primary key (user_id, role)
);

alter table public.shop_skins enable row level security;
alter table public.player_skins enable row level security;
alter table public.player_loadout enable row level security;
revoke all on public.shop_skins, public.player_skins, public.player_loadout from anon, authenticated;

-- 2) Keadaan shop milikku: {"coins", "owned": [skin_id], "equipped": {role: skin_id}, "prices": {skin_id: harga}}
create or replace function public.shop_state()
returns json
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
begin
  if uid is null then raise exception 'not authenticated'; end if;
  return json_build_object(
    'coins', coalesce((select coins from public.player_stats where id = uid), 0),
    'owned', coalesce((select json_agg(skin_id order by skin_id) from public.player_skins where user_id = uid), '[]'::json),
    'equipped', coalesce((select json_object_agg(role, skin_id) from public.player_loadout where user_id = uid), '{}'::json),
    'prices', coalesce((select json_object_agg(id, price) from public.shop_skins), '{}'::json)
  );
end;
$$;
revoke all on function public.shop_state() from public;
grant execute on function public.shop_state() to authenticated;

-- 3) Beli skin (langsung dipakai). Hasil: shop_state() terbaru.
create or replace function public.buy_skin(p_skin text)
returns json
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
  s public.shop_skins%rowtype;
  bal integer;
begin
  if uid is null then raise exception 'not authenticated'; end if;
  select * into s from public.shop_skins where id = p_skin;
  if not found then raise exception 'Skin tidak ditemukan'; end if;

  insert into public.player_stats (id) values (uid) on conflict (id) do nothing;
  select coins into bal from public.player_stats where id = uid for update;     -- kunci saldo sampai transaksi selesai

  if exists (select 1 from public.player_skins where user_id = uid and skin_id = s.id) then
    raise exception 'Skin ini sudah kamu miliki';
  end if;
  if coalesce(bal, 0) < s.price then
    raise exception 'Koin tidak cukup';
  end if;

  update public.player_stats set coins = coins - s.price where id = uid;
  insert into public.player_skins (user_id, skin_id, price_paid) values (uid, s.id, s.price);
  insert into public.player_loadout (user_id, role, skin_id) values (uid, s.role, s.id)
  on conflict (user_id, role) do update set skin_id = excluded.skin_id;
  return public.shop_state();
end;
$$;
revoke all on function public.buy_skin(text) from public;
grant execute on function public.buy_skin(text) to authenticated;

-- 4) Pakai skin untuk satu role. p_skin kosong/null = kembali ke skin default. Hasil: shop_state().
create or replace function public.equip_skin(p_role text, p_skin text)
returns json
language plpgsql
security definer
set search_path = public
as $$
declare
  uid uuid := auth.uid();
begin
  if uid is null then raise exception 'not authenticated'; end if;
  if p_skin is null or p_skin = '' then
    delete from public.player_loadout where user_id = uid and role = p_role;
    return public.shop_state();
  end if;
  if not exists (select 1 from public.shop_skins where id = p_skin and role = p_role) then
    raise exception 'Skin tidak cocok dengan role ini';
  end if;
  if not exists (select 1 from public.player_skins where user_id = uid and skin_id = p_skin) then
    raise exception 'Skin ini belum kamu beli';
  end if;
  insert into public.player_loadout (user_id, role, skin_id) values (uid, p_role, p_skin)
  on conflict (user_id, role) do update set skin_id = excluded.skin_id;
  return public.shop_state();
end;
$$;
revoke all on function public.equip_skin(text, text) from public;
grant execute on function public.equip_skin(text, text) to authenticated;
