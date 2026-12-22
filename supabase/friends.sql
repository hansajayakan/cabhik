-- CABHIK: fitur teman (Social). Jalankan SEKALI di Supabase > SQL Editor SETELAH xp_and_login.sql.
-- Aman diulang (idempotent).
--
-- Alur: A cari nama -> friend_request(B) -> baris 'pending' (A = requester, B = addressee).
--       B melihat permintaan masuk (titik merah di tombol Social) -> friend_respond(A, true/false).
--       Terima = status 'accepted'; tolak = baris dihapus (A boleh mengirim lagi nanti).
-- Klien TIDAK menyentuh tabel langsung: semua lewat fungsi di bawah (security definer, pakai auth.uid()).

create table if not exists public.friendships (
  requester uuid not null references public.profiles(id) on delete cascade,
  addressee uuid not null references public.profiles(id) on delete cascade,
  status text not null default 'pending' check (status in ('pending', 'accepted')),
  created_at timestamptz not null default now(),
  responded_at timestamptz,
  primary key (requester, addressee),
  check (requester <> addressee)
);
-- satu baris per pasangan, ke arah mana pun (A->B dan B->A tidak boleh dua-duanya ada)
create unique index if not exists friendships_pair_key
  on public.friendships (least(requester, addressee), greatest(requester, addressee));
create index if not exists friendships_addressee_idx on public.friendships (addressee);

alter table public.friendships enable row level security;
revoke all on public.friendships from anon, authenticated;

-- 1) Cari pemain berdasarkan sebagian nama (maks 10), beserta hubungannya denganku:
--    none | sent (aku sudah minta) | incoming (dia minta ke aku) | friend
create or replace function public.friend_search(p_q text)
returns table (id uuid, username text, rel text)
language sql
stable
security definer
set search_path = public
as $$
  select p.id, p.username,
         case
           when f.status = 'accepted' then 'friend'
           when f.requester = auth.uid() then 'sent'
           when f.addressee = auth.uid() then 'incoming'
           else 'none'
         end
  from public.profiles p
  left join public.friendships f
    on (f.requester = auth.uid() and f.addressee = p.id)
    or (f.addressee = auth.uid() and f.requester = p.id)
  where auth.uid() is not null
    and p.id <> auth.uid()
    and length(trim(p_q)) between 2 and 16
    and p.username ilike '%' || replace(replace(replace(trim(p_q), '\', '\\'), '%', '\%'), '_', '\_') || '%'
  order by (lower(p.username) = lower(trim(p_q))) desc, length(p.username), lower(p.username)
  limit 10;
$$;
revoke all on function public.friend_search(text) from public;
grant execute on function public.friend_search(text) to authenticated;

-- 2) Kirim permintaan pertemanan. Jika dia sudah lebih dulu meminta ke aku -> langsung jadi teman.
--    Hasil: 'sent' | 'friend'
create or replace function public.friend_request(p_target uuid)
returns text
language plpgsql
security definer
set search_path = public
as $$
declare
  me uuid := auth.uid();
  r public.friendships%rowtype;
begin
  if me is null then raise exception 'not authenticated'; end if;
  if p_target is null or p_target = me then raise exception 'Pemain tidak valid'; end if;
  if not exists (select 1 from public.profiles where id = p_target) then
    raise exception 'Pemain tidak ditemukan';
  end if;

  select * into r from public.friendships
  where (requester = me and addressee = p_target) or (requester = p_target and addressee = me);
  if found then
    if r.status = 'accepted' then return 'friend'; end if;
    if r.requester = me then return 'sent'; end if;
    update public.friendships set status = 'accepted', responded_at = now()
    where requester = p_target and addressee = me;
    return 'friend';
  end if;

  if (select count(*) from public.friendships where requester = me and status = 'pending') >= 50 then
    raise exception 'Terlalu banyak permintaan yang belum dijawab';
  end if;
  insert into public.friendships (requester, addressee) values (me, p_target)
  on conflict do nothing;
  return 'sent';
end;
$$;
revoke all on function public.friend_request(uuid) from public;
grant execute on function public.friend_request(uuid) to authenticated;

-- 3) Jawab permintaan yang MASUK ke aku dari p_other. Hasil: 'friend' | 'rejected' | 'none' (sudah tidak ada)
create or replace function public.friend_respond(p_other uuid, p_accept boolean)
returns text
language plpgsql
security definer
set search_path = public
as $$
declare
  me uuid := auth.uid();
begin
  if me is null then raise exception 'not authenticated'; end if;
  if p_accept then
    update public.friendships set status = 'accepted', responded_at = now()
    where requester = p_other and addressee = me and status = 'pending';
    if found then return 'friend'; end if;
  else
    delete from public.friendships
    where requester = p_other and addressee = me and status = 'pending';
    if found then return 'rejected'; end if;
  end if;
  return 'none';
end;
$$;
revoke all on function public.friend_respond(uuid, boolean) from public;
grant execute on function public.friend_respond(uuid, boolean) to authenticated;

-- 4) Daftar teman + permintaan masuk/keluar milikku. rel: friend | incoming | sent
create or replace function public.friend_list()
returns table (id uuid, username text, rel text)
language sql
stable
security definer
set search_path = public
as $$
  select p.id, p.username,
         case
           when f.status = 'accepted' then 'friend'
           when f.requester = auth.uid() then 'sent'
           else 'incoming'
         end
  from public.friendships f
  join public.profiles p
    on p.id = case when f.requester = auth.uid() then f.addressee else f.requester end
  where auth.uid() is not null
    and auth.uid() in (f.requester, f.addressee)
  order by lower(p.username);
$$;
revoke all on function public.friend_list() from public;
grant execute on function public.friend_list() to authenticated;
