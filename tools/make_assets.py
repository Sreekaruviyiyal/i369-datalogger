"""Generate the SreeKa i369 icon (.ico/.png) and splash banner (.png)."""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = os.path.join(os.path.dirname(__file__), "..", "i369", "assets")
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
NAVY = (11, 37, 69)
BLUE = (19, 99, 173)
ORANGE = (255, 143, 0)
WHITE = (255, 255, 255)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(w, h, c1, c2):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            t = (x / w * 0.4 + y / h * 0.6)
            px[x, y] = lerp(c1, c2, t)
    return img


def wave_points(x0, y0, w, h, n=200):
    pts = []
    for i in range(n + 1):
        t = i / n
        # ramp-and-hold load curve with a small overshoot: a test signature
        y = 1 - math.exp(-5 * t) + 0.08 * math.sin(14 * t) * math.exp(-3 * t)
        pts.append((x0 + t * w, y0 + h - y * h))
    return pts


def thick_line(d, pts, color, width):
    r = width / 2
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        d.line([(x1, y1), (x2, y2)], fill=color, width=int(width))
    for x, y in pts:
        d.ellipse([x - r, y - r, x + r, y + r], fill=color)


def make_icon(size=1024):
    S = size
    base = gradient(S, S, BLUE, NAVY).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(base, (0, 0), mask)
    over = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    # three channel bars (3/6/9 channels)
    bw, gap = S * 0.075, S * 0.045
    bx = S * 0.17
    for i, hfrac in enumerate((0.20, 0.30, 0.42)):
        x = bx + i * (bw + gap)
        d.rounded_rectangle([x, S * 0.60 - S * hfrac, x + bw, S * 0.60], radius=int(bw / 2),
                            fill=(255, 255, 255, 90))
    # load curve
    pts = wave_points(S * 0.14, S * 0.16, S * 0.72, S * 0.40)
    thick_line(d, pts, ORANGE, S * 0.045)
    r = S * 0.045
    ex, ey = pts[-1]
    d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=ORANGE)
    img = Image.alpha_composite(img, Image.composite(over, Image.new("RGBA", (S, S), (0, 0, 0, 0)), mask))
    d = ImageDraw.Draw(img)
    # text
    f = ImageFont.truetype(FONT_B, int(S * 0.25))
    text = "i369"
    tw = d.textlength(text, font=f)
    d.text(((S - tw) / 2, S * 0.63), text, font=f, fill=WHITE)
    return img


def make_splash(w=720, h=400, scale=2):
    W, H = w * scale, h * scale
    img = gradient(W, H, NAVY, (6, 20, 40)).convert("RGBA")
    over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    # grid on the right
    for i in range(0, W, 40 * scale):
        d.line([(i, 0), (i, H)], fill=(255, 255, 255, 10), width=1)
    for j in range(0, H, 40 * scale):
        d.line([(0, j), (W, j)], fill=(255, 255, 255, 10), width=1)
    # three traces
    for k, (col, amp, ph) in enumerate(((ORANGE, 1.0, 0.0), ((79, 195, 247), 0.7, 1.2), ((129, 199, 132), 0.45, 2.4))):
        pts = []
        for i in range(301):
            t = i / 300
            y = amp * (1 - math.exp(-4 * t)) * (0.85 + 0.15 * math.sin(10 * t + ph))
            pts.append((W * 0.50 + t * W * 0.44, H * 0.72 - y * H * 0.45))
        thick_line(d, pts, col + (255,), 3 * scale)
    d.rectangle([0, H - 44 * scale, W, H], fill=(0, 0, 0, 70))
    img = Image.alpha_composite(img, over)
    d = ImageDraw.Draw(img)
    # accent bar
    d.rectangle([48 * scale, 92 * scale, 54 * scale, 196 * scale], fill=ORANGE)
    fb = ImageFont.truetype(FONT_B, 20 * scale)
    d.text((70 * scale, 90 * scale), "SreeKa", font=fb, fill=(255, 255, 255, 220))
    fbig = ImageFont.truetype(FONT_B, 56 * scale)
    d.text((68 * scale, 116 * scale), "i369", font=fbig, fill=WHITE)
    fm = ImageFont.truetype(FONT, 22 * scale)
    d.text((70 * scale, 184 * scale), "Datalogger", font=fm, fill=(255, 255, 255, 235))
    fs = ImageFont.truetype(FONT, 13 * scale)
    d.text((70 * scale, 226 * scale), "Multi-channel bridge data acquisition", font=fs, fill=(207, 216, 220, 255))
    d.text((70 * scale, 246 * scale), "Load  •  Torque  •  Displacement", font=fs, fill=(207, 216, 220, 200))
    return img.resize((w, h), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    icon = make_icon()
    icon.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "i369.png"))
    icon.resize((512, 512), Image.LANCZOS).save(os.path.join(OUT, "i369_512.png"))
    icon.save(os.path.join(OUT, "i369.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    make_splash().convert("RGB").save(os.path.join(OUT, "splash.png"))
    print("assets written to", os.path.abspath(OUT))


if __name__ == "__main__":
    sys.exit(main())
