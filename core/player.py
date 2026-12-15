import pygame

from . import sprites


class Player(pygame.sprite.Sprite):
    """Pemain lokal.

    Posisi dasar = TELAPAK KAKI. Hitbox (kotak kecil di kaki) dipakai untuk tabrakan,
    `rect` (kotak gambar) selalu disusun dari hitbox lewat sync_rect().
    (x, y) di konstruktor = titik kaki (tengah-bawah); posisi awal sebenarnya ditentukan
    GameMap.place_player().
    """

    def __init__(self, x, y, network_manager=None, role="villager"):
        super().__init__()
        self.network_manager = network_manager
        self.role = role

        self.sheet = sprites.get(role)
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

    # ------------------------------------------------------------------
    def set_scene(self, scene):
        """Ganti scene dan paksa kirim posisi berikutnya, supaya pemain lain langsung tahu."""
        self.scene = scene
        self.last_status = None

    def set_ghost(self, value):
        if value != self.ghost:
            self.ghost = value
            self.last_status = None         # paksa kirim agar pemain lain langsung tahu

    def sync_rect(self):
        """Susun kotak gambar dari hitbox: telapak kaki di bawah-tengah hitbox."""
        self.rect.size = self.image.get_size()
        self.rect.bottom = self.hitbox.bottom
        self.rect.left = self.hitbox.centerx - self.sheet.anchor[self.facing]

    def move(self, keys, obstacles, map_width, map_height, dt=None):
        dt = (1 / 60.0) if dt is None else dt
        step = self.speed * dt * 60.0       # kecepatan per detik, sama di semua FPS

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

        if direction.magnitude() > 0:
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
                    ghost=self.ghost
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