"""Promo video of a finished pet: a ready-to-post vertical clip (1080x1920, 30 fps, H.264 + AAC) of the pet sitting on
a realistic desktop (wallpaper, faded folders and files, menu bar, dock), following a mouse cursor with its real
head-tracking frames, doing a trick when clicked and dozing off when the mouse rests, then an end card.

Narration: one line per beat, spoken by a text-to-speech voice (GPTProto /v1/audio/speech, cached by text) with
word-by-word captions in sync; a soft music bed (made here, no licence needed) ducks under the voice, plus a click
sound. If no voice is available the video is made with captions + music only (`narrated: False` in the result).

Built straight from the pet's files (look frames, stills, clips) with Pillow + ffmpeg: sharp, deterministic, no
browser, no AI cost except the voice (~1c per video; lines are cached, so re-renders are free).

    python3 -m petgen.promo <pet dir or pet.zip> out.mp4 [--trick stand] [--name Chunky] [--sex male]
"""
import argparse, hashlib, json, math, os, shutil, subprocess, tempfile, time, zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, SR = 1080, 1920, 30, 48000
HERE = os.path.dirname(__file__)
FONTS = os.path.join(HERE, 'fonts')
ASSETS = os.path.join(HERE, 'promo_assets')
SITE = 'desktopsidekicks.com'
P = 1000                        # pet square on screen (px); the pet sits in its lower middle
PX = W - P + 70                # square left: the pet's body ends up in the bottom-right, like the app
GROUND = 1690                   # where the pet's paws meet the desktop (just above the dock)
PY = GROUND - int(0.96 * P)
APP_W = 400                     # the app's pet window at Normal size: the engine's gaze maths is in those pixels
TRICK_SPEED = 1.3               # the trick plays a little faster: a 7 s clip left a long silent stretch
TRICK_SAY = {'wag': 'does happy wiggles', 'stand': 'stands up and begs', 'puppy': 'does puppy eyes',
             'bark': 'barks', 'eat': 'eats a treat'}   # the line for a second trick: "And she does happy wiggles!"
FADE = 0.28                     # crossfade between clips (the engine's FADE_MS)
TTS_CACHE = os.environ.get('PROMO_TTS_CACHE', os.path.expanduser('~/.cache/petgen/tts'))
VOICE = os.environ.get('PROMO_VOICE', 'coral')
ELEVEN_VOICE = os.environ.get('PROMO_ELEVEN_VOICE', 'FGY2WhTYpPnrIDTdsKH5')   # Laura (owner's pick, Dec 11)
ELEVEN_MODEL = os.environ.get('PROMO_ELEVEN_MODEL', 'eleven_v3')   # v3 sounds far less robotic than multilingual_v2


def _find_ffmpeg():
    exe = shutil.which('ffmpeg')
    if exe:
        return exe
    try:                                   # pip install imageio-ffmpeg: a static ffmpeg (with libvpx) anywhere
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return 'ffmpeg'


FFMPEG = _find_ffmpeg()


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def ease_out(t):
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


# ------------------------------------------------------------------ pet files
def defringe(im):
    """pull the cut-out edge in by a pixel and soften it: a keyed edge keeps a faint light rim that shows on a
    dark wallpaper"""
    a = im.getchannel('A').filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.7))
    im.putalpha(a)
    return im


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
        self.stills = {k: self._img(f'stills/{k}.webp') for k in ('sit', 'sleep')
                       if os.path.exists(os.path.join(src, f'stills/{k}.webp'))}
        self._look_cache, self._clips = {}, {}

    def _img(self, rel):
        im = Image.open(os.path.join(self.dir, rel)).convert('RGBA')
        return defringe(im.resize((P, P), Image.LANCZOS))

    def look_frame(self, r, c):
        """look frame r_c placed in a full transparent P x P square (as the engine draws it)"""
        if (r, c) not in self._look_cache:
            L, k = self.look, P / self.look['frame']
            sq = Image.new('RGBA', (P, P))
            im = Image.open(os.path.join(self.dir, f'look/{r}_{c}.webp')).convert('RGBA')
            im = im.resize((round(L['w'] * k), round(L['h'] * k)), Image.LANCZOS)
            sq.alpha_composite(im, (round(L['x'] * k), round(L['y'] * k)))
            self._look_cache[(r, c)] = defringe(sq)
        return self._look_cache[(r, c)]

    def has_clip(self, name):
        return os.path.exists(os.path.join(self.dir, f'clips/{name}.webm'))

    def clip(self, name):
        """(frames as P x P RGBA images, fps); VP9 alpha needs the libvpx decoder"""
        if name not in self._clips:
            path = os.path.join(self.dir, f'clips/{name}.webm')
            f = self.look['frame']
            raw = subprocess.run([FFMPEG, '-v', 'error', '-c:v', 'libvpx-vp9', '-i', path, '-f', 'rawvideo',
                                  '-pix_fmt', 'rgba', '-'], capture_output=True, check=True).stdout
            n = len(raw) // (f * f * 4)
            arr = np.frombuffer(raw, np.uint8)[:n * f * f * 4].reshape(n, f, f, 4)
            fps = 24.0
            try:
                fr = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                     'stream=r_frame_rate', '-of', 'csv=p=0', path], capture_output=True,
                                    text=True).stdout.strip()
                a, b = fr.split('/')
                fps = float(a) / float(b)
            except Exception:  # noqa: BLE001
                pass
            self._clips[name] = ([defringe(Image.fromarray(a).resize((P, P), Image.LANCZOS)) for a in arr], fps)
        return self._clips[name]

    def clip_len(self, name):
        frames, fps = self.clip(name)
        return len(frames) / fps

    def close(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------------ the desktop
def _ss(draw_fn, w, h, s=3):
    """draw at s x size and scale down: smooth anti-aliased icons"""
    big = Image.new('RGBA', (w * s, h * s))
    draw_fn(ImageDraw.Draw(big), s)
    return big.resize((w, h), Image.LANCZOS)


def folder_icon(size=150):
    def d(dr, s):
        w, h = size * s, size * s
        tab = (0.10 * w, 0.20 * h, 0.46 * w, 0.34 * h)
        dr.rounded_rectangle(tab, 0.05 * w, fill=(84, 158, 236, 255))
        dr.rounded_rectangle((0.06 * w, 0.27 * h, 0.94 * w, 0.84 * h), 0.07 * w, fill=(84, 158, 236, 255))
        dr.rounded_rectangle((0.06 * w, 0.35 * h, 0.94 * w, 0.86 * h), 0.07 * w, fill=(118, 186, 250, 255))
        dr.line((0.06 * w, 0.36 * h, 0.94 * w, 0.36 * h), fill=(160, 210, 255, 255), width=int(0.012 * w))
    return _ss(d, size, size)


def doc_icon(size=150, badge=None, badge_col=(229, 72, 72)):
    def d(dr, s):
        w, h = size * s, size * s
        x0, y0, x1, y1 = 0.22 * w, 0.10 * h, 0.78 * w, 0.90 * h
        fold = 0.16 * w
        dr.polygon([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)], fill=(252, 252, 252, 255))
        dr.polygon([(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)], fill=(214, 216, 224, 255))
        for i in range(6):
            yy = y0 + 0.24 * h + i * 0.075 * h
            dr.rounded_rectangle((x0 + 0.06 * w, yy, x1 - 0.06 * w - (0.12 * w if i % 3 == 2 else 0), yy + 0.022 * h),
                                 0.01 * w, fill=(205, 208, 218, 255))
        if badge:
            dr.rounded_rectangle((x0 - 0.04 * w, 0.66 * h, x0 + 0.34 * w, 0.80 * h), 0.03 * w, fill=badge_col + (255,))
            f = font('InterDisplay-Bold.otf', int(0.10 * h))
            tw = dr.textlength(badge, font=f)
            dr.text((x0 + 0.15 * w - tw / 2, 0.665 * h), badge, font=f, fill=(255, 255, 255, 255))
    return _ss(d, size, size)


