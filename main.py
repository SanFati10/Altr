import cv2
import os
import qrcode
import requests
import threading
from datetime import datetime
from functools import lru_cache
from PIL import Image, ImageOps
import customtkinter as ctk
import tkinter as tk
import numpy as np

# ===== SETUP FOLDER =====
DOCUMENTS_DIR    = os.path.join("D:\\", "ALTR")
RAW_OUTPUT_DIR   = os.path.join(DOCUMENTS_DIR, "outputs", "raw")
STRIP_OUTPUT_DIR = os.path.join(DOCUMENTS_DIR, "outputs", "strips")

for folder in ["backgrounds", "assets", "temp", RAW_OUTPUT_DIR, STRIP_OUTPUT_DIR]:
    os.makedirs(folder, exist_ok=True)

ctk.set_appearance_mode("Dark")

# ── Dark Mode Palette ──────────────────────────────────────
BG_BASE      = "#0E0E0E"
BG_SURFACE   = "#1A1A1A"
BG_CARD      = "#242424"
BORDER_DIM   = "#2E2E2E"
MAROON_DEEP  = "#7A0C0C"
MAROON_MID   = "#A01515"
MAROON_LIGHT = "#C23030"
TEXT_PRIMARY = "#F0E8E8"
TEXT_MUTED   = "#888080"

# ── Camera preview target size ─────────────────────────────
CAM_W, CAM_H = 720, 405          # display size (16:9)
CAM_FPS_MS   = 40                # ~25 fps
CAM_IDLE_MS  = 100               # fps saat window tidak fokus

# ── Sony Camera Remote API (WiFi) ──────────────────────────
SONY_API     = "http://192.168.122.1:8080/sony/camera"
SONY_TIMEOUT = 15
USE_SONY     = True


# ═══════════════════════════════════════════════════════════
# Lerp color
# ═══════════════════════════════════════════════════════════
@lru_cache(maxsize=512)
def _lerp_color(c1: str, c2: str, t: float) -> str:
    r1,g1,b1 = int(c1[1:3],16), int(c1[3:5],16), int(c1[5:7],16)
    r2,g2,b2 = int(c2[1:3],16), int(c2[3:5],16), int(c2[5:7],16)
    return (f"#{int(r1+(r2-r1)*t):02x}"
            f"{int(g1+(g2-g1)*t):02x}"
            f"{int(b1+(b2-b1)*t):02x}")


