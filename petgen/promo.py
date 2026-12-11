"""Promo video of a finished pet: a ready-to-post vertical clip (1080x1920, 30 fps, H.264, silent) of the pet sitting
on a desktop, following a mouse cursor with its real head-tracking frames, doing a trick when clicked and dozing off
when the mouse stops. Built straight from the pet's files (look frames, stills, clips) with Pillow + ffmpeg, so it is
sharp, deterministic and needs no browser. Silent on purpose: creators add the platform's trending audio.

    python3 -m petgen.promo <pet dir or pet.zip> out.mp4 [--trick stand] [--name Chunky]
"""
import argparse, json, math, os, shutil, subprocess, tempfile, zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
FONTS = os.path.join(os.path.dirname(__file__), 'fonts')
SITE = 'desktopsidekicks.com'
P = 780                      # pet square on screen (px)
PX, PY = W - P + 40, 1560 - P     # pet square top-left: bottom-right corner, above the platforms' bottom UI band
APP_W = 400                  # the app's pet window at Normal size: the engine's gaze maths is in those pixels
FADE = 0.28                  # crossfade between clips (the engine's FADE_MS)


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


# ------------------------------------------------------------------ pet files
class Pet:
    def __init__(self, src):
        self.tmp = None
        if src.endswith('.zip'):
            self.tmp = tempfile.mkdtemp(prefix='promo_')
            with zipfile.ZipFile(src) as z:
                z.extractall(self.tmp)
            src = self.tmp
        self.dir = src
        self.m = json.load(open(os.path.join(src, 'manifest.json')))
        self.look = self.m['look']
        self.head = self.m.get('head', {'x': 0.5, 'y': 0.45})
        self.labels = self.m.get('labels') or {}
        self.stills = {k: self._img(f'stills/{k}.webp') for k in ('sit', 'sleep') if os.path.exists(os.path.join(src, f'stills/{k}.webp'))}
        self._look_cache, self._clips = {}, {}

    def _img(self, rel):
        im = Image.open(os.path.join(self.dir, rel)).convert('RGBA')
        return im.resize((P, P), Image.LANCZOS) if im.size[0] == self.look['frame'] else im

    def look_frame(self, r, c):
        """look frame r_c placed in a full transparent P x P square (as the engine draws it)"""
        if (r, c) not in self._look_cache:
            L, k = self.look, P / self.look['frame']
            sq = Image.new('RGBA', (P, P))
            im = Image.open(os.path.join(self.dir, f'look/{r}_{c}.webp')).convert('RGBA')
            im = im.resize((round(L['w'] * k), round(L['h'] * k)), Image.LANCZOS)
            sq.alpha_composite(im, (round(L['x'] * k), round(L['y'] * k)))
            self._look_cache[(r, c)] = sq
        return self._look_cache[(r, c)]

    def clip(self, name):
        """all frames of a clip as P x P RGBA images (VP9 alpha needs the libvpx decoder)"""
        if name not in self._clips:
            path = os.path.join(self.dir, f'clips/{name}.webm')
            f = self.look['frame']
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-c:v', 'libvpx-vp9', '-i', path, '-f', 'rawvideo',
                                  '-pix_fmt', 'rgba', '-'], capture_output=True, check=True).stdout
            n = len(raw) // (f * f * 4)
            arr = np.frombuffer(raw, np.uint8)[:n * f * f * 4].reshape(n, f, f, 4)
            fps = 24.0
            try:
                fr = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                     'stream=r_frame_rate', '-of', 'csv=p=0', path], capture_output=True, text=True).stdout.strip()
                a, b = fr.split('/')
                fps = float(a) / float(b)
            except Exception:  # noqa: BLE001
                pass
            self._clips[name] = ([Image.fromarray(a).resize((P, P), Image.LANCZOS) for a in arr], fps)
        return self._clips[name]

    def has_clip(self, name):
        return os.path.exists(os.path.join(self.dir, f'clips/{name}.webm'))

    def close(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------------ the desktop
def wallpaper():
    """a soft, generic 'modern OS' wallpaper: dusk gradient with blurred colour blobs"""
    y = np.linspace(0, 1, H)[:, None]
    top, bot = np.array([46, 58, 112]), np.array([233, 150, 122])
    base = (top + (bot - top) * (y ** 1.2)[..., None]) * np.ones((1, W, 1))
    im = Image.fromarray(base.astype(np.uint8), 'RGB').convert('RGBA')
    blobs = Image.new('RGBA', (W, H))
    d = ImageDraw.Draw(blobs)
    for (cx, cy, r, col) in [(180, 520, 420, (120, 92, 200, 150)), (930, 880, 460, (255, 170, 120, 120)),
                             (420, 1500, 520, (250, 120, 150, 110)), (860, 260, 300, (90, 150, 230, 120))]:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
    im.alpha_composite(blobs.filter(ImageFilter.GaussianBlur(160)))
    return im


def window(x0, y0, x1, y1, title, body):
    """a generic app window with a drop shadow; body(draw, x0, y0, x1, y1) fills the content area"""
    layer = Image.new('RGBA', (W, H))
    sh = Image.new('RGBA', (W, H))
    ImageDraw.Draw(sh).rounded_rectangle((x0 + 6, y0 + 22, x1 + 6, y1 + 30), 26, fill=(0, 0, 0, 110))
    layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(28)))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x0, y0, x1, y1), 24, fill=(250, 250, 252, 255))
    d.rounded_rectangle((x0, y0, x1, y0 + 74), 24, fill=(236, 236, 240, 255))
    d.rectangle((x0, y0 + 50, x1, y0 + 74), fill=(236, 236, 240, 255))
    d.line((x0, y0 + 74, x1, y0 + 74), fill=(215, 215, 222, 255), width=2)
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        cx = x0 + 40 + i * 38
        d.ellipse((cx - 12, y0 + 25, cx + 12, y0 + 49), fill=c + (255,))
    t = font('Inter-SemiBold.otf', 30)
    tw = d.textlength(title, font=t)
    d.text(((x0 + x1 - tw) / 2, y0 + 20), title, font=t, fill=(70, 70, 80, 255))
    body(d, x0, y0 + 74, x1, y1)
    return layer