def image_icon(size=150):
    def d(dr, s):
        w, h = size * s, size * s
        x0, y0, x1, y1 = 0.12 * w, 0.22 * h, 0.88 * w, 0.78 * h
        dr.rounded_rectangle((x0, y0, x1, y1), 0.03 * w, fill=(255, 255, 255, 255))
        ix0, iy0, ix1, iy1 = x0 + 0.04 * w, y0 + 0.04 * h, x1 - 0.04 * w, y1 - 0.04 * h
        dr.rectangle((ix0, iy0, ix1, iy1), fill=(150, 200, 240, 255))
        dr.polygon([(ix0, iy1), (ix0 + 0.25 * w, iy0 + 0.22 * h), (ix0 + 0.45 * w, iy1)], fill=(90, 150, 110, 255))
        dr.polygon([(ix0 + 0.28 * w, iy1), (ix0 + 0.50 * w, iy0 + 0.12 * h), (ix1, iy1)], fill=(70, 125, 95, 255))
        dr.ellipse((ix1 - 0.17 * w, iy0 + 0.04 * h, ix1 - 0.07 * w, iy0 + 0.14 * h), fill=(255, 226, 120, 255))
    return _ss(d, size, size)


def desktop_icons(im):
    """faded folders and files, like a real (a little messy) desktop"""
    layer = Image.new('RGBA', (W, H))
    f = font('Inter-SemiBold.otf', 25)
    items = [  # (x centre, y top, icon, label)
        (125, 330, folder_icon(), 'Work'),
        (125, 530, folder_icon(), 'Photos'),
        (125, 730, doc_icon(badge='PDF'), 'Invoice-Dec.pdf'),
        (125, 930, folder_icon(), 'Taxes 2026'),
        (125, 1130, image_icon(), 'Screenshot\n2026-12-10.png'),
        (955, 330, folder_icon(), 'Projects'),
        (955, 530, doc_icon(badge='DOC', badge_col=(52, 110, 230)), 'Notes.docx'),
        (955, 730, folder_icon(), 'Downloads'),
    ]
    d = ImageDraw.Draw(layer)
    for cx, y, icon, label in items:
        layer.alpha_composite(icon, (cx - 75, y))
        for i, line in enumerate(label.split('\n')):
            tw = d.textlength(line, font=f)
            x, ty = cx - tw / 2, y + 156 + i * 32
            d.text((x + 1, ty + 2), line, font=f, fill=(0, 0, 0, 120))
            d.text((x, ty), line, font=f, fill=(255, 255, 255, 255))
    layer.putalpha(layer.getchannel('A').point(lambda a: int(a * 0.62)))      # faded into the background
    im.alpha_composite(layer)


def frosted(im, box, radius, tint=(255, 255, 255, 60), blur=30):
    """glass panel: blurred wallpaper under a light tint, with a fine edge"""
    x0, y0, x1, y1 = box
    region = im.crop(box).filter(ImageFilter.GaussianBlur(blur))
    mask = Image.new('L', region.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius, fill=255)
    panel = Image.alpha_composite(region, Image.new('RGBA', region.size, tint))
    im.paste(panel, (x0, y0), mask)
    ImageDraw.Draw(im).rounded_rectangle(box, radius, outline=(255, 255, 255, 90), width=2)


def menubar(im):
    frosted(im, (0, 0, W, 58), 0, tint=(255, 255, 255, 55), blur=24)
    d = ImageDraw.Draw(im)
    f, fb = font('Inter-SemiBold.otf', 26), font('InterDisplay-Bold.otf', 27)
    x = 34
    for i, item in enumerate(['Desktop', 'File', 'Edit', 'View', 'Window', 'Help']):
        d.text((x, 14), item, font=fb if i == 0 else f, fill=(255, 255, 255, 240))
        x += d.textlength(item, font=fb if i == 0 else f) + 32
    clock = 'Tue Dec 9  9:41 AM'
    cx = W - 34 - d.textlength(clock, font=f)
    d.text((cx, 14), clock, font=f, fill=(255, 255, 255, 240))
    # battery + wifi glyphs
    bx = cx - 70
    d.rounded_rectangle((bx, 20, bx + 40, 40), 5, outline=(255, 255, 255, 230), width=2)
    d.rectangle((bx + 4, 24, bx + 30, 36), fill=(255, 255, 255, 230))
    d.rectangle((bx + 41, 26, bx + 44, 34), fill=(255, 255, 255, 230))
    wx, wy = bx - 34, 40
    for r in (20, 13, 6):
        d.arc((wx - r, wy - r, wx + r, wy + r), 225, 315, fill=(255, 255, 255, 230), width=3)


EMOJI_FONT = '/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf'


def emoji_img(ch, size):
    """a colour emoji as an RGBA image, longest side = size"""
    ef = ImageFont.truetype(EMOJI_FONT, 109)
    im = Image.new('RGBA', (160, 160))
    ImageDraw.Draw(im).text((10, 10), ch, font=ef, embedded_color=True)
    im = im.crop(im.getbbox())
    k = size / max(im.size)
    return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)