# ═══════════════════════════════════════════════════════════
# IconButton
# ═══════════════════════════════════════════════════════════
class IconButton(tk.Canvas):
    ANIM_STEPS = 8
    ANIM_MS    = 12

    def __init__(self, parent, icon, command,
                 size=64, radius=14,
                 bg_normal=MAROON_DEEP, bg_hover=MAROON_MID, bg_click="#4a0606",
                 icon_color=TEXT_PRIMARY, icon_size=24, tooltip="", **kwargs):
        super().__init__(parent, width=size, height=size,
                         bg=BG_SURFACE, highlightthickness=0, **kwargs)
        self.size, self.radius                       = size, radius
        self.bg_normal, self.bg_hover, self.bg_click = bg_normal, bg_hover, bg_click
        self.icon_color, self.icon                   = icon_color, icon
        self.icon_size, self.command, self.tooltip   = icon_size, command, tooltip

        self._current_bg = bg_normal
        self._anim_job   = None
        self._scale      = 1.0
        self._scale_job  = None
        self._tip_win    = None

        self._render()
        self.bind("<Enter>",           self._on_enter)
        self.bind("<Leave>",           self._on_leave)
        self.bind("<ButtonPress-1>",   self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _render(self):
        self.delete("all")
        s, sc = self.size, self._scale
        pad = int(s * (1 - sc) / 2)
        x0, y0, x1, y1, r = pad, pad, s-pad, s-pad, self.radius
        pts = [x0+r,y0, x1-r,y0, x1,y0, x1,y0+r,
               x1,y1-r, x1,y1, x1-r,y1, x0+r,y1,
               x0,y1, x0,y1-r, x0,y0+r, x0,y0, x0+r,y0]
        self.create_polygon(pts, smooth=True, fill=self._current_bg, outline="")
        self.create_text(s//2, s//2, text=self.icon,
                         font=("Segoe UI Emoji", int(self.icon_size * sc)),
                         fill=self.icon_color)

    def _animate_bg(self, from_c, to_c, step=0):
        if self._anim_job:
            self.after_cancel(self._anim_job)
        if step > self.ANIM_STEPS:
            self._current_bg = to_c; self._render(); return
        self._current_bg = _lerp_color(from_c, to_c, step / self.ANIM_STEPS)
        self._render()
        self._anim_job = self.after(self.ANIM_MS,
                                    lambda: self._animate_bg(from_c, to_c, step + 1))

    def _on_enter(self, _=None):
        self._animate_bg(self._current_bg, self.bg_hover)
        self._show_tooltip()

    def _on_leave(self, _=None):
        self._animate_bg(self._current_bg, self.bg_normal)
        self._hide_tooltip()

    def _animate_scale(self, target, step=0, steps=5, from_scale=None):
        if self._scale_job:
            self.after_cancel(self._scale_job)
        if from_scale is None:
            from_scale = self._scale
        if step > steps:
            self._scale = target; self._render(); return
        self._scale = from_scale + (target - from_scale) * step / steps
        self._render()
        self._scale_job = self.after(10,
            lambda: self._animate_scale(target, step + 1, steps, from_scale))

    def _on_press(self, _=None):
        self._current_bg = self.bg_click
        self._render()
        self._animate_scale(0.84)

    def _on_release(self, _=None):
        self._animate_scale(1.0)
        self._animate_bg(self.bg_click, self.bg_hover)
        if self.command:
            self.command()

    def _on_release_no_cmd(self, _=None):
        self._animate_scale(1.0)
        self._animate_bg(self.bg_click, self.bg_normal)

    def flash_press(self):
        self._on_press()
        self.after(120, self._on_release_no_cmd)

    def _show_tooltip(self):
        if not self.tooltip:
            return
        x = self.winfo_rootx() + self.size + 8
        y = self.winfo_rooty() + self.size // 2 - 12
        self._tip_win = tk.Toplevel(self)
        self._tip_win.wm_overrideredirect(True)
        self._tip_win.wm_geometry(f"+{x}+{y}")
        tk.Label(self._tip_win, text=self.tooltip,
                 bg=MAROON_DEEP, fg=TEXT_PRIMARY,
                 font=("Segoe UI", 10), padx=10, pady=6, relief="flat").pack()

    def _hide_tooltip(self):
        if self._tip_win:
            self._tip_win.destroy()
            self._tip_win = None


# ═══════════════════════════════════════════════════════════
# Image helper
# ═══════════════════════════════════════════════════════════
def crop_center(img: Image.Image, tw: int, th: int) -> Image.Image:
    iw, ih = img.width, img.height
    if iw / ih > tw / th:
        nw, nh = int(th * iw / ih), th
    else:
        nw, nh = tw, int(tw * ih / iw)
    res = img.resize((nw, nh), Image.LANCZOS)
    return res.crop(((nw-tw)//2, (nh-th)//2,
                     (nw-tw)//2+tw, (nh-th)//2+th))


def letterbox_frame(frame: np.ndarray, tw: int, th: int) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = min(tw / w, th / h)
    nw, nh = int(w * scale), int(h * scale)
    resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.zeros((th, tw, 3), dtype=np.uint8)
    ox = (tw - nw) // 2
    oy = (th - nh) // 2
    canvas[oy:oy+nh, ox:ox+nw] = resized
    return canvas


# ═══════════════════════════════════════════════════════════
# Logo Widget
# ═══════════════════════════════════════════════════════════
class LogoWidget(tk.Canvas):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, width=80, height=52,
                         bg=BG_SURFACE, highlightthickness=0, **kwargs)
        self.create_text(40, 18, text="ALT/R",
                         font=("Bahnschrift", 17, "bold"),
                         fill=TEXT_PRIMARY, anchor="center")
        self.create_line(14, 27, 66, 27, fill=MAROON_LIGHT, width=1)
        self.create_text(40, 40, text="M E M E N T O",
                         font=("Segoe UI Light", 7),
                         fill=TEXT_MUTED, anchor="center")


# ═══════════════════════════════════════════════════════════
# Loading Overlay
# ═══════════════════════════════════════════════════════════
class LoadingOverlay(ctk.CTkFrame):
    _FRAMES = ["⠋","⠙","⠹","⠸","⠼","⠴","⠦","⠧","⠇","⠏"]

    def __init__(self, parent, message="Loading...", **kwargs):
        super().__init__(parent, fg_color="#0E0E0E", corner_radius=0, **kwargs)
        self._frame_idx = 0
        self._spin_job  = None

        box = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=16)
        box.place(relx=0.5, rely=0.5, anchor="center")

        self._spin_lbl = ctk.CTkLabel(
            box, text=self._FRAMES[0],
            font=("Segoe UI", 30), text_color=MAROON_LIGHT)
        self._spin_lbl.pack(padx=44, pady=(28, 2))

        ctk.CTkLabel(
            box, text=message,
            font=("Segoe UI", 13, "bold"),
            text_color=TEXT_PRIMARY).pack(pady=(0, 6))

        ctk.CTkLabel(
            box, text="Sedang memproses...",
            font=("Segoe UI Light", 10),
            text_color=TEXT_MUTED).pack(pady=(0, 26))

    def start(self):
        self._tick()

    def _tick(self):
        self._frame_idx = (self._frame_idx + 1) % len(self._FRAMES)
        try:
            self._spin_lbl.configure(text=self._FRAMES[self._frame_idx])
            self._spin_job = self.after(80, self._tick)
        except Exception:
            pass

    def stop(self):
        if self._spin_job:
            self.after_cancel(self._spin_job)
            self._spin_job = None
        try:
            self.place_forget()
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════
# Main App
# ═══════════════════════════════════════════════════════════
class AltrPhotobooth(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("ALT/R Memento — Photobooth")
        self.geometry("1100x800")
        self.configure(fg_color=BG_BASE)

        # State
        self.captured_photos = []
        self.thumb_cache     = {}
        self.checkbox_vars   = {}
        self._picker_cache   = {}
        self._last_frame     = None
        self._snap_cooldown  = False

        self._cam_canvas_buf = None
        self._cam_ctk_img    = None
        self._cam_job        = None
        self._window_focused = True

        self.backgrounds = []
        self.assets      = []
        threading.Thread(target=self._scan_media_folders, daemon=True).start()

        self.cap = self._open_camera()

        # ── Layout ───────────────────────────────────────────
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ── Sidebar ──────────────────────────────────────────
        self.sidebar = ctk.CTkFrame(self, width=90, corner_radius=0,
                                    fg_color=BG_SURFACE)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        LogoWidget(self.sidebar).pack(pady=(18, 10))
        ctk.CTkFrame(self.sidebar, height=1,
                     fg_color=BORDER_DIM).pack(fill="x", padx=10, pady=(0, 14))

        # ── TOMBOL 📷 — Capture dari live view (webcam/OBS) ──
        # Tidak peduli USE_SONY, tombol ini selalu ambil dari frame kamera lokal.
        self.snap_btn = IconButton(
            self.sidebar, icon="📷", command=self._snap_liveview,
            size=62, radius=14, icon_size=24,
            bg_normal=MAROON_DEEP, bg_hover=MAROON_MID, bg_click="#3a0404",
            tooltip="Capture Live View")
        self.snap_btn.pack(pady=8)

        self.build_btn = IconButton(
            self.sidebar, icon="🖌", command=self.open_strip_editor,
            size=62, radius=14, icon_size=24,
            bg_normal="#2A1010", bg_hover=MAROON_DEEP, bg_click="#1a0808",
            tooltip="Open Designer")
        self.build_btn.pack(pady=8)

        self.reset_btn = IconButton(
            self.sidebar, icon="🗑", command=self.reset_session,
            size=62, radius=14, icon_size=22,
            bg_normal="#1E1E1E", bg_hover="#3a1010", bg_click="#0e0e0e",
            tooltip="Reset Session")
        self.reset_btn.pack(pady=8)

        self.status_lbl = ctk.CTkLabel(
            self.sidebar, text="Ready", wraplength=78,
            text_color=TEXT_MUTED, font=("Segoe UI", 9), justify="center")
        self.status_lbl.pack(side="bottom", pady=14)

        if USE_SONY:
            self.after(500, lambda: self._set_status("Tekan [Space] untuk memotret", MAROON_LIGHT))
        else:
            self.after(500, lambda: self._set_status("Webcam", TEXT_MUTED))

        # ── Main Content ─────────────────────────────────────
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)

        self.cam_wrapper = ctk.CTkFrame(
            self.content, fg_color=BG_CARD, corner_radius=12)
        self.cam_wrapper.pack(pady=10)

        self.cam_label = ctk.CTkLabel(
            self.cam_wrapper, text="", corner_radius=12,
            fg_color=BG_CARD)
        self.cam_label.pack()

        self.flash_overlay = ctk.CTkLabel(
            self.cam_wrapper, text="", fg_color="white",
            corner_radius=12)
        self.flash_overlay.place(x=0, y=0, relwidth=1, relheight=1)
        self.flash_overlay.lower()

        self.list_container = ctk.CTkScrollableFrame(
            self.content, height=200, fg_color=BG_SURFACE,
            orientation="horizontal")
        self.list_container.pack(fill="x", pady=10)

        self.bind("<FocusIn>",  lambda _: setattr(self, "_window_focused", True))
        self.bind("<FocusOut>", lambda _: setattr(self, "_window_focused", False))

        # Space → countdown → Sony shutter
        self.bind("<space>",  self._on_space)
        self.bind("<Return>", self._on_space)
        self.focus_set()

        self.update_camera()

    # ══════════════════════════════════════════════════════
    # CAPTURE MODE A — Tombol UI → langsung dari live view
    # ══════════════════════════════════════════════════════
    def _snap_liveview(self):
        """
        Tombol 📷 di sidebar → capture SEKETIKA dari frame live view
        webcam/OBS, tidak melibatkan Sony sama sekali.
        """
        if self._snap_cooldown:
            return
        self._snap_cooldown = True
        self._set_status("📷 Live capture...", MAROON_LIGHT)
        self._capture_webcam()          # selalu webcam, bukan Sony
        self.after(800, self._clear_cooldown)

    # ══════════════════════════════════════════════════════
    # CAPTURE MODE B — Space → countdown → Sony shutter
    # ══════════════════════════════════════════════════════
    def _on_space(self, event=None):
        """Space / Enter → countdown 3 detik → trigger Sony (atau webcam fallback)."""
        if self._snap_cooldown:
            return
        if event and isinstance(event.widget, (tk.Entry, tk.Text)):
            return
        self._snap_cooldown = True
        self.snap_btn.flash_press()
        self._start_countdown(3)

    def _start_countdown(self, count):
        if count > 0:
            self._show_countdown_overlay(count)
            self.after(1000, lambda: self._start_countdown(count - 1))
        else:
            self._hide_countdown_overlay()
            # Setelah countdown selesai → pakai Sony (atau webcam kalau USE_SONY=False)
            self.capture_raw()
            self.after(800, self._clear_cooldown)

    def _show_countdown_overlay(self, number):
        if not hasattr(self, "_countdown_canvas"):
            self._countdown_canvas = tk.Canvas(
                self, width=160, height=160,
                bg=BG_BASE, highlightthickness=0)
            self._countdown_canvas.create_text(
                80, 80, text="", tags="num",
                font=("Bahnschrift", 120, "bold"), fill="white")

        self.update_idletasks()
        cx = self.cam_wrapper.winfo_rootx() - self.winfo_rootx() + CAM_W // 2 - 80
        cy = self.cam_wrapper.winfo_rooty() - self.winfo_rooty() + CAM_H // 2 - 80
        self._countdown_canvas.place(x=cx, y=cy)
        self._countdown_canvas.itemconfigure("num", text=str(number))
        self._pulse_countdown(0)

    def _pulse_countdown(self, step):
        if not hasattr(self, "_countdown_canvas"):
            return
        colors = [MAROON_LIGHT, "white", MAROON_LIGHT, "white"]
        if step < len(colors):
            self._countdown_canvas.itemconfigure("num", fill=colors[step])
            self.after(70, lambda: self._pulse_countdown(step + 1))

    def _hide_countdown_overlay(self):
        if hasattr(self, "_countdown_canvas"):
            self._countdown_canvas.place_forget()

    def _clear_cooldown(self):
        self._snap_cooldown = False

    # ── Kamera ───────────────────────────────────────────────
    @staticmethod
    def _open_camera():
        obs_names = ["OBS Virtual Camera", "OBS-Camera", "VirtualCam"]
        for name in obs_names:
            cap = cv2.VideoCapture(name, cv2.CAP_DSHOW)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1920)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                print(f"[Camera] Connected: {name}")
                return cap
        for idx in (1, 2, 0):
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1920)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                print(f"[Camera] Connected: index {idx}")
                return cap
        print("[Camera] WARNING: no camera found")
        return cv2.VideoCapture(0)

    def _scan_media_folders(self):
        exts = (".png", ".jpg", ".jpeg")
        self.backgrounds = [f for f in os.listdir("backgrounds")
                            if f.lower().endswith(exts)]
        self.assets      = [f for f in os.listdir("assets")
                            if f.lower().endswith(exts)]
        self._preload_picker_cache()

    def _preload_picker_cache(self):
        for folder, files in [("backgrounds", self.backgrounds),
                               ("assets",      self.assets)]:
            for f in files:
                key = os.path.join(folder, f)
                if key not in self._picker_cache:
                    try:
                        img   = Image.open(key).convert("RGB")
                        thumb = crop_center(img, 90, 90)
                        self._picker_cache[key] = ctk.CTkImage(thumb, size=(90, 90))
                    except Exception:
                        self._picker_cache[key] = None

    def update_camera(self):
        interval = CAM_FPS_MS if self._window_focused else CAM_IDLE_MS

        ret, frame = self.cap.read()
        if ret:
            self._last_frame = frame

            frame_flipped = cv2.flip(frame, 1)
            canvas = letterbox_frame(frame_flipped, CAM_W, CAM_H)
            rgb    = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
            pil    = Image.fromarray(rgb)

            ctk_img = ctk.CTkImage(pil, size=(CAM_W, CAM_H))
            self.cam_label.configure(image=ctk_img)
            self._cam_ctk_img = ctk_img

        self._cam_job = self.after(interval, self.update_camera)

    # ── Capture dispatch ──────────────────────────────────────
    def capture_raw(self):
        """Dipanggil setelah countdown Space → pakai Sony jika USE_SONY=True."""
        if USE_SONY:
            self._capture_sony()
        else:
            self._capture_webcam()

    def _capture_webcam(self):
        """Capture dari frame webcam/OBS — live view, langsung."""
        frame = self._last_frame
        if frame is None:
            self._set_status("⚠️ No frame yet", "#C44536")
            return
        timestamp = datetime.now().strftime('%H%M%S_%f')
        path      = os.path.join(RAW_OUTPUT_DIR, f"raw_{timestamp}.png")
        flipped   = cv2.flip(frame, 1)
        threading.Thread(target=cv2.imwrite,
                         args=(path, flipped), daemon=True).start()
        rgb = cv2.cvtColor(flipped, cv2.COLOR_BGR2RGB)
        self._register_capture(path, Image.fromarray(rgb))

    def _capture_sony(self):
        """Trigger shutter Sony via Camera Remote API (WiFi)."""
        self._set_status("Triggering...", MAROON_LIGHT)

        def _shoot():
            import time
            try:
                try:
                    requests.post(SONY_API, timeout=10, json={
                        "method": "startRecMode",
                        "params": [], "id": 1, "version": "1.0"})
                except Exception:
                    pass
                time.sleep(0.5)

                res = requests.post(SONY_API, timeout=SONY_TIMEOUT, json={
                    "method": "actTakePicture",
                    "params": [], "id": 2, "version": "1.0"})
                data = res.json()

                if "result" not in data or not data["result"]:
                    err = data.get("error", ["?", "No result"])
                    print(f"[Sony] actTakePicture error: {err}")
                    self.after(0, lambda: self._set_status("⚠️ Sony: no result", "#C44536"))
                    return

                img_url = data["result"][0][0]
                print(f"[Sony] Photo URL: {img_url}")

                dl = requests.get(img_url, timeout=SONY_TIMEOUT)
                if dl.status_code != 200:
                    self.after(0, lambda: self._set_status("⚠️ Download fail", "#C44536"))
                    return

                ts   = datetime.now().strftime('%H%M%S_%f')
                path = os.path.join(RAW_OUTPUT_DIR, f"sony_{ts}.jpg")
                with open(path, "wb") as f:
                    f.write(dl.content)

                img = Image.open(path).convert("RGB")
                self.after(0, lambda p=path, i=img: self._register_capture(p, i))

            except requests.exceptions.ConnectionError:
                self.after(0, lambda: self._set_status("⚠️ Tidak terhubung ke Sony WiFi", "#C44536"))
                print("[Sony] Pastikan laptop terhubung ke WiFi Sony (DIRECT-xxxx:ILCE-6000)")
            except Exception as e:
                print(f"[Sony] Error: {e}")
                self.after(0, lambda: self._set_status("⚠️ Sony error", "#C44536"))

        threading.Thread(target=_shoot, daemon=True).start()

    def _register_capture(self, path, img):
        self.captured_photos.insert(0, path)
        self.thumb_cache[path] = ctk.CTkImage(
            crop_center(img, 150, 100), size=(150, 100))
        self.refresh_list()
        self._set_status("📸 Captured!", MAROON_LIGHT)
        self._flash()

    def _flash(self, step=0):
        alphas = [1.0, 0.6, 0.3, 0.1, 0.0]
        if step == 0:
            self.flash_overlay.lift()
        if step < len(alphas):
            a = alphas[step]
            v = int(255 * a + 0x0E * (1 - a))
            self.flash_overlay.configure(fg_color=f"#{v:02x}{v:02x}{v:02x}")
            self.after(55, lambda: self._flash(step + 1))
        else:
            self.flash_overlay.lower()

    # ── Helpers ──────────────────────────────────────────────
    def _set_status(self, text, color=TEXT_MUTED):
        self.status_lbl.configure(text=text, text_color=color)

    def reset_session(self):
        self.captured_photos.clear()
        self.thumb_cache.clear()
        self.checkbox_vars.clear()
        self._picker_cache.clear()
        for w in self.list_container.winfo_children():
            w.destroy()
        self._set_status("🔄 Reset!", MAROON_LIGHT)
        self.after(2000, lambda: self._set_status("Ready"))

    # ── Thumbnail list ────────────────────────────────────────
    def refresh_list(self):
        for w in self.list_container.winfo_children():
            w.destroy()
        for p in self.captured_photos:
            f = ctk.CTkFrame(self.list_container, fg_color=BG_CARD, corner_radius=8)
            f.pack(side="left", padx=5)
            img_thumb = self.thumb_cache.get(p)
            lbl = ctk.CTkLabel(f, image=img_thumb, text="")
            lbl.pack(pady=5, padx=5)
            lbl._ctk_img = img_thumb
            var = self.checkbox_vars.setdefault(p, ctk.StringVar(value="0"))
            ctk.CTkCheckBox(f, text="Select", variable=var,
                            onvalue=p, offvalue="0",
                            fg_color=MAROON_DEEP, hover_color=MAROON_MID,
                            text_color=TEXT_PRIMARY).pack(pady=2)

    # ── Strip Editor ─────────────────────────────────────────
    def open_strip_editor(self):
        selected = [p for p, v in self.checkbox_vars.items() if v.get() != "0"]
        if not selected:
            self._set_status("⚠️ Pilih minimal 3 Foto!", "#C44536")
            return

        editor = ctk.CTkToplevel(self)
        editor.title("ALT/R Memento — Designer")
        editor.configure(fg_color=BG_BASE)
        editor.attributes("-topmost", True)

        self.sel_bg = self.sel_asset = "None"
        self._strip_preview_img = None
        self._draw_job = None

        SW, SH    = 600, 1800
        editor.update_idletasks()
        SCR_H     = editor.winfo_screenheight()
        WIN_H     = SCR_H - 80
        PREV_H    = WIN_H - 48
        PREV_W    = int(PREV_H * SW / SH) + 24
        WIN_W     = PREV_W + 860
        editor.geometry(f"{WIN_W}x{WIN_H}+0+0")

        preview_frame = ctk.CTkFrame(editor, width=PREV_W, fg_color=BG_SURFACE,
                                     corner_radius=12)
        preview_frame.pack(side="left", fill="y", padx=12, pady=12)
        preview_frame.pack_propagate(False)

        p_label = ctk.CTkLabel(preview_frame, text="")
        p_label.place(relx=0.5, rely=0.5, anchor="center")

        right = ctk.CTkFrame(editor, fg_color="transparent")
        right.pack(side="right", fill="both", expand=True, padx=12, pady=12)

        PW, PH       = 520, 350
        _photo_cache = {}
        _asset_cache = {}
        _frame_img   = Image.new("RGBA", (PW + 16, PH + 16), "white")

        _DISP_H = PREV_H - 16
        _DISP_W = int(_DISP_H * SW / SH)

        def _load_asset(key, folder, name, size):
            if key not in _asset_cache:
                try:
                    _asset_cache[key] = crop_center(
                        Image.open(os.path.join(folder, name)).convert("RGBA"), *size)
                except Exception:
                    _asset_cache[key] = None
            return _asset_cache[key]

        def _do_render():
            try:
                sel_bg    = self.sel_bg
                sel_asset = self.sel_asset

                strip  = Image.new("RGBA", (SW, SH), (30, 30, 30, 255))

                if sel_bg != "None":
                    bg = _load_asset(f"bg_{sel_bg}", "backgrounds",
                                     sel_bg, (SW, SH))
                    if bg:
                        strip.paste(bg, (0, 0))

                sy, gap = 60, 30
                for i, p in enumerate(selected[:4]):
                    fi = _photo_cache.get(p)
                    if not fi:
                        continue
                    fy = sy + i * (PH + gap + 16)
                    fx = (SW - PW) // 2
                    strip.paste(_frame_img, (fx - 8, fy - 8))
                    strip.paste(fi, (fx, fy), fi)

                if sel_asset != "None":
                    ast = _load_asset(f"ast_{sel_asset}", "assets",
                                      sel_asset, (SW, SH))
                    if ast:
                        strip = Image.alpha_composite(strip, ast)

                final = Image.new("RGBA", (SW * 2, SH), "white")
                final.paste(strip, (0,  0))
                final.paste(strip, (SW, 0))

                ph = _DISP_H
                pw = _DISP_W
                pi = ctk.CTkImage(strip.convert("RGBA"), size=(pw, ph))

                def _apply():
                    self._strip_preview_img = pi
                    p_label.configure(image=pi)
                    p_label._img_print  = final
                    p_label._img_upload = strip

                editor.after(0, _apply)
            except Exception as e:
                print(f"Draw error: {e}")

        def draw_strip():
            if self._draw_job:
                editor.after_cancel(self._draw_job)
            self._draw_job = editor.after(
                150, lambda: threading.Thread(target=_do_render, daemon=True).start())

        def _init():
            for p in selected[:4]:
                try:
                    _photo_cache[p] = crop_center(
                        Image.open(p).convert("RGBA"), PW, PH)
                except Exception:
                    pass
            editor.after(0, lambda: [draw_strip(), overlay.stop()])

        overlay = LoadingOverlay(editor, message="Opening Designer")
        overlay.place(x=0, y=0, relwidth=1, relheight=1)
        overlay.lift()
        overlay.start()

        threading.Thread(target=_init, daemon=True).start()

        self.create_picker(right, "Backgrounds", "backgrounds",
                           self.backgrounds, "sel_bg", draw_strip)
        self.create_picker(right, "Overlays", "assets",
                           self.assets, "sel_asset", draw_strip)

        save_btn = ctk.CTkButton(
            right, text="🚀 PRINT & GET QR", height=56,
            fg_color=MAROON_DEEP, hover_color=MAROON_MID,
            font=("Bahnschrift", 16, "bold"), text_color=TEXT_PRIMARY,
            command=lambda: self._start_save(save_btn, editor, p_label, selected))
        save_btn.pack(fill="x", pady=20)

    def _start_save(self, btn, editor, p_label, selected):
        btn.configure(text="⌛ Processing...", state="disabled")
        threading.Thread(
            target=self._save_logic,
            args=(p_label._img_print, p_label._img_upload,
                  selected, self.captured_photos[:], editor),
            daemon=True).start()

    def _save_logic(self, img_print, img_upload, selected, all_photos, editor):
        try:
            ts        = datetime.now().strftime('%Y%m%d_%H%M%S')
            folder_id = f"altr_{ts}"

            pp = os.path.join(STRIP_OUTPUT_DIR, f"Print_{ts}.png")
            img_print.save(pp, "PNG")
            try:
                os.startfile(pp, "print")
            except Exception:
                pass

            strip_tmp = os.path.abspath(f"temp/strip_{ts}.jpg")
            img_upload.convert("RGB").resize(
                (400, 1200), Image.LANCZOS
            ).save(strip_tmp, "JPEG", quality=82, optimize=True)
            strip_url = self._upload(strip_tmp, folder=folder_id, public_id="strip")

            raw_urls_session = []
            for i, p in enumerate(reversed(all_photos)):
                raw_tmp = os.path.abspath(f"temp/raw{i}_{ts}.jpg")
                try:
                    img_raw = Image.open(p).convert("RGB")
                    img_raw.thumbnail((1920, 1920), Image.LANCZOS)
                    img_raw.save(raw_tmp, "JPEG", quality=90, optimize=True)
                    u = self._upload(raw_tmp, folder=folder_id,
                                     public_id=f"raw_{i+1}")
                    if u:
                        raw_urls_session.append(u)
                    self.after(0, lambda c=i+1, t=len(all_photos):
                               self._set_status(f"☁️ {c}/{t} uploaded...", MAROON_LIGHT))
                except Exception as e:
                    print(f"Raw re-upload error: {e}")

            if not strip_url:
                self.after(0, lambda: self._set_status("❌ Upload error", "#C44536"))
                return

            html      = self._build_gallery_html(ts, strip_url, raw_urls_session)
            html_tmp  = os.path.abspath(f"temp/gallery_{ts}.html")
            with open(html_tmp, "w", encoding="utf-8") as f:
                f.write(html)
            gallery_url = self._upload_raw(html_tmp, folder=folder_id,
                                           public_id="gallery")

            if gallery_url:
                self.after(0, lambda: self.show_qr_popup(gallery_url))
                self.after(0, editor.destroy)
            else:
                self.after(0, lambda: self.show_qr_popup(strip_url))
                self.after(0, editor.destroy)

        except Exception as e:
            print(f"Save error: {e}")

    def _build_gallery_html(self, ts, strip_url, raw_urls):
        label      = datetime.strptime(ts, '%Y%m%d_%H%M%S').strftime('%d %b %Y, %H:%M')
        raw_cards  = ""
        for i, u in enumerate(raw_urls):
            raw_cards += f"""
            <div class="card">
              <img src="{u}" alt="Raw {i+1}" loading="lazy">
              <a href="{u}" download class="btn">⬇ Download Raw {i+1}</a>
            </div>"""

        return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ALT/R Memento — {label}</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{background:#0e0e0e;color:#f0e8e8;font-family:'Segoe UI',sans-serif;
        min-height:100vh;padding:24px 16px 48px}}
  header{{text-align:center;padding:32px 0 24px}}
  header h1{{font-size:2rem;letter-spacing:.15em;color:#fff}}
  header p{{color:#888;font-size:.85rem;margin-top:6px;letter-spacing:.08em}}
  .divider{{width:60px;height:2px;background:#7a0c0c;margin:16px auto}}
  .section-title{{text-align:center;font-size:.75rem;letter-spacing:.2em;
                  color:#888;text-transform:uppercase;margin:32px 0 16px}}
  .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));
         gap:16px;max-width:960px;margin:0 auto}}
  .card{{background:#1a1a1a;border-radius:12px;overflow:hidden;
         display:flex;flex-direction:column}}
  .card img{{width:100%;height:auto;display:block;object-fit:contain;background:#111}}
  .btn{{display:block;text-align:center;padding:12px;
        background:#7a0c0c;color:#f0e8e8;text-decoration:none;
        font-size:.85rem;letter-spacing:.05em;
        transition:background .2s}}
  .btn:hover{{background:#a01515}}
  .strip-wrap{{max-width:340px;margin:0 auto 8px}}
  footer{{text-align:center;color:#444;font-size:.75rem;margin-top:48px}}
</style>
</head>
<body>
<header>
  <h1>ALT/R MEMENTO</h1>
  <div class="divider"></div>
  <p>{label}</p>
</header>

<p class="section-title">📽 Photo Strip</p>
<div class="strip-wrap card">
  <img src="{strip_url}" alt="Strip">
  <a href="{strip_url}" download class="btn">⬇ Download Strip</a>
</div>

<p class="section-title">📷 Raw Photos</p>
<div class="grid">{raw_cards}
</div>

<footer>ALT/R Memento &nbsp;·&nbsp; Terima kasih sudah hadir ✦</footer>
</body>
</html>"""

    def create_picker(self, parent, title, folder, files, attr, callback,
                      cols=4, thumb=90):
        ctk.CTkLabel(parent, text=title,
                     font=("Segoe UI", 12, "bold"),
                     text_color=TEXT_PRIMARY).pack(pady=(6, 2), anchor="w")

        scroll = ctk.CTkScrollableFrame(parent, height=230,
                                        fg_color=BG_SURFACE,
                                        corner_radius=8)
        scroll.pack(fill="x", pady=(0, 8))

        for c in range(cols):
            scroll.grid_columnconfigure(c, weight=1)

        none_btn = ctk.CTkButton(
            scroll, text="✕\nNone", width=thumb, height=thumb,
            fg_color=BG_CARD, hover_color=BORDER_DIM,
            text_color=TEXT_MUTED, font=("Segoe UI", 10),
            corner_radius=8,
            command=lambda: [setattr(self, attr, "None"), callback()])
        none_btn.grid(row=0, column=0, padx=3, pady=3, sticky="nsew")

        for idx, f in enumerate(files):
            key = os.path.join(folder, f)

            if key not in self._picker_cache:
                try:
                    img   = Image.open(key).convert("RGB")
                    t     = crop_center(img, thumb, thumb)
                    self._picker_cache[key] = ctk.CTkImage(t, size=(thumb, thumb))
                except Exception:
                    self._picker_cache[key] = None

            ci = self._picker_cache.get(key)
            if not ci:
                continue

            row = (idx + 1) // cols
            col = (idx + 1) %  cols

            btn = ctk.CTkButton(
                scroll, image=ci, text="",
                width=thumb, height=thumb,
                fg_color=BG_CARD, hover_color=MAROON_DEEP,
                corner_radius=8,
                command=lambda x=f: [setattr(self, attr, x), callback()])
            btn._ctk_img = ci
            btn.grid(row=row, column=col, padx=3, pady=3, sticky="nsew")

    # ── Upload (Cloudinary) ───────────────────────────────────
    CDN_CLOUD_NAME    = "dfpqp7xe3"
    CDN_UPLOAD_PRESET = "Sakala"

    def _upload(self, path, folder="altr_memento", public_id=None):
        try:
            endpoint = (f"https://api.cloudinary.com/v1_1/"
                        f"{self.CDN_CLOUD_NAME}/image/upload")
            data = {
                "upload_preset": self.CDN_UPLOAD_PRESET,
                "folder":        folder,
            }
            if public_id:
                data["public_id"] = public_id
            with open(path, "rb") as fh:
                res = requests.post(endpoint, data=data,
                                    files={"file": fh}, timeout=40)
            if res.status_code == 200:
                return res.json()["secure_url"]
            print(f"[Cloudinary] Error {res.status_code}: {res.text[:120]}")
            return None
        except Exception as e:
            print(f"[Cloudinary] Upload error: {e}")
            return None

    def _upload_raw(self, path, folder="altr_memento", public_id=None):
        try:
            endpoint = (f"https://api.cloudinary.com/v1_1/"
                        f"{self.CDN_CLOUD_NAME}/raw/upload")
            data = {
                "upload_preset": self.CDN_UPLOAD_PRESET,
                "folder":        folder,
            }
            if public_id:
                data["public_id"] = public_id
            with open(path, "rb") as fh:
                res = requests.post(endpoint, data=data,
                                    files={"file": fh}, timeout=40)
            if res.status_code == 200:
                return res.json()["secure_url"]
            print(f"[Cloudinary/raw] Error {res.status_code}: {res.text[:120]}")
            return None
        except Exception as e:
            print(f"[Cloudinary/raw] Upload error: {e}")
            return None

    # ── QR Popup ─────────────────────────────────────────────
    def show_qr_popup(self, gallery_url):
        win = ctk.CTkToplevel(self)
        win.title("Scan to Download")
        win.geometry("420x560")
        win.attributes("-topmost", True)
        win.configure(fg_color=BG_BASE)

        ctk.CTkLabel(win, text="ALT/R Memento",
                     font=("Bahnschrift", 22, "bold"),
                     text_color=TEXT_PRIMARY).pack(pady=(28, 2))
        ctk.CTkLabel(win, text="Scan untuk melihat & download semua foto",
                     font=("Segoe UI Light", 11),
                     text_color=TEXT_MUTED).pack(pady=(0, 20))

        qr     = qrcode.make(gallery_url)
        qr_img = ctk.CTkImage(qr.get_image(), size=(260, 260))
        self._qr_img_ref = qr_img
        ctk.CTkLabel(win, image=qr_img, text="").pack()

        ctk.CTkLabel(win, text=gallery_url, font=("Segoe UI", 8),
                     text_color=TEXT_MUTED, wraplength=380).pack(pady=(10, 4))

        ctk.CTkButton(win, text="DONE", command=win.destroy,
                      fg_color=MAROON_DEEP, hover_color=MAROON_MID,
                      text_color=TEXT_PRIMARY, height=44,
                      font=("Bahnschrift", 13)).pack(pady=20)


if __name__ == "__main__":
    app = AltrPhotobooth()
    app.mainloop()