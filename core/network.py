import asyncio
import time

from . import sprites, web_bridge

IS_WEB = web_bridge.IS_WEB

# supabase-py (+ realtime-py, websockets, httpx) hanya diimpor di desktop.
# Di web sengaja TIDAK diimpor sama sekali: paketnya berat, bergantung pada
# raw socket yang tidak tersedia di WASM, dan realtime-nya kita gantikan
# lewat supabase-js di browser (lihat web/game_bridge.js).
if not IS_WEB:
    acreate_client = __import__("supabase", fromlist=["acreate_client"]).acreate_client
    RealtimeSubscribeStates = __import__("realtime", fromlist=["RealtimeSubscribeStates"]).RealtimeSubscribeStates


class NetworkManager:
    def __init__(self, url, key, room_id="desa_cindaku_01"):
        self.url = url
        self.key = key
        self.room_id = room_id

        self.client = None
        self.channel = None
        self.other_players = {}
        self.my_id = None
        self._events = []          # event alur game (desktop)
        self.duplicate_seen = 0.0  # kapan terakhir terdeteksi akun yang sama aktif di tempat lain

    async def connect(self, username):
        if IS_WEB:
            self.my_id = f"user_{username}"
            web_bridge.join_room(username, self.room_id)
            # Sentinel truthy: player.py cuma mengecek `if network.channel:`
            # sebelum mengirim posisi, tidak butuh objek channel sungguhan.
            self.channel = "web-bridge"
            print(f"[web] Bergabung ke room {self.room_id} sebagai {username}")
            return True

        # --- jalur desktop (asli, tidak diubah) ---
        try:
            self.client = await acreate_client(self.url, self.key)
        except Exception as e:
            print(f"Gagal terhubung: {e}")
            self.client = None
            return False

        print(f"Menghubungkan {username} ke Supabase Realtime...")
        self.channel = self.client.channel(f'room_{self.room_id}')

        def handle_player_move(payload):
            data = payload.get("payload", payload) if isinstance(payload, dict) else {}
            self._apply_incoming(data)

        self.channel.on_broadcast("player_move", handle_player_move)

        def handle_game_event(payload):
            data = payload.get("payload", payload) if isinstance(payload, dict) else {}
            self._events.append(data)

        self.channel.on_broadcast("game_event", handle_game_event)

        def handle_subscribe_status(status, err):
            if status == RealtimeSubscribeStates.SUBSCRIBED:
                print("Terhubung ke Room!")

        await self.channel.subscribe(handle_subscribe_status)
        return True

    def _apply_incoming(self, data):
        """Dipakai oleh jalur desktop (callback realtime-py) MAUPUN
        jalur web (hasil poll_web_incoming), supaya format other_players
        selalu konsisten di kedua platform."""
        p_id = data.get("id")
        if p_id and p_id == self.my_id:
            # pesan dengan id-ku datang dari luar = akun yang sama aktif di tab/perangkat lain
            # Satu paket nyasar (mis. tab lama yang masih terbuka di latar belakang) bukan duplikat sungguhan:
            # baru dianggap duplikat bila berulang >= 3 kali dalam 10 detik (heartbeat tab lain tiap <= 3 dtk).
            now = time.time()
            self._dup_hits = [t for t in getattr(self, "_dup_hits", []) if now - t < 10.0] + [now]
            if len(self._dup_hits) >= 3:
                self.duplicate_seen = now
            return
        if not p_id:
            return

        # Pemain menekan Exit: hapus dari layar sekarang juga
        # (tanpa ini sprite-nya masih tampil ~15 detik sampai timeout).
        # (JANGAN pakai "left": status itu sudah dipakai sebagai arah gerak ke kiri.)
        if data.get("status") == "exit":
            self.other_players.pop(p_id, None)
            return

        jumped = bool(data.get("jump"))
        sk = data.get("sk")
        if p_id not in self.other_players:
            self.other_players[p_id] = {
                "current_x": data.get("x"), "current_y": data.get("y"),
                "target_x": data.get("x"), "target_y": data.get("y"),
                "status": data.get("status"), "username": data.get("username"),
                "role": data.get("role", "villager"),
                "scene": data.get("scene", "village"),
                "ghost": bool(data.get("ghost", False)),
                "skins": sprites.decode_skins(sk),
                "skins_code": sk or "",
                "last_update": time.time()
            }
            if jumped:
                self.other_players[p_id]["jump_t0"] = time.time()
        else:
            if sk is not None and sk != self.other_players[p_id].get("skins_code"):
                self.other_players[p_id]["skins"] = sprites.decode_skins(sk)       # diurai hanya bila berubah
                self.other_players[p_id]["skins_code"] = sk
            scene = data.get("scene", "village")
            if scene != self.other_players[p_id].get("scene", "village"):
                # pindah scene (masuk/keluar rumah): langsung lompat, jangan meluncur antar peta
                self.other_players[p_id]["current_x"] = data.get("x")
                self.other_players[p_id]["current_y"] = data.get("y")
            self.other_players[p_id]["scene"] = scene
            self.other_players[p_id]["ghost"] = bool(data.get("ghost", False))
            self.other_players[p_id]["target_x"] = data.get("x")
            self.other_players[p_id]["target_y"] = data.get("y")
            self.other_players[p_id]["status"] = data.get("status")
            self.other_players[p_id]["role"] = data.get("role", "villager")
            self.other_players[p_id]["last_update"] = time.time()
            if jumped and time.time() - self.other_players[p_id].get("jump_t0", 0.0) > 0.6:
                self.other_players[p_id]["jump_t0"] = time.time()      # animasi lompat di layar kita

    def poll_web_incoming(self):
        """Panggil ini SEKALI PER FRAME dari game loop (aman dipanggil di
        desktop juga karena langsung return kalau bukan web)."""
        if not IS_WEB:
            return
        for data in web_bridge.poll_incoming():
            self._apply_incoming(data)

    def send_event(self, payload):
        """Siarkan event alur game ke semua pemain lain di room."""
        if not self.channel:
            return
        if IS_WEB:
            web_bridge.send_event(payload)
            return

        async def _go():
            try:
                await self.channel.send_broadcast("game_event", payload)
            except Exception:
                pass
        asyncio.create_task(_go())

    def poll_events(self):
        if IS_WEB:
            return web_bridge.poll_events()
        out, self._events = self._events, []
        return out

    def send_position(self, player_id, username, x, y, status, role, scene="village", ghost=False, jump=False,
                      skins=""):
        """skins = string ringkas dari sprites.encode_skins (kosong = semua default)."""
        if not self.channel or not self.my_id:
            return

        if IS_WEB:
            web_bridge.send_position({
                "id": player_id, "username": username,
                "x": x, "y": y, "status": status, "role": role, "scene": scene,
                "ghost": ghost, "jump": 1 if jump else 0, "sk": skins or ""
            })
            return

        asyncio.create_task(
            self._send_position_async(player_id, username, x, y, status, role, scene, ghost, jump, skins)
        )

    async def _send_position_async(self, player_id, username, x, y, status, role, scene="village", ghost=False,
                                   jump=False, skins=""):
        try:
            await self.channel.send_broadcast(
                "player_move",
                {
                    "id": player_id,
                    "username": username,
                    "x": x,
                    "y": y,
                    "status": status,
                    "role": role,
                    "scene": scene,
                    "ghost": ghost,
                    "jump": 1 if jump else 0,
                    "sk": skins or ""
                }
            )
        except Exception:
            pass

    async def disconnect(self):
        if IS_WEB:
            web_bridge.leave_room()
            return
        if self.client and self.channel:
            await self.client.remove_channel(self.channel)