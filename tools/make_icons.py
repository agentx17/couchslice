"""Generate the app launcher icons from the icon SVG.

Renders the small SVG subset the icon uses (<rect> with fill/stroke/rx/
fill-opacity, <path> with M/h/v/l/z) with Pillow at 4x and downsamples with
LANCZOS, so no SVG library or browser is needed.

    .venv\\Scripts\\python.exe tools\\make_icons.py path\\to\\icon.svg

Writes:
  - Android legacy mipmap-*/ic_launcher.png (full icon)
  - Android adaptive mipmap-*/ic_launcher_foreground.png (art only, scaled into
    the 66dp safe zone of the 108dp canvas) + mipmap-anydpi-v26/ic_launcher.xml
    + values/ic_launcher_background.xml (the icon's background colour)
  - iOS AppIcon.appiconset PNGs at the sizes Contents.json lists, opaque RGB
"""
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
RES = APP / "android/app/src/main/res"
IOS = APP / "ios/Runner/Assets.xcassets/AppIcon.appiconset"
SS = 4  # supersampling factor

ANDROID_DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def _num(el, name, default=0.0):
    return float(el.get(name, default))


def _rgba(color, opacity=1.0):
    r, g, b = ImageColor.getrgb(color)[:3]
    return (r, g, b, round(255 * opacity))


def _rounded_mask(size, box, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, radius=max(r, 0), fill=255)
    return m


def _path_points(d):
    toks = re.findall(r"[MmHhVvLlZz]|-?\d+(?:\.\d+)?", d)
    pts, x, y, cmd, i = [], 0.0, 0.0, None, 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                continue
            continue
        if cmd in "Mm":
            nx, ny = float(toks[i]), float(toks[i + 1]); i += 2
            x, y = (x + nx, y + ny) if cmd == "m" and pts else (nx, ny)
            cmd = "l" if cmd == "m" else "L"
        elif cmd in "Ll":
            nx, ny = float(toks[i]), float(toks[i + 1]); i += 2
            x, y = (x + nx, y + ny) if cmd == "l" else (nx, ny)
        elif cmd in "Hh":
            n = float(toks[i]); i += 1
            x = x + n if cmd == "h" else n
        elif cmd in "Vv":
            n = float(toks[i]); i += 1
            y = y + n if cmd == "v" else n
        else:
            raise ValueError(f"unsupported path command {cmd}")
        pts.append((x, y))
    return pts


def parse(svg_path):
    root = ET.parse(svg_path).getroot()
    w, h = float(root.get("width")), float(root.get("height"))
    shapes = [el for el in root if el.tag.split("}")[-1] in ("rect", "path")]
    return w, h, shapes


def render(svg_path, out_px, *, background=True, scale=1.0):
    """Render at out_px square. background=False drops the first full-canvas
    rect (the icon's background); scale shrinks the art about the centre."""
    w, h, shapes = parse(svg_path)
    big = out_px * SS
    k = big / w * scale
    off = big * (1 - scale) / 2
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    for idx, el in enumerate(shapes):
        tag = el.tag.split("}")[-1]
        if idx == 0 and tag == "rect" and not background:
            continue
        op = _num(el, "fill-opacity", 1)
        if tag == "rect":
            x, y = _num(el, "x"), _num(el, "y")
            rw, rh = _num(el, "width"), _num(el, "height")
            rx = _num(el, "rx")
            box = lambda a, b, c, d: [off + a * k, off + b * k, off + c * k - 1, off + d * k - 1]
            fill, stroke = el.get("fill", "#000"), el.get("stroke")
            if fill != "none":
                m = _rounded_mask(img.size, box(x, y, x + rw, y + rh), rx * k)
                layer = Image.new("RGBA", img.size, _rgba(fill, op))
                layer.putalpha(ImageChops.multiply(m, Image.new("L", img.size, round(255 * op))))
                img = Image.alpha_composite(img, layer)
            if stroke and stroke != "none":
                sw = _num(el, "stroke-width", 1) / 2
                outer = _rounded_mask(img.size, box(x - sw, y - sw, x + rw + sw, y + rh + sw), (rx + sw) * k)
                inner = _rounded_mask(img.size, box(x + sw, y + sw, x + rw - sw, y + rh - sw), (rx - sw) * k)
                layer = Image.new("RGBA", img.size, _rgba(stroke))
                layer.putalpha(ImageChops.subtract(outer, inner))
                img = Image.alpha_composite(img, layer)
        else:
            pts = [(off + px * k, off + py * k) for px, py in _path_points(el.get("d"))]
            m = Image.new("L", img.size, 0)
            ImageDraw.Draw(m).polygon(pts, fill=round(255 * op))
            layer = Image.new("RGBA", img.size, _rgba(el.get("fill", "#000")))
            layer.putalpha(m)
            img = Image.alpha_composite(img, layer)
    return img.resize((out_px, out_px), Image.LANCZOS)


def background_color(svg_path):
    return parse(svg_path)[2][0].get("fill")


def art_scale_for_safe_zone(svg_path, margin=0.96):
    """Scale so the art's bounding box (centred) fits inside the adaptive
    icon's 66dp safe-zone circle on the 108dp canvas."""
    a = render(svg_path, 512, background=False).getchannel("A").getbbox()
    cx = cy = 256
    half_w = max(cx - a[0], a[2] - cx)
    half_h = max(cy - a[1], a[3] - cy)
    radius = math.hypot(half_w, half_h)  # in 512px canvas units
    safe_radius = 512 * (66 / 108) / 2
    return margin * safe_radius / radius


def main(svg_path):
    svg_path = Path(svg_path)
    bg = background_color(svg_path)

    for name, d in ANDROID_DENSITIES.items():
        out = RES / f"mipmap-{name}"
        render(svg_path, round(48 * d)).convert("RGB").save(out / "ic_launcher.png", optimize=True)

    scale = art_scale_for_safe_zone(svg_path)
    for name, d in ANDROID_DENSITIES.items():
        render(svg_path, round(108 * d), background=False, scale=scale).save(
            RES / f"mipmap-{name}" / "ic_launcher_foreground.png", optimize=True)
    anydpi = RES / "mipmap-anydpi-v26"
    anydpi.mkdir(exist_ok=True)
    (anydpi / "ic_launcher.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/ic_launcher_background"/>\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
        '</adaptive-icon>\n', encoding="utf-8")
    (RES / "values" / "ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        f'    <color name="ic_launcher_background">{bg.upper()}</color>\n'
        '</resources>\n', encoding="utf-8")

    contents = json.loads((IOS / "Contents.json").read_text(encoding="utf-8"))
    for im in contents["images"]:
        px = round(float(im["size"].split("x")[0]) * float(im["scale"].rstrip("x")))
        flat = Image.new("RGB", (px, px), ImageColor.getrgb(bg))
        icon = render(svg_path, px)
        flat.paste(icon, mask=icon.getchannel("A"))
        flat.save(IOS / im["filename"], optimize=True)
    print(f"done: bg {bg}, adaptive art scale {scale:.3f}")


if __name__ == "__main__":
    main(sys.argv[1])
