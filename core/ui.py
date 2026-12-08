import pygame

class InputBox:
    def __init__(self, w, h, text='', is_password=False):
        self.rect = pygame.Rect(0, 0, w, h)
        self.color_inactive = pygame.Color('gray60')
        self.color_active = pygame.Color('dodgerblue2')
        
        self.active = True 
        self.color = self.color_active
        self.text = text
        self.font = pygame.font.Font(None, 32)
        
        # Penanda apakah ini kolom password
        self.is_password = is_password 
        self._render_text()

    def _render_text(self):
        # Jika is_password True, ubah teks menjadi bintang (*)
        display_text = '*' * len(self.text) if self.is_password else self.text
        self.txt_surface = self.font.render(display_text, True, (255, 255, 255))

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN:
            if self.rect.collidepoint(event.pos):
                self.active = True
            else:
                self.active = False
            self.color = self.color_active if self.active else self.color_inactive
        
        if event.type == pygame.KEYDOWN:
            if self.active:
                if event.key == pygame.K_RETURN:
                    return self.text
                elif event.key == pygame.K_BACKSPACE:
                    self.text = self.text[:-1]
                else:
                    self.text += event.unicode
                self._render_text()
        return None

    def draw(self, screen, x, y):
        self.rect.x = x
        self.rect.y = y
        screen.blit(self.txt_surface, (self.rect.x + 10, self.rect.y + 10))
        pygame.draw.rect(screen, self.color, self.rect, 2)

class Button:
    def __init__(self, w, h, text):
        self.rect = pygame.Rect(0, 0, w, h)
        self.text = text
        self.font = pygame.font.Font(None, 32)
        self.color = pygame.Color('gray60')
        self.hover_color = pygame.Color('gray80')

    def draw(self, screen, x, y):
        self.rect.x = x
        self.rect.y = y
        
        mouse_pos = pygame.mouse.get_pos()
        current_color = self.hover_color if self.rect.collidepoint(mouse_pos) else self.color
        pygame.draw.rect(screen, current_color, self.rect, border_radius=5)
        
        txt_surface = self.font.render(self.text, True, pygame.Color('black'))
        txt_rect = txt_surface.get_rect(center=self.rect.center)
        screen.blit(txt_surface, txt_rect)

    def is_clicked(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 1 and self.rect.collidepoint(event.pos):
                return True
        return False