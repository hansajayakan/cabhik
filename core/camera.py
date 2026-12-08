import pygame

class Camera:
    def __init__(self, map_width, map_height):
        self.camera = pygame.Rect(0, 0, map_width, map_height)
        self.map_width = map_width
        self.map_height = map_height

    def apply_rect(self, entity_rect):
        return entity_rect.move(self.camera.topleft)

    def apply_pos(self, pos):
        return pos[0] + self.camera.x, pos[1] + self.camera.y

    def update(self, target, screen_w, screen_h):
        # Memposisikan kamera agar pemain selalu di tengah layar
        x = -target.centerx + int(screen_w / 2)
        y = -target.centery + int(screen_h / 2)

        # Clamp (Membatasi kamera agar tidak melewati batas ujung map)
        x = min(0, x) 
        y = min(0, y) 
        x = max(-(self.map_width - screen_w), x)   
        y = max(-(self.map_height - screen_h), y) 

        self.camera = pygame.Rect(x, y, self.map_width, self.map_height)