"""Draws the launcher icon (teal rounded square, white M) into res/mipmap-*. Needs Pillow. Run once: python3 tools/make_icon.py"""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
font_path = next((f for f in FONTS if os.path.exists(f)), None)
S = 768                                   # drawn large, then scaled down for smooth edges
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
m = S // 16
d.rounded_rectangle([m, m, S - m, S - m], radius=S // 5, fill="#0f766e")
if font_path:
    font = ImageFont.truetype(font_path, int(S * 0.6))
    box = d.textbbox((0, 0), "M", font=font)
    d.text(((S - (box[2] - box[0])) / 2 - box[0], (S - (box[3] - box[1])) / 2 - box[1]), "M", font=font, fill="white")
else:                                     # no font on this machine: draw the M with lines
    w = S // 9
    pts = [(S * .27, S * .72), (S * .27, S * .28), (S * .5, S * .56), (S * .73, S * .28), (S * .73, S * .72)]
    d.line(pts, fill="white", width=w, joint="curve")
for name, px in [("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)]:
    out = os.path.join(HERE, "..", "res", "mipmap-" + name)
    os.makedirs(out, exist_ok=True)
    img.resize((px, px), Image.LANCZOS).save(os.path.join(out, "ic_launcher.png"), optimize=True)
print("icons written, font:", font_path)