def doc_body(d, x0, y0, x1, y1):
    d.text((x0 + 56, y0 + 50), 'Weekly plan', font=font('InterDisplay-Bold.otf', 54), fill=(30, 30, 40, 255))
    y = y0 + 150
    widths = [0.92, 0.85, 0.6, None, 0.9, 0.95, 0.7, None, 0.88, 0.8, 0.5]
    for w in widths:
        if w is None:
            y += 34
            continue
        d.rounded_rectangle((x0 + 56, y, x0 + 56 + (x1 - x0 - 112) * w, y + 18), 9, fill=(212, 214, 224, 255))
        y += 46


def note_body(d, x0, y0, x1, y1):
    d.rectangle((x0, y0, x1, y1 - 24), fill=(255, 243, 176, 255))
    d.rounded_rectangle((x0, y1 - 48, x1, y1), 24, fill=(255, 243, 176, 255))
    f = font('Inter-Medium.otf', 32)
    for i, line in enumerate(['- walk the dog', '- buy treats', '- ship it!']):
        d.text((x0 + 30, y0 + 30 + i * 52), line, font=f, fill=(90, 74, 20, 255))


def menubar(im):
    d = ImageDraw.Draw(im)
    bar = Image.new('RGBA', (W, 56), (255, 255, 255, 70))
    im.alpha_composite(bar)
    f = font('Inter-SemiBold.otf', 26)
    x = 34
    for item in ['Desktop', 'File', 'Edit', 'View', 'Window', 'Help']:
        d.text((x, 13), item, font=f, fill=(255, 255, 255, 235))
        x += d.textlength(item, font=f) + 34
    clock = 'Tue 9:41'
    d.text((W - 34 - d.textlength(clock, font=f), 13), clock, font=f, fill=(255, 255, 255, 235))


def desktop():
    im = wallpaper()
    im.alpha_composite(window(60, 420, 860, 1180, 'Weekly plan.doc', doc_body))
    im.alpha_composite(window(640, 760, 1010, 1130, 'Notes', note_body))
    menubar(im)
    return im


def shadow():
    """the engine's soft ground shadow under the pet (drawShadow, GROUND_Y 0.96)"""
    sh = Image.new('RGBA', (P, P))
    d = ImageDraw.Draw(sh)
    cx, cy = P / 2, P * 0.96
    d.ellipse((cx - P * 0.34, cy - P * 0.04, cx + P * 0.34, cy + P * 0.04), fill=(0, 0, 0, 80))
    return sh.filter(ImageFilter.GaussianBlur(18))


def cursor_sprite():
    s = 2.2
    pts = [(0, 0), (0, 17), (4.2, 13), (7, 19.5), (9.6, 18.4), (6.9, 12.2), (12.4, 12.2)]
    pts = [(4 + x * s * 1.6, 4 + y * s * 1.6) for x, y in pts]
    im = Image.new('RGBA', (80, 90))
    sh = Image.new('RGBA', (80, 90))
    ImageDraw.Draw(sh).polygon([(x + 3, y + 5) for x, y in pts], fill=(0, 0, 0, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)))
    d = ImageDraw.Draw(im)
    d.polygon(pts, fill=(255, 255, 255, 255))
    d.line(pts + [pts[0]], fill=(0, 0, 0, 255), width=3, joint='curve')
    return im