def app_icon(s, top, bottom, glyph=None, draw=None, white=False):
    """a macOS-style app icon: squircle with a soft vertical gradient, a fine top highlight and a glyph"""
    k = 3
    big = Image.new('RGBA', (s * k, s * k))
    d = ImageDraw.Draw(big)
    for yy in range(s * k):
        a = yy / (s * k)
        d.line((0, yy, s * k, yy), fill=tuple(int(top[j] + (bottom[j] - top[j]) * a) for j in range(3)) + (255,))
    if draw:
        draw(d, s * k)
    gloss = Image.new('RGBA', (s * k, s * k))     # soft light from above: reads as a rendered, glassy icon
    gd = ImageDraw.Draw(gloss)
    for yy in range(int(s * k * 0.55)):
        gd.line((0, yy, s * k, yy), fill=(255, 255, 255, int(70 * (1 - yy / (s * k * 0.55)) ** 1.6)))
    for yy in range(int(s * k * 0.25)):
        y2 = s * k - 1 - yy
        gd.line((0, y2, s * k, y2), fill=(0, 0, 0, int(40 * (1 - yy / (s * k * 0.25)) ** 1.6)))
    big.alpha_composite(gloss)
    m = Image.new('L', (s * k, s * k))
    ImageDraw.Draw(m).rounded_rectangle((0, 0, s * k - 1, s * k - 1), int(0.225 * s * k), fill=255)
    big.putalpha(m)
    ImageDraw.Draw(big).rounded_rectangle((1, 1, s * k - 2, s * k - 2), int(0.225 * s * k),
                                          outline=(255, 255, 255, 70), width=k)
    ic = big.resize((s, s), Image.LANCZOS)
    if glyph:
        e = emoji_img(glyph, int(s * 0.62))
        if white:
            e = Image.merge('RGBA', (*Image.new('RGB', e.size, (255, 255, 255)).split(), e.getchannel('A')))
        gs = Image.new('RGBA', ic.size)               # a small drop shadow under the glyph
        gs.alpha_composite(Image.merge('RGBA', (*Image.new('RGB', e.size, (0, 0, 0)).split(),
                                                e.getchannel('A').point(lambda v: v * 45 // 255))),
                           ((s - e.width) // 2, (s - e.height) // 2 + 2))
        ic.alpha_composite(gs.filter(ImageFilter.GaussianBlur(1.5)))
        ic.alpha_composite(e, ((s - e.width) // 2, (s - e.height) // 2))
    return ic


def _calendar(d, S):
    d.rectangle((0, 0, S, S), fill=(255, 255, 255, 255))
    d.rectangle((0, 0, S, int(S * 0.27)), fill=(255, 59, 48, 255))
    f1 = ImageFont.truetype(os.path.join(FONTS, 'InterDisplay-Bold.otf'), int(S * 0.17))
    f2 = ImageFont.truetype(os.path.join(FONTS, 'Inter-Medium.otf'), int(S * 0.52))
    for txt, f, y, col in (('TUE', f1, S * 0.045, (255, 255, 255)), ('9', f2, S * 0.3, (30, 30, 34))):
        tw = d.textlength(txt, font=f)
        d.text(((S - tw) / 2, y), txt, font=f, fill=col + (255,))


def _notes(d, S):
    d.rectangle((0, 0, S, S), fill=(255, 253, 245, 255))
    d.rectangle((0, 0, S, int(S * 0.24)), fill=(255, 204, 0, 255))
    for i in range(4):
        y = S * (0.42 + i * 0.14)
        d.line((S * 0.12, y, S * 0.88, y), fill=(205, 200, 190, 255), width=max(1, S // 60))


def dock(im):
    s, gap = 92, 16
    icons = [app_icon(s, (90, 200, 250), (10, 110, 230), '🧭'),          # browser
             app_icon(s, (255, 255, 255), (255, 255, 255), None, _calendar),
             app_icon(s, (110, 220, 110), (30, 175, 70), '💬'),          # messages
             app_icon(s, (100, 180, 255), (20, 120, 240), '✉️'),          # mail
             app_icon(s, (255, 255, 255), (240, 240, 240), '🌼'),         # photos
             app_icon(s, (255, 100, 130), (250, 40, 80), '🎵', white=True),           # music
             app_icon(s, (255, 255, 255), (255, 255, 255), None, _notes),
             app_icon(s, (175, 178, 188), (110, 112, 122), '⚙️', white=True),           # settings
             app_icon(s, (60, 60, 70), (25, 25, 30), '🖥️')]              # terminal-ish
    n = len(icons)
    w = n * s + (n + 1) * gap
    x0, y0 = (W - w) // 2, 1740
    frosted(im, (x0, y0, x0 + w, y0 + s + 2 * gap), 36, tint=(255, 255, 255, 70), blur=30)
    for i, ic in enumerate(icons):
        sh = Image.new('RGBA', (s + 20, s + 20))
        ImageDraw.Draw(sh).rounded_rectangle((10, 14, s + 10, s + 14), 22, fill=(0, 0, 0, 70))
        sh = sh.filter(ImageFilter.GaussianBlur(5))
        x = x0 + gap + i * (s + gap)
        im.alpha_composite(sh, (x - 10, y0 + gap - 10))
        im.alpha_composite(ic, (x, y0 + gap))
        if i in (0, 2, 5):                  # running-app dots
            ImageDraw.Draw(im).ellipse((x + s / 2 - 4, y0 + gap + s + 5, x + s / 2 + 4, y0 + gap + s + 13),
                                       fill=(255, 255, 255, 200))


def desktop(hue=0):
    im = Image.open(os.path.join(ASSETS, 'wallpaper.jpg')).convert('RGB').resize((W, H), Image.LANCZOS)
    if hue:                                   # another colour of the same wallpaper (degrees around the colour wheel)
        h, s_, v = im.convert('HSV').split()
        h = h.point(lambda x: (x + int(hue / 360 * 256)) % 256)
        im = Image.merge('HSV', (h, s_, v)).convert('RGB')
    im = im.convert('RGBA')
    desktop_icons(im)
    dock(im)
    bar = im.copy()
    menubar(bar)
    return im, bar.crop((0, 0, W, 58))


def shadow():
    """the engine's soft ground shadow under the pet (drawShadow, GROUND_Y 0.96)"""
    sh = Image.new('RGBA', (P, P))
    d = ImageDraw.Draw(sh)
    cx, cy = P / 2, P * 0.96
    d.ellipse((cx - P * 0.30, cy - P * 0.035, cx + P * 0.30, cy + P * 0.035), fill=(20, 10, 30, 95))
    return sh.filter(ImageFilter.GaussianBlur(20))


def cursor_sprite(scale=1.0):
    pts = [(0, 0), (0, 17), (4.2, 13), (7, 19.5), (9.6, 18.4), (6.9, 12.2), (12.4, 12.2)]
    k = 3.4 * scale

    def d(dr, s):
        q = [((6 + x * k) * s, (6 + y * k) * s) for x, y in pts]
        dr.polygon(q, fill=(0, 0, 0, 255))
        cxq = sum(x for x, _ in q) / len(q)
        cyq = sum(y for _, y in q) / len(q)
        inner = [(cxq + (x - cxq) * 0.80, cyq + (y - cyq) * 0.84) for x, y in q]
        dr.polygon(inner, fill=(255, 255, 255, 255))
    im = _ss(d, 70, 90)
    out = Image.new('RGBA', (70, 90))
    sh = im.getchannel('A').filter(ImageFilter.GaussianBlur(4)).point(lambda a: int(a * 0.45))
    out.paste((0, 0, 0, 255), (3, 5), sh)
    out.alpha_composite(im)
    return out


# ------------------------------------------------------------------ voice + captions
def tts(text, log=print):
    """narration line -> mp3 path (cached by voice + text), or None when no voice model answers"""
    os.makedirs(TTS_CACHE, exist_ok=True)
    key = hashlib.sha1(f'{ELEVEN_VOICE}|{ELEVEN_MODEL}|{VOICE}|{text}'.encode()).hexdigest()[:16]
    path = os.path.join(TTS_CACHE, f'{key}.mp3')
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    if os.environ.get('PROMO_CACHE_ONLY'):    # the marketing kit: saved voice lines only, no keys, no network
        log(f'  voice: no saved recording of "{text}"')
        return None
    try:
        import requests
    except ImportError:
        return None
    # 1) ElevenLabs (owner's choice, Dec 11): the most natural voice. Its key is a network secret on the cloud
    #    environment (header xi-api-key, injected by the proxy) or ELEVENLABS_API_KEY on a server.
    try:
        r = requests.post(f'https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}?output_format=mp3_44100_128',
                          headers={'xi-api-key': os.environ.get('ELEVENLABS_API_KEY', 'proxy-injected')},
                          json={'text': text, 'model_id': ELEVEN_MODEL} if ELEVEN_MODEL == 'eleven_v3' else
                          {'text': text, 'model_id': ELEVEN_MODEL,
                           'voice_settings': {'stability': 0.45, 'similarity_boost': 0.8, 'style': 0.35}},
                          timeout=90)
        if r.ok and len(r.content) > 1000:
            open(path, 'wb').write(r.content)
            return path
        log(f'  voice: elevenlabs {r.status_code} {r.text[:120]}')
    except Exception as e:  # noqa: BLE001
        log(f'  voice: elevenlabs: {e}')
    # 2) GPTProto's OpenAI-style voices (often overloaded)
    sess = requests.Session()
    sess.headers['Authorization'] = 'Bearer ' + os.environ.get('GPTPROTO_API_KEY', 'proxy-injected')
    for attempt in range(3):
        for model in ('gpt-4o-mini-tts', 'tts-1-hd', 'tts-1'):
            body = {'model': model, 'voice': VOICE, 'input': text, 'response_format': 'mp3'}
            if model == 'gpt-4o-mini-tts':
                body['instructions'] = ('Warm, upbeat and natural, like a friend excitedly showing off their pet '
                                        'in a short social video. Conversational, not salesy.')
            try:
                r = sess.post('https://gptproto.com/v1/audio/speech', json=body, timeout=60)
            except Exception as e:  # noqa: BLE001
                log(f'  voice: {model}: {e}')
                continue
            if r.ok and len(r.content) > 1000:
                open(path, 'wb').write(r.content)
                return path
            log(f'  voice: {model} {r.status_code}')
        time.sleep(4 * (attempt + 1))
    return None


def audio_of(path):
    """mp3 -> mono float32 at SR"""
    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-f', 'f32le', '-ac', '1', '-ar', str(SR), '-'],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.float32).copy()
    # trim the silence voices leave before and after a line (v3 adds up to ~0.5 s): gaps are set by the timeline
    win = int(0.02 * SR)
    loud = np.flatnonzero(np.convolve(np.abs(a), np.ones(win) / win, mode='same') > 0.01)
    if len(loud):
        a = a[max(0, loud[0] - int(0.04 * SR)):loud[-1] + int(0.08 * SR)]
    # shorten long pauses inside a line (v3 likes dramatic ones) to keep the narration flowing
    env = np.convolve(np.abs(a), np.ones(win) / win, mode='same') > 0.01
    cap, h = int(0.2 * SR), int(0.1 * SR)
    edges = np.flatnonzero(np.diff(env.astype(np.int8))) + 1
    bounds = np.concatenate([[0], edges, [len(a)]])
    keep = []
    for s0, s1 in zip(bounds[:-1], bounds[1:]):
        seg = a[s0:s1]
        if not env[s0] and len(seg) > cap:    # a long pause: keep its edges (faded), drop the middle
            seg = np.concatenate([seg[:h] * np.linspace(1, 0, h), seg[-h:] * np.linspace(0, 1, h)])
        keep.append(seg)
    return np.concatenate(keep).astype(np.float32)


class Line:
    """one narration beat: text, start time, length, word timings (for the captions)"""
    def __init__(self, text, audio=None, caption=None):
        self.text, self.audio = text, audio
        self.caption = caption or text
        self.dur = len(audio) / SR if audio is not None else max(1.4, len(text) / 15.0)
        self.t = 0.0
        words = self.caption.split()
        weights = [len(w.strip('*')) + 2 for w in words]
        tot, acc = sum(weights), 0
        self.words, self.stress = [], set()
        for i, (w, wt) in enumerate(zip(words, weights)):
            if w.startswith('*') and w.rstrip(',.!?').endswith('*'):      # *word* = always highlighted
                self.stress.add(i)
                w = w.replace('*', '')
            self.words.append((w, acc / tot * self.dur * 0.94))
            acc += wt


def word_caption(im, line, t, y, size=76):
    """captions like the editing apps: bold white words with a dark outline, the spoken word in the brand yellow,
    words popping in as they're said"""
    lt = t - line.t
    if lt < 0 or lt > line.dur + 0.5:
        return
    f = font('InterDisplay-Bold.otf', size)
    d = ImageDraw.Draw(im)
    words = line.words
    space = d.textlength(' ', font=f)
    rows, row, wsum = [], [], 0
    for i, (w, _) in enumerate(words):        # wrap to ~900 px
        ww = d.textlength(w, font=f)
        if row and wsum + space + ww > 900:
            rows.append(row)
            row, wsum = [], 0
        row.append(i)
        wsum += ww + (space if len(row) > 1 else 0)
    rows.append(row)
    lh = size * 1.18
    out_a = 1 - ease((lt - line.dur - 0.15) / 0.3)
    current = max([i for i, (_, wt) in enumerate(words) if wt <= lt] or [0])
    layer = Image.new('RGBA', (W, int(lh * len(rows) + 60)))
    ld = ImageDraw.Draw(layer)
    for r, idxs in enumerate(rows):
        widths = [ld.textlength(words[i][0], font=f) for i in idxs]
        x = (W - (sum(widths) + space * (len(idxs) - 1))) / 2
        for i, ww in zip(idxs, widths):
            wt = words[i][1]
            if lt >= wt - 0.02:
                pop = ease_out((lt - wt + 0.02) / 0.16)
                yy = 20 + r * lh + (1 - pop) * 18
                col = (255, 210, 94, 255) if (i == current and lt < line.dur + 0.05) or i in line.stress \
                    else (255, 255, 255, 255)
                ld.text((x, yy), words[i][0], font=f, fill=col, stroke_width=7, stroke_fill=(20, 16, 30, 255))
            x += ww + space
    if out_a < 1:
        layer.putalpha(layer.getchannel('A').point(lambda a: int(a * out_a)))
    sh = layer.getchannel('A').filter(ImageFilter.GaussianBlur(10)).point(lambda a: int(a * 0.35))
    im.paste((0, 0, 0, 255), (0, y + 6), sh)
    im.alpha_composite(layer, (0, y))


# ------------------------------------------------------------------ music + sound
def music_bed(seconds):
    """a soft, warm chord loop (I-V-vi-IV in D, 84 bpm): sine pads + a gentle pluck arpeggio, quiet; generated
    here so there's no licence question. Creators can still swap in a trending sound."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    beat = 60 / 84
    bar = beat * 4
    chords = [[62, 66, 69], [57, 61, 64], [59, 62, 66], [55, 59, 62]]       # D, A, Bm, G
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    for b in range(int(seconds / bar) + 1):
        c = chords[b % 4]
        s0, s1 = int(b * bar * SR), min(n, int((b + 1) * bar * SR + 0.6 * SR))
        if s0 >= n:
            break
        tt = t[s0:s1] - b * bar
        env = np.minimum(1, tt / 0.5) * np.exp(-np.maximum(0, tt - bar) * 4)
        for m in c:
            f0 = hz(m - 12)
            out[s0:s1] += 0.05 * env * (np.sin(2 * np.pi * f0 * tt) + 0.3 * np.sin(2 * np.pi * 2 * f0 * tt))
        out[s0:s1] += 0.06 * env * np.sin(2 * np.pi * hz(c[0] - 24) * tt)
        for k in range(8):                                   # pluck arpeggio, eighth notes
            ps = int((b * bar + k * beat / 2) * SR)
            if ps >= n:
                break
            m = c[[0, 1, 2, 1][k % 4]] + 12
            pl = np.arange(min(int(0.7 * SR), n - ps)) / SR
            tone = np.sin(2 * np.pi * hz(m) * pl) * np.exp(-pl * 6) * 0.05
            out[ps:ps + len(pl)] += tone
    # a little room: two soft echoes
    for dl, g in ((0.19, 0.25), (0.37, 0.12)):
        k = int(dl * SR)
        out[k:] += g * out[:-k].copy()
    fade = int(1.5 * SR)
    out[:int(0.4 * SR)] *= np.linspace(0, 1, int(0.4 * SR))
    out[-fade:] *= np.linspace(1, 0, fade)
    return out


def click_sound():
    tt = np.arange(int(0.06 * SR)) / SR
    return (0.35 * np.sin(2 * np.pi * 2400 * tt) * np.exp(-tt * 90) + 0.25 * np.random.default_rng(1).normal(0, 1, len(tt)) * np.exp(-tt * 160)).astype(np.float32)


# ------------------------------------------------------------------ the script
def pronouns(sex, species):
    if sex == 'female':
        return {'he': 'she', 'him': 'her', 'He': 'She'}
    if sex == 'male':
        return {'he': 'he', 'him': 'him', 'He': 'He'}
    return {'he': 'they', 'him': 'them', 'He': 'They'}


def catmull(keys, t):
    """smooth cursor path through (time, x, y) keys: Catmull-Rom in space, eased in time"""
    if t <= keys[0][0]:
        return keys[0][1:]
    for i in range(len(keys) - 1):
        t0, t1 = keys[i][0], keys[i + 1][0]
        if t <= t1:
            u = ease((t - t0) / (t1 - t0)) if t1 > t0 else 1
            p0 = keys[max(0, i - 1)][1:]
            p1, p2 = keys[i][1:], keys[i + 1][1:]
            p3 = keys[min(len(keys) - 1, i + 2)][1:]
            return tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * u + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * u * u
                                + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * u ** 3) for j in range(2))
    return keys[-1][1:]


def render(pet_src, out, trick='stand', name=None, sex=None, narrate=True, music=True, log=print, short=False, hue=0, work=False, trick_line=None, work_line=None):
    """short: intro, mouse tracking, the trick, "This can be your pet", call to action (no nap, ~15 s)"""
    pet = Pet(pet_src)
    name = name or pet.m.get('name') or 'My pet'
    species = pet.m.get('species', 'dog')
    pr = pronouns(sex, species)
    # one trick, or several in a row ('stand,wag'): each starts with its own click
    tricks = [c.strip() for c in (trick or '').split(',')
              if c.strip() and pet.has_clip('eat' if c.strip() == 'feed' else c.strip())]
    feed = tricks[:1] == ['feed']          # feeding: tray, drag a treat to the mouth, three bites, then the eat clip
    if feed:
        tricks = ['feed']
    if not tricks:
        tricks = [next((c for c in ('stand', 'wag', 'puppy', 'bark') if pet.has_clip(c)), None)]
    tricks = [c for c in tricks if c]
    trick = tricks[0] if tricks else None
    sleepy = pet.has_clip('fall_asleep')

    # narration beats (spoken text, caption text)
    beats = {
        # "my dog" stressed: capitals make the v3 voice lean on it; *words* stay yellow in the caption
        'hook': (f'This is MY DOG, {name}. {pr["He"]} lives on my desktop now.',
                 f'This is *my* *{"cat" if species == "cat" else "dog"},* {name}. {pr["He"]} lives on my desktop now.')
                if species != 'cat' else
                (f'This is MY CAT, {name}. {pr["He"]} lives on my desktop now.',
                 f'This is *my* *cat,* {name}. {pr["He"]} lives on my desktop now.'),
        'follow': (f'{pr["He"]} follows my mouse, everywhere.', None),
        'trick': (f'Give {pr["him"]} a treat, and {pr["he"]} gobbles it up.' if feed else
                  f'Give {pr["him"]} a click, and {pr["he"]} does tricks.', None),
        'nap': (f'And when I take a break, so does {pr["he"]}.', None),
        'yours': ('This can be your pet.', None),
        'work': ('Bring your pet to work, every day.', None),
        'end': ('Get your pet on your screen today, at desktop sidekicks dot com.', 'Get your pet on your screen today.'),
    }
    if not trick:
        beats.pop('trick')
    if short:
        beats.pop('nap', None)
        if not work:
            beats.pop('work')
        beats.pop('yours')                  # owner, Dec 11: no "This can be your pet" in the short cut
        sleepy = False
    if work_line and 'work' in beats:       # own wording for the work line
        beats['work'] = (work_line, None)
    if trick_line:                         # own wording for the trick line, e.g. "Click on Chewie and she does happy wiggles."
        beats['trick'] = (trick_line, None)
    if len(tricks) > 1 and tricks[1] in TRICK_SAY:
        beats['trick2'] = (f'And {pr["he"]} {TRICK_SAY[tricks[1]]}!', None)
    if not sleepy:
        beats.pop('nap', None)
    lines, narrated = {}, narrate
    for k, (spoken, cap) in beats.items():
        a = None
        if narrate:
            p = tts(spoken, log)
            if p:
                a = audio_of(p)
            else:
                narrated = False
        lines[k] = Line(spoken, a, cap)
    if not narrated:          # all or nothing: half a voice-over sounds broken
        lines = {k: Line(v.text, None, v.caption) for k, v in lines.items()}

    # timeline (s)
    L = lines
    L['hook'].t = 0.35
    GAP = 0.12 if short else 0.2            # short cut: one line flows into the next
    L['follow'].t = L['hook'].t + L['hook'].dur + GAP
    t_click = (L['follow'].t + L['follow'].dur + 0.02) if short else max(5.2, L['follow'].t + L['follow'].dur + 0.25)
    t_trick = t_click + 0.45
    segs, clicks, tc = [], [], t_click     # (clip, start, length) per trick; the clicks that start them
    t_tray = t_pick = t_drop = None
    if feed:                               # tray opens at t_click, pick up a treat, drag it to the mouth, 3 bites
        t_tray = t_click
        t_pick = t_tray + 0.9
        t_drop = t_pick + 0.9
        clicks.append(t_pick)
        segs.append(('eat', t_drop, pet.clip_len('eat') / 1.1))   # he starts eating the moment it lands
        t_trick = segs[0][1]
    for c in ([] if feed else tricks):
        ln = pet.clip_len(c) / TRICK_SPEED
        clicks.append(tc)
        segs.append((c, tc + 0.45, ln))
        tc = tc + 0.45 + ln + 0.35         # a beat sitting, then the next click
    trick_len = (segs[-1][1] + segs[-1][2] - t_trick) if segs else 0
    t_last = segs[-1][1] if segs else t_trick
    if 'trick2' in L:
        L['trick2'].t = clicks[1] + 0.1
    if 'trick' in L:
        L['trick'].t = t_click + 0.1
    t_rest = t_trick + max(trick_len, (L['trick'].dur + 0.2) if 'trick' in L else 0) + 0.3
    t_sleep = t_rest + 0.5
    sleep_len = pet.clip_len('fall_asleep') if sleepy else 0
    if 'nap' in L:
        L['nap'].t = max(t_rest - 1.3, (L['trick'].t + L['trick'].dur + 0.4) if 'trick' in L else 0)
    # no waiting for the nap clip to end: the pitch starts while he settles down
    t_pitch = max(t_sleep + 1.2, (L['nap'].t + L['nap'].dur + 0.3) if 'nap' in L else 0, t_rest + 1)
    if short:                               # the next line follows the trick line; the trick plays on under it
        t_pitch = max((L[k].t + L[k].dur + GAP) for k in ('trick', 'trick2', 'follow') if k in L)
    # the pitch: "this can be your pet", "bring your pet to work, every day"
    t = t_pitch
    for k in ('yours', 'work'):
        if k in L:
            L[k].t = t
            t = L[k].t + L[k].dur + GAP
    if short:                               # the card comes in with the call to action
        L['end'].t = t
        t_end = t - 0.25
    else:
        t_end = t - GAP + 0.25
        L['end'].t = t_end + 0.3
    total = L['end'].t + L['end'].dur + 1.4
    log('  timeline: ' + ', '.join(f'{k} {v.t:.2f}-{v.t + v.dur:.2f}' for k, v in L.items())
        + f'; click {t_click:.2f}, trick {t_trick:.2f}-{t_trick + trick_len:.2f}, sleep {t_sleep:.2f}, card {t_end:.2f}, end {total:.2f}')
    if os.environ.get('PROMO_PLAN_ONLY'):
        return {'seconds': round(total, 1)}

    (bg, bar), sh = desktop(hue), shadow()
    cur, cur_press = cursor_sprite(), cursor_sprite(0.86)
    hx, hy = PX + pet.head['x'] * P, PY + pet.head['y'] * P
    f1 = t_click
    keys = [(0.0, 560, 1050), (0.22 * f1, 230, 330), (0.42 * f1, 880, 260), (0.60 * f1, 260, 1050),
            (0.78 * f1, 420, 1560), (0.90 * f1, 200, 700), (f1, hx - 30, hy + 150),
            (t_last + 0.6, hx - 30, hy + 150), (t_last + 1.6, 380, 520), (t_rest, 360, 560)]
    # the treat tray (app: FOODS above the head) and the mouth (manifest), in screen pixels
    FOODS = ['🍩', '🌭', '🧁', '🍕', '🍔']
    CRUMBS = [(138, 90, 59), (244, 167, 193), (247, 215, 116)]       # the doughnut's crumb colours (engine)
    mouth = pet.m.get('mouth') or {'x': 0.5, 'y': 0.54}
    mx, my = PX + mouth['x'] * P, PY + mouth['y'] * P
    ty0 = PY + pet.m.get('earTop', 0.3) * P - 190
    fxs = [hx + (i - 2) * 112 for i in range(5)]
    fy = ty0 + 60
    if feed:
        keys = [(0.0, 560, 1050), (0.25 * f1, 230, 330), (0.5 * f1, 880, 300), (0.75 * f1, 300, 1450),
                (f1, 520, 700), (t_pick, fxs[0] + 8, fy + 8), (t_drop, mx + 8, my + 8),
                (t_drop + 0.85, mx + 8, my + 8), (t_drop + 1.7, 380, 520), (t_rest, 360, 560)]

    def emoji(ch, size):
        if ('emoji', ch, size) not in memo:
            ef = ImageFont.truetype('/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf', 109)
            im = Image.new('RGBA', (140, 140))
            ImageDraw.Draw(im).text((0, 0), ch, font=ef, embedded_color=True)
            im = im.crop(im.getbbox())
            k = size / max(im.size)
            memo[('emoji', ch, size)] = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        return memo[('emoji', ch, size)]

    rng = np.random.default_rng(7)
    crumbs = [(t_drop + b * 0.28, rng.uniform(-260, 260), rng.uniform(-420, -120), CRUMBS[j % 3], rng.uniform(7, 13))
              for b in range(3) for j in range(9)] if feed else []

    def feed_layer(frame, t, cx, cy):
        """tray, the dragged treat, bites and crumbs"""
        if not feed or t < t_tray or t > t_drop + 2.0:
            return
        a = ease((t - t_tray) / 0.25) * (1 - ease((t - t_drop - 0.85) / 0.3))
        if a > 0.01:
            tray = frame.copy()
            frosted(tray, (int(fxs[0] - 66), int(ty0), int(fxs[-1] + 66), int(ty0 + 120)), 44,
                    tint=(255, 255, 255, 90), blur=26)
            for i, ch in enumerate(FOODS):
                if i == 0 and t >= t_pick:
                    continue
                pop = ease_out((t - t_tray - 0.05 * i) / 0.3)
                e = emoji(ch, max(1, int(84 * pop)))
                tray.alpha_composite(e, (int(fxs[i] - e.width / 2), int(fy - e.height / 2)))
            frame.paste(Image.blend(frame, tray, a))
        if t >= t_pick:                     # the doughnut: in the hand, then at the mouth, bitten 3 times
            n = sum(1 for b in range(3) if t >= t_drop + b * 0.28)
            if t < t_drop + 0.85:
                size = int(104 * (1 - 0.27 * n))
                x, y = (cx - 8, cy - 8) if t < t_drop else (mx, my)
                if n and t - (t_drop + (n - 1) * 0.28) < 0.1:
                    x += 6                  # a little jolt on each bite
                e = emoji(FOODS[0], max(8, size))
                frame.alpha_composite(e, (int(x - e.width / 2), int(y - e.height / 2)))
        d = ImageDraw.Draw(frame)
        for t0, vx, vy, col, r in crumbs:
            dt = t - t0
            if 0 <= dt < 0.9:
                x, y = mx + vx * dt, my + vy * dt + 1400 * dt * dt
                al = int(255 * (1 - dt / 0.9))
                d.ellipse((x - r, y - r, x + r, y + r), fill=col + (al,))

    # head tracking (the engine's maths: drawGaze)
    M = pet.look
    vs = M.get('v') if M.get('v') and len(M['v']) == M['rows'] else None
    st = {'u': 2.0, 'v': 1.0, 'vu': 0.0, 'vv': 0.0, 'lc': None, 'lr': None}

    def row_at(v):
        if not vs:
            return v / 2 * (M['rows'] - 1)
        if v <= vs[0]:
            return 0
        for r in range(1, len(vs)):
            if v <= vs[r]:
                return r - 1 + (v - vs[r - 1]) / (vs[r] - vs[r - 1])
        return len(vs) - 1

    def gaze_frame(cx, cy, centre):
        tu, tv = 2.0, 1.0
        if not centre:
            k_px = APP_W / P
            dx, dy = (cx - hx) * k_px, (cy - hy) * k_px
            near = math.hypot(dx / APP_W, dy / APP_W)
            k = min(1, max(0, (near - 0.12) / 0.18))
            tu = 2 + 2 * math.tanh(dx / 380) * k
            tv = 1 + math.tanh(dy / 260) * k
        w = 30 if centre else 24
        for _ in range(4):
            h_ = 1 / FPS / 4
            st['vu'] += (w * w * (tu - st['u']) - 2 * w * st['vu']) * h_
            st['vv'] += (w * w * (tv - st['v']) - 2 * w * st['vv']) * h_
            st['u'] = min(4, max(0, st['u'] + st['vu'] * h_))
            st['v'] = min(2, max(0, st['v'] + st['vv'] * h_))
        x, y = st['u'] / 4 * (M['cols'] - 1), row_at(st['v'])
        st['lc'] = st['lc'] if st['lc'] is not None and abs(x - st['lc']) < 0.85 else round(x)
        st['lr'] = st['lr'] if st['lr'] is not None and abs(y - st['lr']) < 0.75 else round(y)
        return pet.look_frame(int(st['lr']), int(st['lc']))

    def clip_frame(nm, t):
        frames, fps = pet.clip(nm)
        return frames[min(len(frames) - 1, int(t * fps))]

    def state(tt):
        for c, s0, ln in segs:
            if s0 <= tt < s0 + ln:
                return ('clip', c, (tt - s0) * (1.1 if feed else TRICK_SPEED))
        if sleepy and t_sleep <= tt < t_sleep + sleep_len:
            return ('clip', 'fall_asleep', tt - t_sleep)
        if sleepy and tt >= t_sleep + sleep_len:
            if pet.has_clip('sleep_loop'):
                return ('clip', 'sleep_loop', (tt - t_sleep - sleep_len) % pet.clip_len('sleep_loop'))
            return ('still', 'sleep', 0)
        return ('gaze', None, 0)

    def pet_layer(t, cx, cy):
        s = state(t)
        if s[0] == 'gaze':
            im = gaze_frame(cx, cy, (not feed and any(c0 <= t < c0 + 0.45 for c0 in clicks)) or t_rest <= t)
        elif s[0] == 'clip':
            im = clip_frame(s[1], s[2])
        else:
            im = pet.stills.get('sleep') or pet.stills['sit']
        for cut in [x for _, s0, ln in segs for x in (s0, s0 + ln)] + [t_sleep, t_sleep + sleep_len]:
            if cut <= t < cut + FADE:
                p = state(cut - 1e-3)
                if p[:2] == s[:2]:
                    continue
                prev = (clip_frame(p[1], p[2]) if p[0] == 'clip' else
                        pet.look_frame(int(st['lr'] if st['lr'] is not None else 2),
                                       int(st['lc'] if st['lc'] is not None else 16)) if p[0] == 'gaze'
                        else pet.stills['sit'])
                im = Image.blend(prev, im, ease((t - cut) / FADE))
        return im

    # camera: a slow drift in, a push towards the pet for the trick, settle for the nap
    pcx, pcy = PX + P * 0.5, PY + P * 0.62

    def camera(t):
        z = 1.0 + 0.015 * ease(t / max(1, t_click))
        z += 0.05 * ease((t - t_click) / 0.8) - 0.05 * ease((t - (t_trick + trick_len - 0.4)) / 1.0)
        z += 0.02 * ease((t - t_sleep) / max(1, sleep_len))
        focus = 0.25 + 0.45 * ease((t - t_click) / 0.8)
        return z, W / 2 + (pcx - W / 2) * focus, H / 2 + (pcy - H / 2) * focus

    def apply_camera(frame, t):
        z, fx, fy = camera(t)
        if z <= 1.0005:
            return frame
        cw, ch = W / z, H / z
        x0 = min(W - cw, max(0, fx - cw / 2))
        y0 = min(H - ch, max(0, fy - ch / 2))
        return frame.transform((W, H), Image.EXTENT, (x0, y0, x0 + cw, y0 + ch), Image.BICUBIC)

    # end card pieces
    logo_path = next((p for p in (os.path.join(HERE, '..', 'site', 'apple-touch-icon.png'),
                                  os.path.join(ASSETS, 'logo.png')) if os.path.exists(p)), None)
    logo = Image.open(logo_path).convert('RGBA') if logo_path else None

    memo = {}

    def end_card(base, a):
        if 'card' not in memo:
            card = base.filter(ImageFilter.GaussianBlur(26))
            memo['card'] = Image.alpha_composite(card, Image.new('RGBA', (W, H), (16, 14, 30, 150)))
        card = memo['card']
        layer = Image.new('RGBA', (W, H))
        d = ImageDraw.Draw(layer)
        y = 560
        if logo:
            lg = logo.resize((190, 190), Image.LANCZOS)
            m = Image.new('L', (190, 190))
            ImageDraw.Draw(m).rounded_rectangle((0, 0, 189, 189), 44, fill=255)
            layer.paste(lg, ((W - 190) // 2, y), m)
            y += 240
        for txt, f, col, gap in [('Desktop Sidekicks', font('InterDisplay-Bold.otf', 92), (255, 255, 255, 255), 120),
                                 ('Get your pet on your screen today.', font('InterDisplay-Bold.otf', 54), (255, 210, 94, 255), 110)]:
            tw = d.textlength(txt, font=f)
            d.text(((W - tw) / 2, y), txt, font=f, fill=col)
            y += gap
        f = font('InterDisplay-Bold.otf', 52)
        tw = d.textlength(SITE, font=f)
        d.rounded_rectangle(((W - tw) / 2 - 46, y + 10, (W + tw) / 2 + 46, y + 110), 50, fill=(255, 210, 94, 255))
        d.text(((W - tw) / 2, y + 30), SITE, font=f, fill=(43, 34, 8, 255))
        y += 170
        f = font('Inter-SemiBold.otf', 36)
        sub = 'Made from 4 photos  ·  Mac & Windows'
        tw = d.textlength(sub, font=f)
        d.text(((W - tw) / 2, y), sub, font=f, fill=(220, 218, 232, 255))
        rise = (1 - ease_out(a)) * 40
        layer = layer.transform((W, H), Image.AFFINE, (1, 0, 0, 0, 1, -rise))
        layer.putalpha(layer.getchannel('A').point(lambda v: int(v * ease(a))))
        out_ = Image.blend(base, card, ease(a))
        out_.alpha_composite(layer)
        return out_

    # ---- video
    tmpd = tempfile.mkdtemp(prefix='promo_out_')
    vid = os.path.join(tmpd, 'v.mp4')
    proc = subprocess.Popen([FFMPEG, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                             '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'slow', '-crf', '18',
                             '-pix_fmt', 'yuv420p', vid], stdin=subprocess.PIPE)
    n = int(total * FPS)
    end_base = None
    for i in range(n):
        t = i / FPS
        if t >= t_end and end_base is not None:
            frame = end_card(end_base, (t - t_end) / 0.6)
        else:
            cx, cy = catmull(keys, t)
            frame = bg.copy()
            frame.alpha_composite(sh, (PX, PY))
            frame.alpha_composite(pet_layer(t, cx, cy), (PX, PY))
            feed_layer(frame, t, cx, cy)
            pressed = any(c0 <= t < c0 + 0.18 for c0 in clicks) or (feed and t_pick <= t < t_drop)
            if t < t_rest + 1.2:                     # the cursor rests, then it's hidden (asleep)
                c0 = next((c0 for c0 in clicks if c0 <= t < c0 + 0.5), None)
                if c0 is not None:
                    a = (t - c0) / 0.5
                    r = 18 + 60 * ease_out(a)
                    rip = Image.new('RGBA', (W, H))
                    ImageDraw.Draw(rip).ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 255, 255, int(220 * (1 - a))), width=5)
                    frame.alpha_composite(rip)
                frame.alpha_composite(cur_press if pressed else cur, (int(cx) - 6, int(cy) - 6))
            frame = apply_camera(frame, t)
            frame.paste(bar, (0, 0))
            if t + 1 / FPS >= t_end:
                end_base = frame.copy()
            # only the latest line that has started: with short gaps the last one would still be fading out
            live = [k for k in ('hook', 'follow', 'trick', 'trick2', 'nap', 'yours', 'work') if k in L and L[k].t <= t
                    and t < t_end]
            if live:
                word_caption(frame, L[live[-1]], t, 140, 82 if live[-1] == 'hook' else 74)
        if t >= t_end:
            pass
        proc.stdin.write(frame.convert('RGB').tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError('ffmpeg (video) failed')

    # ---- audio: voice, music ducked under it, clicks
    ns = int(total * SR) + SR
    voice = np.zeros(ns, np.float32)
    for ln in L.values():
        if ln.audio is not None:
            s0 = int(ln.t * SR)
            voice[s0:s0 + len(ln.audio)] += ln.audio[:max(0, ns - s0)]
    mix = voice * 1.0
    if music:
        bed = music_bed(total + 1)[:ns]
        env = np.abs(voice)
        k = int(0.25 * SR)
        env = np.convolve(env, np.ones(k) / k, mode='same')
        duck = 1 - 0.55 * np.clip(env / 0.05, 0, 1)
        mix[:len(bed)] += bed * (duck[:len(bed)] if narrated else 1.6)
    c = click_sound()
    for c0 in clicks:
        s0 = int(c0 * SR)
        mix[s0:s0 + len(c)] += c
    peak = np.max(np.abs(mix)) or 1
    mix = (mix / peak * 0.89).astype(np.float32)
    wav = os.path.join(tmpd, 'a.f32')
    mix[:int(total * SR)].tofile(wav)
    subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', vid, '-f', 'f32le', '-ar', str(SR), '-ac', '1', '-i', wav,
                    '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-ac', '2', '-shortest', '-movflags', '+faststart', out],
                   check=True)
    shutil.rmtree(tmpd, ignore_errors=True)
    pet.close()
    return {'seconds': round(total, 1), 'trick': ','.join(tricks), 'narrated': narrated}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('pet')
    ap.add_argument('out')
    ap.add_argument('--trick', default='stand', help="one trick, or several in a row: 'stand,wag'")
    ap.add_argument('--name')
    ap.add_argument('--sex', choices=['male', 'female'])
    ap.add_argument('--no-voice', action='store_true')
    ap.add_argument('--short', action='store_true', help='intro, tracking, trick, pitch, call to action (no nap)')
    ap.add_argument('--work', action='store_true', help='with --short: keep "Bring your pet to work, every day"')
    ap.add_argument('--work-line', help='own words for the "Bring your pet to work" line')
    ap.add_argument('--trick-line', help='own words for the trick line')
    ap.add_argument('--hue', type=int, default=0, help='turn the wallpaper colour by this many degrees')
    ap.add_argument('--no-music', action='store_true')
    a = ap.parse_args()
    print(render(a.pet, a.out, a.trick, a.name, a.sex, narrate=not a.no_voice, music=not a.no_music,
                 short=a.short, hue=a.hue, work=a.work, trick_line=a.trick_line, work_line=a.work_line))
