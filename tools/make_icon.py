from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)


def lerp(a: int, b: int, t: float) -> int:
    return round(a + (b - a) * t)


def make_icon() -> Image.Image:
    size = 512
    top = (19, 55, 95)
    bottom = (41, 117, 180)
    gradient = Image.new("RGBA", (size, size))
    pixels = gradient.load()
    for y in range(size):
        t = y / (size - 1)
        color = tuple(lerp(top[i], bottom[i], t) for i in range(3)) + (255,)
        for x in range(size):
            pixels[x, y] = color

    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((16, 16, size - 16, size - 16), radius=112, fill=255)
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    image.paste(gradient, (0, 0), mask)
    draw = ImageDraw.Draw(image)

    # Soft highlight in the upper-left keeps the icon from looking flat.
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-120, -210, 440, 330), fill=(255, 255, 255, 26))
    image.alpha_composite(Image.composite(glow, Image.new("RGBA", (size, size)), mask))
    draw = ImageDraw.Draw(image)

    white = (248, 252, 255, 255)
    gold = (255, 207, 112, 255)
    soft_gold = (255, 224, 163, 255)

    # Base and fulcrum.
    draw.rounded_rectangle((178, 382, 334, 406), radius=12, fill=white)
    draw.polygon([(256, 318), (207, 386), (305, 386)], fill=white)

    # Upright, cross beam, and finial.
    draw.rounded_rectangle((245, 104, 267, 354), radius=11, fill=white)
    draw.rounded_rectangle((92, 149, 420, 171), radius=11, fill=white)
    draw.ellipse((239, 88, 273, 122), fill=gold, outline=soft_gold, width=3)

    # Hanging pans.
    for cx in (126, 386):
        draw.line([(cx, 165), (cx - 56, 240)], fill=white, width=9)
        draw.line([(cx, 165), (cx + 56, 240)], fill=white, width=9)
        # Bowls are the lower half of an ellipse, plus a lip.
        draw.rounded_rectangle((cx - 64, 232, cx + 64, 246), radius=7, fill=gold)
        draw.pieslice((cx - 63, 213, cx + 63, 291), start=0, end=180, fill=white)
        draw.arc((cx - 38, 246, cx + 38, 282), start=12, end=168, fill=(188, 218, 241, 255), width=5)

    return image


def main() -> None:
    image = make_icon()
    # Multi-resolution ICO read directly by Tk and embedded in the exe.
    icon_path = ASSETS / "app.ico"
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    image.save(icon_path, format="ICO", sizes=sizes)
    print(f"Wrote {icon_path}")


if __name__ == "__main__":
    main()