def caption(im, text, y, alpha=1.0, size=58):
    """TikTok-style caption: dark text on a white rounded box, centred"""
    if alpha <= 0 or not text:
        return
    f = font('InterDisplay-Bold.otf', size)
    layer = Image.new('RGBA', (W, H))
    d = ImageDraw.Draw(layer)
    lines = text.split('\n')
    lh = size * 1.22
    widths = [d.textlength(l, font=f) for l in lines]
    bw, bh = max(widths) + 70, lh * len(lines) + 44
    x0 = (W - bw) / 2
    d.rounded_rectangle((x0, y, x0 + bw, y + bh), 28, fill=(255, 255, 255, 245))
    for i, l in enumerate(lines):
        d.text(((W - widths[i]) / 2, y + 20 + i * lh), l, font=f, fill=(20, 20, 28, 255))
    if alpha < 1:
        layer.putalpha(layer.getchannel('A').point(lambda a: int(a * alpha)))
    im.alpha_composite(layer)


# ------------------------------------------------------------------ the script
def ease(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


def path_point(keys, t):
    """cursor position at time t on smooth moves between (time, x, y) keys (eased segments)"""
    if t <= keys[0][0]:
        return keys[0][1:]
    for (t0, x0, y0), (t1, x1, y1) in zip(keys, keys[1:]):
        if t <= t1:
            a = ease((t - t0) / (t1 - t0)) if t1 > t0 else 1
            return x0 + (x1 - x0) * a, y0 + (y1 - y0) * a
    return keys[-1][1:]


def render(pet_src, out, trick='stand', name=None, hook=None):
    pet = Pet(pet_src)
    name = name or pet.m.get('name') or 'My pet'
    if not pet.has_clip(trick):
        trick = next((c for c in ('stand', 'wag', 'puppy', 'bark') if pet.has_clip(c)), None)
    trick_label = (pet.labels.get(trick) or {'stand': 'Stand up', 'wag': 'Happy wiggle', 'puppy': 'Puppy eyes',
                                               'bark': 'Bark'}.get(trick, 'Tricks')) if trick else None
    bg, sh, cur = desktop(), shadow(), cursor_sprite()
    hx, hy = PX + pet.head['x'] * P, PY + pet.head['y'] * P

    # timeline (s): follow the mouse, click -> trick, mouse rests -> falls asleep, end card
    T_FOLLOW = 6.6
    t_trick = T_FOLLOW + 0.5
    trick_len = len(pet.clip(trick)[0]) / pet.clip(trick)[1] if trick else 0
    t_rest = t_trick + trick_len + 0.6
    sleepy = pet.has_clip('fall_asleep')
    t_sleep = t_rest + 1.0
    sleep_len = (len(pet.clip('fall_asleep')[0]) / pet.clip('fall_asleep')[1]) if sleepy else 0
    t_end = t_sleep + sleep_len + 1.2
    total = t_end + 3.0

    keys = [(0.0, 560, 1250), (1.2, 160, 470), (2.4, 950, 400), (3.5, 230, 1180), (4.6, 330, 1780),
            (5.6, 120, 640), (T_FOLLOW, hx - 40, hy + 120),                   # ...onto the pet, click
            (t_trick + 0.9, hx - 40, hy + 120), (t_trick + 1.8, 330, 520),    # away while the trick plays
            (t_rest, 300, 560)]                                               # and rests: nap time
    clicks = [T_FOLLOW + 0.15]

    u, v, vu, vv = 2.0, 1.0, 0.0, 0.0
    lc = lr = None
    M = pet.look
    vs = M.get('v') if M.get('v') and len(M['v']) == M['rows'] else None

    def row_at(vv_):
        if not vs:
            return vv_ / 2 * (M['rows'] - 1)
        if vv_ <= vs[0]:
            return 0
        for r in range(1, len(vs)):
            if vv_ <= vs[r]:
                return r - 1 + (vv_ - vs[r - 1]) / (vs[r] - vs[r - 1])
        return len(vs) - 1

    def clip_frame(name_, t):
        frames, fps = pet.clip(name_)
        return frames[min(len(frames) - 1, int(t * fps))]

    def gaze_frame(t, cx, cy, centre):
        nonlocal u, v, vu, vv, lc, lr
        tu, tv = 2.0, 1.0
        if not centre:
            k_px = APP_W / P                       # our pet is bigger than the app's: same angles
            dx, dy = (cx - hx) * k_px, (cy - hy) * k_px
            near = math.hypot(dx / APP_W, dy / APP_W)
            k = min(1, max(0, (near - 0.12) / 0.18))
            tu = 2 + 2 * math.tanh(dx / 380) * k
            tv = 1 + math.tanh(dy / 260) * k
        dt, w = 1 / FPS, (30 if centre else 24)
        for _ in range(4):                         # spring in 4 substeps per frame (stable at 30 fps)
            h = dt / 4
            vu += (w * w * (tu - u) - 2 * w * vu) * h
            vv += (w * w * (tv - v) - 2 * w * vv) * h
            u = min(4, max(0, u + vu * h))
            v = min(2, max(0, v + vv * h))
        x = u / 4 * (M['cols'] - 1)
        y = row_at(v)
        lc = lc if lc is not None and abs(x - lc) < 0.85 else round(x)
        lr = lr if lr is not None and abs(y - lr) < 0.75 else round(y)
        return pet.look_frame(int(lr), int(lc))

    def pet_layer(t, cx, cy):
        """the pet at time t (with crossfades at every cut, like the engine)"""
        def state(tt):
            if trick and t_trick <= tt < t_trick + trick_len:
                return ('clip', trick, tt - t_trick)
            if sleepy and t_sleep <= tt < t_sleep + sleep_len:
                return ('clip', 'fall_asleep', tt - t_sleep)
            if sleepy and tt >= t_sleep + sleep_len:
                if pet.has_clip('sleep_loop'):
                    frames, fps = pet.clip('sleep_loop')
                    return ('clip', 'sleep_loop', (tt - t_sleep - sleep_len) % (len(frames) / fps))
                return ('still', 'sleep', 0)
            return ('gaze', None, 0)
        s = state(t)
        if s[0] == 'gaze':
            centre = T_FOLLOW <= t < t_trick or (t_rest <= t < t_sleep)
            im = gaze_frame(t, cx, cy, centre)
        elif s[0] == 'clip':
            im = clip_frame(s[1], s[2])
        else:
            im = pet.stills.get('sleep') or pet.stills['sit']
        # crossfade into each new state from the previous one (FADE seconds)
        for cut in (t_trick, t_trick + trick_len, t_sleep, t_sleep + sleep_len):
            if cut <= t < cut + FADE and state(cut - 1e-3)[0:2] != s[0:2]:
                p = state(cut - 1e-3)
                prev = (clip_frame(p[1], p[2]) if p[0] == 'clip' else
                        pet.look_frame(int(lr if lr is not None else 2), int(lc if lc is not None else 16)) if p[0] == 'gaze' else pet.stills['sit'])
                im = Image.blend(prev, im, ease((t - cut) / FADE))
        return im

    proc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                             '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'medium', '-crf', '19',
                             '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out], stdin=subprocess.PIPE)
    hook = hook or f'POV: {name} lives on\nmy desktop now'
    n = int(total * FPS)
    for i in range(n):
        t = i / FPS
        cx, cy = path_point(keys, t)
        frame = bg.copy()
        frame.alpha_composite(sh, (PX, PY))
        frame.alpha_composite(pet_layer(t, cx, cy), (PX, PY))
        # cursor (hidden once he's asleep: the mouse is resting) + click ripple
        if t < t_end - 0.3:
            for c in clicks:
                if c <= t < c + 0.45:
                    a = (t - c) / 0.45
                    r = 20 + 50 * a
                    rip = Image.new('RGBA', (W, H))
                    ImageDraw.Draw(rip).ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 255, 255, int(230 * (1 - a))), width=6)
                    frame.alpha_composite(rip)
            frame.alpha_composite(cur, (int(cx) - 4, int(cy) - 4))
        # captions
        fade = lambda a, b: min(1, (t - a) / 0.25, (b - t) / 0.25)
        if t < 3.2:
            caption(frame, hook, 230, fade(-1, 3.2), 66)
        elif t < T_FOLLOW + 0.4:
            caption(frame, f'{name} follows my mouse', 230, fade(3.2, T_FOLLOW + 0.4))
        elif trick and t < t_trick + trick_len:
            caption(frame, f'Click for tricks: {trick_label.lower()}', 230, fade(T_FOLLOW + 0.4, t_trick + trick_len))
        elif sleepy and t_rest <= t < t_end:
            caption(frame, 'Takes a nap when I take a break', 230, fade(t_rest, t_end))
        if t >= t_end:                             # end card
            a = ease((t - t_end) / 0.5)
            veil = Image.new('RGBA', (W, H), (18, 18, 30, int(175 * a)))
            frame.alpha_composite(veil)
            caption(frame, 'Turn your pet into a\ndesktop buddy', 640, a, 70)
            caption(frame, 'Made from 4 photos  ·  Mac & Windows', 900, a, 42)
            caption(frame, SITE, 1040, a, 56)
        proc.stdin.write(frame.convert('RGB').tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError('ffmpeg failed')
    pet.close()
    return {'seconds': round(total, 1), 'trick': trick}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('pet')
    ap.add_argument('out')
    ap.add_argument('--trick', default='stand')
    ap.add_argument('--name')
    a = ap.parse_args()
    print(render(a.pet, a.out, a.trick, a.name))
