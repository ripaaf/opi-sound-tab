"""Draws the app icon: a MiniDisc cartridge. Only needed when the icon changes (requires Pillow)."""
import colorsys
import math
from pathlib import Path

from PIL import Image, ImageDraw

N = 1024
im = Image.new('RGBA', (N, N))
d = ImageDraw.Draw(im)
d.rounded_rectangle((50, 80, 974, 944), 90, fill='#2b4fd0')
d.rounded_rectangle((50, 80, 974, 900), 90, fill='#6f93f5')
d.rounded_rectangle((130, 150, 894, 420), 30, fill='#fbfaf6')
d.rectangle((130, 385, 894, 420), fill='#e8380d')
for i, w in enumerate((430, 300)):
    d.rounded_rectangle((185, 205 + i * 75, 185 + w, 245 + i * 75), 14, fill='#151922')
win = Image.new('RGBA', (N, N))
w = ImageDraw.Draw(win)
w.rectangle((0, 0, N, N), fill='#14161c')
cx, cy, r = 512, 790, 330
for a in range(720):
    c = colorsys.hsv_to_rgb((a / 720 * 2) % 1, .28, .93)
    w.pieslice((cx - r, cy - r, cx + r, cy + r), a / 2, a / 2 + 1, fill=tuple(int(v * 255) for v in c))
w.ellipse((cx - 92, cy - 92, cx + 92, cy + 92), fill='#c9d0dc')
w.ellipse((cx - 36, cy - 36, cx + 36, cy + 36), fill='#14161c')
for x in range(700, 895):
    v = int(205 + 45 * math.sin((x - 700) / 195 * 6.2))
    w.line((x, 480, x, 850), fill=(v, v, min(255, v + 6)))
mask = Image.new('L', (N, N))
ImageDraw.Draw(mask).rounded_rectangle((130, 485, 894, 845), 24, fill=255)
im.paste(win, (0, 0), mask)
out = Path(__file__).parent.parent / 'osp2' / 'ui' / 'icon.ico'
im.resize((256, 256), Image.LANCZOS).save(out, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
