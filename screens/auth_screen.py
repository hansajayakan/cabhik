import pygame
import asyncio
from core.ui import InputBox, Button
from core import web_bridge

async def run_auth(screen, ctx):
    if web_bridge.IS_WEB:
        await _run_auth_web(screen, ctx)
    else:
        await _run_auth_desktop(screen, ctx)


async def _run_auth_web(screen, ctx):
    """
    Di web, form login/signup SUDAH ditangani oleh index.html + auth.js
    (Supabase JS SDK) yang tampil sebagai overlay HTML di atas canvas.
    Layar pygame di sini cuma menunggu sampai auth.js menaruh sesi di
    window.CABHIK_SESSION_JSON, lalu lanjut ke MENU.
    """
    clock = pygame.time.Clock()
    font = pygame.font.Font(None, 32)
    dots = 0
    timer = 0

    while True:
        clock.tick(30)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                ctx["state"] = "QUIT"
                return
            elif event.type == pygame.VIDEORESIZE:
                screen = web_bridge.handle_resize(event, ctx, screen)

        W = screen.get_width()
        H = screen.get_height()
        ctx["WIDTH"] = W
        ctx["HEIGHT"] = H

        session = web_bridge.get_session()
        if session and session.get("username"):
            ctx["username"] = session["username"]
            ctx["user_id"] = session.get("id")
            ctx["state"] = "MENU"
            web_bridge.notify_game_ready()
            return

        # Layar penunggu ringan (biasanya tertutup form HTML di atasnya,
        # tapi tetap dirender jaga-jaga kalau overlay belum full-cover).
        timer += 1
        if timer % 20 == 0:
            dots = (dots + 1) % 4
        screen.fill((15, 10, 10))
        txt = font.render("Menunggu login" + "." * dots, True, (200, 180, 140))
        screen.blit(txt, (W // 2 - txt.get_width() // 2, H // 2))
        pygame.display.flip()

        await asyncio.sleep(0.05)


async def _run_auth_desktop(screen, ctx):
    clock = pygame.time.Clock()
    font_title = pygame.font.Font(None, 50)
    font_small = pygame.font.Font(None, 24)

    auth_tab = "LOGIN"
    auth_notif = ""

    btn_tab_login = Button(150, 40, "LOGIN")
    btn_tab_signup = Button(150, 40, "SIGN UP")

    log_email = InputBox(300, 40)
    log_password = InputBox(300, 40, is_password=True)
    btn_login = Button(300, 40, "Masuk")
    btn_forgot_pw = Button(300, 30, "Lupa Password?")

    sig_username = InputBox(300, 40)
    sig_email = InputBox(300, 40)
    sig_password = InputBox(300, 40, is_password=True)
    sig_retype = InputBox(300, 40, is_password=True)
    btn_signup = Button(300, 40, "Daftar Akun")

    supabase = ctx["supabase"]

    running = True
    while running:
        clock.tick(60)
        W, H = ctx["WIDTH"], ctx["HEIGHT"]

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                ctx["state"] = "QUIT"
                return
            elif event.type == pygame.VIDEORESIZE:
                ctx["WIDTH"], ctx["HEIGHT"] = event.w, event.h
                screen = pygame.display.set_mode((event.w, event.h), pygame.RESIZABLE)

            if btn_tab_login.is_clicked(event):
                auth_tab = "LOGIN"
                auth_notif = ""
            elif btn_tab_signup.is_clicked(event):
                auth_tab = "SIGNUP"
                auth_notif = ""

            if auth_tab == "LOGIN":
                log_email.handle_event(event)
                log_password.handle_event(event)
                if btn_forgot_pw.is_clicked(event):
                    auth_notif = "Fitur reset password belum tersedia."

                if btn_login.is_clicked(event):
                    if not log_email.text.strip() or not log_password.text.strip():
                        auth_notif = "Email dan Password tidak boleh kosong!"
                    else:
                        try:
                            auth_res = supabase.auth.sign_in_with_password({
                                "email": log_email.text.strip(),
                                "password": log_password.text.strip()
                            })

                            user_id = auth_res.user.id
                            profile_res = supabase.table("profiles").select("username").eq("id", user_id).execute()

                            if len(profile_res.data) > 0:
                                ctx["username"] = profile_res.data[0]["username"]
                                ctx["user_id"] = user_id
                                ctx["state"] = "MENU"
                                return
                            else:
                                auth_notif = "Profil tidak ditemukan di database!"
                        except Exception:
                            auth_notif = "Login gagal! Pastikan Email/Password benar."

            elif auth_tab == "SIGNUP":
                sig_username.handle_event(event)
                sig_email.handle_event(event)
                sig_password.handle_event(event)
                sig_retype.handle_event(event)

                if btn_signup.is_clicked(event):
                    if not all([sig_username.text, sig_email.text, sig_password.text, sig_retype.text]):
                        auth_notif = "Semua kolom harus diisi!"
                    elif sig_password.text != sig_retype.text:
                        auth_notif = "Password tidak cocok!"
                    else:
                        try:
                            check_res = supabase.table("profiles").select("username").eq("username", sig_username.text.strip()).execute()
                            if len(check_res.data) > 0:
                                auth_notif = "Username sudah terpakai! Pilih yang lain."
                            else:
                                auth_res = supabase.auth.sign_up({
                                    "email": sig_email.text.strip(),
                                    "password": sig_password.text.strip()
                                })

                                if auth_res.user:
                                    supabase.table("profiles").insert({
                                        "id": auth_res.user.id,
                                        "username": sig_username.text.strip()
                                    }).execute()

                                    auth_notif = "Pendaftaran Berhasil! Silakan Login."
                                    auth_tab = "LOGIN"
                        except Exception as e:
                            err_msg = str(e)
                            if "already registered" in err_msg.lower():
                                auth_notif = "Email ini sudah terdaftar sebelumnya!"
                            else:
                                auth_notif = "Gagal mendaftar: Email tidak valid / error jaringan."

        screen.fill((30, 30, 30))

        title_surf = font_title.render("CABHIK", True, (200, 50, 50))
        screen.blit(title_surf, (W // 2 - title_surf.get_width() // 2, 50))

        btn_tab_login.color = pygame.Color('dodgerblue2') if auth_tab == "LOGIN" else pygame.Color('gray40')
        btn_tab_signup.color = pygame.Color('dodgerblue2') if auth_tab == "SIGNUP" else pygame.Color('gray40')
        btn_tab_login.draw(screen, W // 2 - 150, 120)
        btn_tab_signup.draw(screen, W // 2 + 0, 120)

        if auth_notif:
            color = (100, 255, 100) if "Berhasil" in auth_notif else (255, 100, 100)
            warn_surf = font_small.render(auth_notif, True, color)
            screen.blit(warn_surf, (W // 2 - warn_surf.get_width() // 2, 175))

        if auth_tab == "LOGIN":
            screen.blit(font_small.render("Email:", True, (200, 200, 200)), (W // 2 - 150, 200))
            log_email.draw(screen, W // 2 - 150, 220)
            screen.blit(font_small.render("Password:", True, (200, 200, 200)), (W // 2 - 150, 270))
            log_password.draw(screen, W // 2 - 150, 290)
            btn_login.draw(screen, W // 2 - 150, 350)

            btn_forgot_pw.color = pygame.Color(30, 30, 30)
            btn_forgot_pw.hover_color = pygame.Color(50, 50, 50)
            btn_forgot_pw.draw(screen, W // 2 - 150, 400)

        elif auth_tab == "SIGNUP":
            screen.blit(font_small.render("Username:", True, (200, 200, 200)), (W // 2 - 150, 200))
            sig_username.draw(screen, W // 2 - 150, 220)
            screen.blit(font_small.render("Email:", True, (200, 200, 200)), (W // 2 - 150, 270))
            sig_email.draw(screen, W // 2 - 150, 290)
            screen.blit(font_small.render("Password:", True, (200, 200, 200)), (W // 2 - 150, 340))
            sig_password.draw(screen, W // 2 - 150, 360)
            screen.blit(font_small.render("Retype Password:", True, (200, 200, 200)), (W // 2 - 150, 410))
            sig_retype.draw(screen, W // 2 - 150, 430)
            btn_signup.draw(screen, W // 2 - 150, 490)

        pygame.display.flip()
        await asyncio.sleep(0.01)