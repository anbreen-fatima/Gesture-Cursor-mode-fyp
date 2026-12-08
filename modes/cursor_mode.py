"""OWNER: cursor mode.

GESTURES
  Pointing  : index finger se cursor move (landmark 5 = index ki jad, tip nahi, taake pinch par cursor na hile)
  Click     : pinch (thumb + index tip) aur chhor do
  Double    : do baar jaldi jaldi pinch (single click ~0.35 sec baad lagta hai)
  Drag      : long pinch (0.5 sec pakdo), chhorne par drop
  Right click: fist (0.4 sec pakdo)
  Scroll    : index + middle upar (baqi folded), haath upar/neeche
  Voice     : "scroll up" / "scroll down"
Camera, MediaPipe aur Vosk yahan nahi hain, wo main.py aur voice.py sambhalte hain."""
import math
import time

import numpy as np
import pyautogui

from .base import BaseMode

pyautogui.PAUSE = 0


# ---------------- helpers ----------------
def dist(lm, a, b):
    return math.hypot(lm[a].x - lm[b].x, lm[a].y - lm[b].y)


def finger_up(lm, tip, pip):
    return lm[tip].y < lm[pip].y


def palm_size(lm):
    """Hand ka size: wrist-to-palm aur palm-width ka average.
    Pinch distance isi se divide hoti hai, to hand door/qareeb ho farq nahi padta."""
    return (dist(lm, 0, 9) + dist(lm, 5, 17)) / 2


def is_two_fingers_up(lm):
    return (finger_up(lm, 8, 6) and finger_up(lm, 12, 10)
            and not finger_up(lm, 16, 14) and not finger_up(lm, 20, 18))


def is_fist(lm):
    return not any(finger_up(lm, t, p) for t, p in ((8, 6), (12, 10), (16, 14), (20, 18)))


