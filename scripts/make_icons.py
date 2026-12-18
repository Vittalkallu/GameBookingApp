"""Generate PWA icons (a stylised court) into frontend/public. Run: make icons"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "frontend" / "public"
GREEN = (21, 128, 61)
WHITE = (255, 255, 255)


def court(size: int, *, maskable: bool = False) -> Image.Image:
    img = Image.new("RGBA", (size, size), GREEN if maskable else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(size * (0.2 if maskable else 0.06))
    if not maskable:
        d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=GREEN)
    w = max(2, size // 40)
    x0, y0, x1, y1 = pad + size * 0.12, pad + size * 0.08, size - pad - size * 0.12, size - pad - size * 0.08
    d.rectangle([x0, y0, x1, y1], outline=WHITE, width=w)
    my = (y0 + y1) / 2
    d.line([x0 - size * 0.05, my, x1 + size * 0.05, my], fill=WHITE, width=w * 2)  # net
    kitchen = (y1 - y0) * 0.17
    d.line([x0, my - kitchen, x1, my - kitchen], fill=WHITE, width=w)
    d.line([x0, my + kitchen, x1, my + kitchen], fill=WHITE, width=w)
    cx = (x0 + x1) / 2
    d.line([cx, y0, cx, my - kitchen], fill=WHITE, width=w)
    d.line([cx, my + kitchen, cx, y1], fill=WHITE, width=w)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    court(192).save(OUT / "pwa-192x192.png")
    court(512).save(OUT / "pwa-512x512.png")
    court(512, maskable=True).save(OUT / "maskable-512x512.png")
    court(180, maskable=True).convert("RGB").save(OUT / "apple-touch-icon.png")


if __name__ == "__main__":
    main()
