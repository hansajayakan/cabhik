import pygame

from . import sprites

JUMP_DUR = 0.42          # detik di udara
JUMP_H = 16              # tinggi lompatan (px dunia)
JUMP_COOLDOWN = 0.12     # jeda sebelum bisa lompat lagi
JUMP_MULT_HIGH = 1.8
THIN_OBSTACLE = 20       # rintangan setipis ini (pagar) bisa dilompati bila punya fx "jump" (lompatan tinggi)


def jump_z(t, height=JUMP_H):
    """Tinggi (px) pada waktu t detik sejak lompat: parabola 0 -> height -> 0 selama JUMP_DUR."""
    f = max(0.0, min(1.0, t / JUMP_DUR))
    return 4.0 * height * f * (1.0 - f)


class Player(pygame.sprite.Sprite):
    """Pemain lokal.

    Posisi dasar = TELAPAK KAKI. Hitbox (kotak kecil di kaki) dipakai untuk tabrakan,
    `rect` (kotak gambar) selalu disusun dari hitbox lewat sync_rect().
    (x, y) di konstruktor = titik kaki (tengah-bawah); posisi awal sebenarnya ditentukan
    GameMap.place_player().
    """

    def __init__(self, x, y, network_manager=None, role="villager", skins=None):
        super().__init__()
        self.network_manager = network_manager
        self.role = role
        # skin yang dipakai per role ({role: skin_id}, dari Shop). Dikirim ke pemain lain bersama posisi;
        # tiap pemain menggambar skin untuk TAMPILAN yang ia lihat (role asli tetap rahasia).
        self.skins = {r: s for r, s in (skins or {}).items() if sprites.skin_for(r, skins) == s}
        self.skins_code = sprites.encode_skins(self.skins)

        self.sheet = sprites.get(role, self.skins.get(role))
        self.status = "right"
        self.facing = "right"
        self.frame_index = 0.0
        self.image = self.sheet.idle_frame(self.facing)
        self.rect = self.image.get_rect()

        self.hitbox = pygame.Rect(0, 0, sprites.HITBOX_W, sprites.HITBOX_H)
        self.hitbox.midbottom = (int(x), int(y))
        self.sync_rect()

        self.speed = 4                      # px per frame pada 60 FPS (diskalakan dengan dt di move)
        self.pos = pygame.math.Vector2(self.hitbox.topleft)
        self.last_send_time = 0
        self.last_status = "idle"
        self.ghost = False                  # True = sudah mati, jadi hantu (bebas tembus, hanya terlihat hantu lain)
        self.scene = "village"              # "village" atau "house" (dikirim ke pemain lain)
        self.jump_t = None                  # detik sejak mulai lompat (None = di tanah)
        self.jump_cd = 0.0
        self.z = 0.0                        # tinggi lompatan sekarang (px); hanya visual, hitbox tetap di tanah
        self.speed_mult = 1.0               # quest sampingan: lari cepat
        self.high_jump = False              # quest sampingan: lompatan tinggi
        self.no_jump = ()                   # rintangan (x,y,w,h) yang tidak boleh dilompati walau tipis (dari peta)
        self.jump_sent = False
        self._safe = self.hitbox.topleft    # posisi aman terakhir (untuk mendarat dari lompatan tinggi)

    # ------------------------------------------------------------------
    def set_scene(self, scene):
        """Ganti scene dan paksa kirim posisi berikutnya, supaya pemain lain langsung tahu."""
        self.scene = scene
        self.last_status = None

    def set_ghost(self, value):
        if value != self.ghost:
            self.ghost = value
            self.last_status = None         # paksa kirim agar pemain lain langsung tahu

    def try_jump(self):
        """Mulai lompat bila sedang di tanah. Return True bila lompat dimulai."""
        if self.jump_t is not None or self.jump_cd > 0:
            return False
        self.jump_t = 0.0
        self.last_status = None             # paksa kirim posisi (bawa penanda lompat) ke pemain lain
        return True

    @property
    def jump_height(self):
        return JUMP_H * (JUMP_MULT_HIGH if self.high_jump else 1.0)

    def sync_rect(self):
        """Susun kotak gambar dari hitbox: telapak kaki di bawah-tengah hitbox."""
        self.rect.size = self.image.get_size()
        self.rect.bottom = self.hitbox.bottom
        self.rect.left = self.hitbox.centerx - self.sheet.anchor[self.facing]

    def move(self, keys, obstacles, map_width, map_height, dt=None, axis=None):
        """axis = (ax, ay) dari joystick sentuh (-1..1) atau None."""
        dt = (1 / 60.0) if dt is None else dt
        step = self.speed * self.speed_mult * dt * 60.0       # kecepatan per detik, sama di semua FPS
        all_obstacles = obstacles
        # lompat: hanya visual; lompatan tinggi boleh melewati rintangan tipis (pagar) selagi di udara
        if self.jump_cd > 0:
            self.jump_cd = max(0.0, self.jump_cd - dt)
        if self.jump_t is not None:
            self.jump_t += dt
            if self.jump_t >= JUMP_DUR:
                self.jump_t, self.z, self.jump_cd = None, 0.0, JUMP_COOLDOWN
            else:
                self.z = jump_z(self.jump_t, self.jump_height)
                if self.high_jump and self.z >= 9:
                    solid = self.no_jump
                    obstacles = [o for o in obstacles if min(o.w, o.h) > THIN_OBSTACLE or tuple(o) in solid]

        direction = pygame.math.Vector2(0, 0)
        is_moving = False

        if keys[pygame.K_LEFT] or keys[pygame.K_a]:
            direction.x = -1
            self.status = "left"
            self.facing = "left"
            is_moving = True
        elif keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            direction.x = 1
            self.status = "right"
            self.facing = "right"
            is_moving = True

        if keys[pygame.K_UP] or keys[pygame.K_w]:
            direction.y = -1
            self.status = "up"
            is_moving = True
        elif keys[pygame.K_DOWN] or keys[pygame.K_s]:
            direction.y = 1
            self.status = "down"
            is_moving = True

        if axis is not None and (axis[0] * axis[0] + axis[1] * axis[1]) > 0.04:
            direction = pygame.math.Vector2(axis[0], axis[1])
            is_moving = True
            if abs(direction.x) >= abs(direction.y):
                self.status = self.facing = "right" if direction.x > 0 else "left"
            else:
                self.status = "down" if direction.y > 0 else "up"
            if direction.magnitude() > 1:
                direction = direction.normalize()
        elif direction.magnitude() > 0:
            direction = direction.normalize()

        self.pos.x += direction.x * step
        self.hitbox.x = round(self.pos.x)
        self.check_collision(obstacles, 'horizontal', direction)

        if self.hitbox.left < 0:
            self.hitbox.left = 0
            self.pos.x = self.hitbox.x
        elif self.hitbox.right > map_width:
            self.hitbox.right = map_width
            self.pos.x = self.hitbox.x

        self.pos.y += direction.y * step
        self.hitbox.y = round(self.pos.y)
        self.check_collision(obstacles, 'vertical', direction)

        if self.hitbox.top < 0:
            self.hitbox.top = 0
            self.pos.y = self.hitbox.y
        elif self.hitbox.bottom > map_height:
            self.hitbox.bottom = map_height
            self.pos.y = self.hitbox.y

        # mendarat di dalam rintangan (dari lompatan tinggi): kembali ke titik aman terakhir
        if self.jump_t is None:
            if self.hitbox.collidelist(all_obstacles) != -1:
                self.hitbox.topleft = self._safe
                self.pos.update(self.hitbox.topleft)
            else:
                self._safe = self.hitbox.topleft

        # animasi (berbasis waktu)
        if is_moving:
            self.frame_index = (self.frame_index + sprites.ANIM_FPS * dt) % len(self.sheet.frames(self.facing))
            self.image = self.sheet.frame(self.facing, self.frame_index)
        else:
            self.frame_index = 0.0
            self.image = self.sheet.idle_frame(self.facing)
        self.sync_rect()

        # ==========================================================
        # KIRIM POSISI KE JARINGAN: titik KAKI (tengah-bawah hitbox)
        #   - Status berubah -> kirim langsung
        #   - Bergerak       -> tiap 150-450 ms (tergantung jumlah pemain)
        #   - Idle           -> heartbeat tiap 3 detik
        # ==========================================================
        current_status = self.status if is_moving else "idle"
        current_time = pygame.time.get_ticks()
        since = current_time - self.last_send_time
        nm = self.network_manager
        peers = len(getattr(nm, "other_players", ()) or ()) if nm else 0
        # Kuota Realtime Supabase terbatas: makin banyak pemain, makin jarang kirim posisi
        # (penerima menghaluskan gerak sendiri lewat lerp). 1 lawan = 150 ms ... 9 lawan = ~430 ms.
        move_gap = min(450, max(150, 110 + 35 * peers))
        if self.ghost:
            move_gap *= 2                    # hantu hanya terlihat sesama hantu
        should_send = False

        if self.last_status is None:
            should_send = True               # ganti scene / jadi hantu: kabari semua sekarang juga
        elif self.scene.startswith("house"):
            # Rumah bersifat pribadi: tidak ada orang lain yang bisa melihatku di dalam,
            # cukup "detak jantung" agar tidak dianggap keluar.
            should_send = since > 2500
        elif current_status != self.last_status:
            should_send = since > 60
        elif current_status != "idle" and since > move_gap:
            should_send = True
        elif current_status == "idle" and since > 3000:
            should_send = True

        if should_send:
            if self.network_manager and self.network_manager.channel:
                self.network_manager.send_position(
                    player_id=self.network_manager.my_id,
                    username=(getattr(self.network_manager, "display_name", None)
                              or self.network_manager.my_id.replace("user_", "")),
                    x=self.hitbox.centerx,
                    y=self.hitbox.bottom,
                    status=current_status,
                    role=self.role,
                    scene=self.scene,
                    ghost=self.ghost,
                    jump=self.jump_t is not None,
                    skins=self.skins_code
                )
                self.last_send_time = current_time
                self.last_status = current_status

    def check_collision(self, obstacles, direction, move_dir):
        for obstacle in obstacles:
            if self.hitbox.colliderect(obstacle):
                if direction == 'horizontal':
                    if move_dir.x > 0:
                        self.hitbox.right = obstacle.left
                    elif move_dir.x < 0:
                        self.hitbox.left = obstacle.right
                    self.pos.x = self.hitbox.x
                elif direction == 'vertical':
                    if move_dir.y > 0:
                        self.hitbox.bottom = obstacle.top
                    elif move_dir.y < 0:
                        self.hitbox.top = obstacle.bottom
                    self.pos.y = self.hitbox.y