# ---------------- mode ----------------
class CursorMode(BaseMode):
    name = "cursor"
    voice_commands = ["scroll up", "scroll down"]

    def __init__(self, screen_w, screen_h):
        super().__init__(screen_w, screen_h)

        # ===== TUNING KNOBS (yahan se adjust karo) =====
        # ACTIVE BOX: camera ke andar ka dabba jo POORI screen cover karta hai.
        # Margin BARHAO = dabba chhota = kam haath hilana, corners asaan (par cursor thora zyada sensitive).
        self.fr_x = 140                   # left/right margin (camera pixels), try 100 - 200
        self.fr_y = 110                   # top/bottom margin, try 80 - 160
        self.edge_snap = 25               # screen ke kinare ke itne (screen px) qareeb ho to seedha kinare par
        self.track_lm = 5                 # 5 = index ki jad (stable), 8 = index tip, 9 = palm center
        # smoothing: dheere hilao -> bohat smooth, tez hilao -> responsive
        self.alpha_min = 0.07             # chhota = zyada smooth (0.04 - 0.15)
        self.alpha_max = 0.50
        self.speed_ref = 150              # itni (screen px) movement par alpha_max lagta hai
        self.deadzone = 6                 # isse chhota hilna ignore
        # pinch
        self.pinch_on, self.pinch_off = 0.25, 0.40   # hysteresis
        self.ref_hand_px = 120            # hand isse chhota ho to threshold barhta hai
        self.max_scale = 1.6              # hand chhota ho to threshold barhta hai, par itna zyada nahi
        self.ratio_alpha = 0.5            # pinch distance smoothing (1.0 = off)
        self.hold_threshold = 0.5         # sec: long pinch = drag
        # double click: pehle pinch ke baad itni der doosre pinch ka intezar. Single click itni der baad lagta hai.
        self.click_delay = 0.22        # chhota = single click fast, par double pinch mushkil (0.25 - 0.5)
        # right click (fist)
        self.fist_hold = 0.2              # sec: itni der fist pakdo
        # scroll
        self.scroll_confirm = 4           # frames
        self.scroll_sens = 3              # ulta chale to -3 kar do
        self.debug = False                # True: ratios print
        # ===============================================

        self.prev_x = self.prev_y = None
        self.pinch_active = False
        self.pinch_start = None
        self.dragging = False
        self.pending_click = None         # pehla click jo doosre pinch ke intezar mein hai
        self.r_ema = None
        self.fist_start = None
        self.fist_fired = False
        self.scroll_count = 0
        self.prev_scroll_y = None
        self._dbg = 0

    # ---------- BaseMode interface ----------
    def reset(self):
        """Hand gum / mode change / pause: drag release aur state clear."""
        if self.dragging:
            pyautogui.mouseUp()
        self.dragging = False
        self.pinch_active = False
        self.pinch_start = None
        self.pending_click = None
        self.fist_start = None
        self.fist_fired = False
        self.prev_scroll_y = None
        self.scroll_count = 0
        self.r_ema = None

    def process(self, lm, w, h):
        now = time.time()
        size_px = palm_size(lm) * w

        # ---- pending single click: doosra pinch nahi aaya to ab click bhejo ----
        if (self.pending_click is not None and not self.pinch_active
                and now - self.pending_click >= self.click_delay):
            self._flush_pending()

        # ---- SCROLL (index + middle) ----
        if is_two_fingers_up(lm):
            self.scroll_count += 1
            self._cancel_pinch_and_fist()
            if self.scroll_count >= self.scroll_confirm:
                y_px = lm[9].y * h
                if self.prev_scroll_y is not None:
                    delta = self.prev_scroll_y - y_px
                    if abs(delta) > 2:
                        pyautogui.scroll(int(delta * self.scroll_sens))
                self.prev_scroll_y = y_px
            return "SCROLL"                # cursor freeze rehta hai
        self.scroll_count = 0
        self.prev_scroll_y = None

        status = "POINTING"

        # ---- PINCH: click / double click / drag ----
        pinching = self._detect_pinch(lm, size_px)
        if pinching:
            self.fist_start, self.fist_fired = None, False
            if not self.pinch_active:
                self.pinch_active = True
                self.pinch_start = now
            elif not self.dragging and now - self.pinch_start >= self.hold_threshold:
                self._flush_pending()
                pyautogui.mouseDown()
                self.dragging = True
            status = "DRAG" if self.dragging else "PINCH"
        else:
            if self.pinch_active:
                self.pinch_active = False
                if self.dragging:
                    pyautogui.mouseUp()
                    self.dragging = False
                    status = "DROP"
                elif self.pending_click is not None:
                    pyautogui.doubleClick()         # doosra pinch aaya -> pakka double click
                    self.pending_click = None
                    status = "DOUBLE CLICK"
                else:
                    self.pending_click = now        # click thoda baad bhejenge (double ka intezar)
                    status = "CLICK"

            # ---- RIGHT CLICK: fist ----
            if is_fist(lm):
                if self.fist_start is None:
                    self.fist_start = now
                if not self.fist_fired and now - self.fist_start >= self.fist_hold:
                    pyautogui.rightClick()
                    self.fist_fired = True
                    status = "RIGHT CLICK"
                elif status == "POINTING":
                    status = "FIST"
            else:
                self.fist_start, self.fist_fired = None, False

        # ---- CURSOR MOVE ----
        # pinch (drag se pehle) aur fist ke dauran cursor freeze: click sahi jagah lage
        frozen = ((self.pinch_active and not self.dragging) or self.fist_start is not None
                  or self.pending_click is not None)
        if not frozen:
            self._move_cursor(lm[self.track_lm].x * w, lm[self.track_lm].y * h, w, h)
        return status

    def active_box(self, w, h):
        """main.py preview mein rectangle dikhane ke liye."""
        return self.fr_x, self.fr_y, w - self.fr_x, h - self.fr_y

    def handle_voice(self, text):
        if text == "scroll up":
            pyautogui.scroll(300)
            return "Scroll Up"
        if text == "scroll down":
            pyautogui.scroll(-300)
            return "Scroll Down"
        return None

    # ---------- internal ----------
    def _flush_pending(self):
        if self.pending_click is not None:
            pyautogui.click()
            self.pending_click = None

    def _cancel_pinch_and_fist(self):
        if self.dragging:
            pyautogui.mouseUp()
            self.dragging = False
        self.pinch_active, self.pinch_start = False, None
        self.fist_start, self.fist_fired = None, False

    def _move_cursor(self, x_px, y_px, w, h):
        # dabbe se bahar haath le jao to cursor kinare par clamp ho jata hai (corner tak pohanchna asaan)
        sx = float(np.interp(x_px, [self.fr_x, w - self.fr_x], [0, self.sw - 1]))
        sy = float(np.interp(y_px, [self.fr_y, h - self.fr_y], [0, self.sh - 1]))
        m = self.edge_snap
        sx = 0.0 if sx < m else (self.sw - 1.0 if sx > self.sw - 1 - m else sx)
        sy = 0.0 if sy < m else (self.sh - 1.0 if sy > self.sh - 1 - m else sy)
        if self.prev_x is None:           # pehli baar: current mouse position se shuru
            self.prev_x, self.prev_y = pyautogui.position()
        d = math.hypot(sx - self.prev_x, sy - self.prev_y)
        at_edge = sx in (0.0, self.sw - 1.0) or sy in (0.0, self.sh - 1.0)
        if d < (0.5 if at_edge else self.deadzone):   # kinare par deadzone nahi, taake pura pohanche
            return
        t = min(d / self.speed_ref, 1.0)
        alpha = self.alpha_min + (self.alpha_max - self.alpha_min) * t
        self.prev_x += (sx - self.prev_x) * alpha
        self.prev_y += (sy - self.prev_y) * alpha
        pyautogui.moveTo(self.prev_x, self.prev_y)

    def _detect_pinch(self, lm, size_px):
        size = max(palm_size(lm), 1e-6)
        # hand door ho (chhota dikhe) to threshold barha do, kyunke noise zyada hota hai
        scale = float(np.clip(self.ref_hand_px / max(size_px, 1.0), 1.0, self.max_scale))
        on, off = self.pinch_on * scale, self.pinch_off * scale

        r = dist(lm, 4, 8) / size
        self.r_ema = r if self.r_ema is None else self.r_ema + (r - self.r_ema) * self.ratio_alpha
        limit = off if self.pinch_active else on          # hysteresis

        if self.debug:
            self._dbg += 1
            if self._dbg % 10 == 0:
                print(f"pinch_ratio={self.r_ema:.2f} on={on:.2f} off={off:.2f} "
                      f"hand_px={size_px:.0f} fist={is_fist(lm)}")
        return self.r_ema < limit
