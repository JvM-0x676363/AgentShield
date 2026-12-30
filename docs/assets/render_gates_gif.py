"""Renders a transcript of real sessions as an animated GIF.

The transcripts are gates-demo.json (permission rules) and guidance-demo.json
(instructions).

Usage, from the repository root:
    python docs/assets/render_gates_gif.py docs/assets/gates-demo.json docs/assets/gates-demo.gif
Add --frames DIR to also write the last frame of each scene as DIR/sheet.png.

Put only output from real sessions in the transcript. When a rule, a message
or the hook output changes, run the scenes again and update the version in
"note". Never put a real secret, user name or absolute home path in it.
Needs Pillow and a monospace font (Cascadia Mono, Consolas or DejaVu Sans Mono).
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

W, H, M = 880, 400, 32
BG, PANEL, LINE = "#0d1117", "#161b22", "#30363d"
TEXT, DIM, ACCENT = "#e6edf3", "#9da7b3", "#79c0ff"
TONES = {"ok": "#56d364", "bad": "#ff7b72", "warn": "#e3b341"}
FONTS = ("C:/Windows/Fonts/CascadiaMono.ttf", "C:/Windows/Fonts/consola.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/System/Library/Fonts/Menlo.ttc")


def font(size):
    for path in FONTS:
        if os.path.isfile(path):
            return ImageFont.truetype(path, size)
    raise SystemExit("no monospace font found")


BODY, HEAD, SMALL = font(18), font(22), font(14)


def text(draw, xy, value, fill, face=BODY):
    if xy[0] + draw.textlength(value, font=face) > W - M:
        raise SystemExit("text does not fit: " + value)
    draw.text(xy, value, fill=fill, font=face)


def frame(data, index, typed=None, lines=0, badge=False):
    scene = data["scenes"][index]
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    text(d, (M, 20), data["title"], DIM, SMALL)
    count = "%d / %d" % (index + 1, len(data["scenes"]))
    d.text((W - M, 20), count, fill=DIM, font=SMALL, anchor="ra")
    text(d, (M, 44), scene["caption"], TEXT, HEAD)
    d.rounded_rectangle((M, 86, W - M, 298), 8, fill=PANEL, outline=LINE)
    x, y = M + 20, 104
    is_shell = "shell" in scene
    line = scene["shell"] if is_shell else scene["prompt"]
    shown = line if typed is None else line[:typed]
    text(d, (x, y), "$" if is_shell else ">", ACCENT)
    text(d, (x + 24, y), shown + ("" if typed is None else "\u2588"), TEXT)
    y += 34
    if typed is None and not is_shell:
        text(d, (x, y), "\u25cf", TONES[scene["tone"]] if lines else DIM)
        text(d, (x + 24, y), scene["call"], TEXT)
        y += 28
    for i, row in enumerate(scene["output"][:lines]):
        if "FINDINGS" in row:
            fill = TONES[scene["tone"]]
        else:
            fill = TEXT if is_shell and not row.startswith("  ") else DIM
        text(d, (x + 24, y + i * 26), row, fill)
    if badge:
        tone = TONES[scene["tone"]]
        width = d.textlength(scene["badge"], font=BODY)
        d.rounded_rectangle((M, 314, M + width + 28, 348), 6, fill=tone)
        d.text((M + 14, 331), scene["badge"], fill=BG, font=BODY, anchor="lm")
        text(d, (M + width + 44, 322), scene["why"], TEXT, SMALL)
    text(d, (M, 368), data["note"], DIM, font(12))
    return im


def main():
    src, out = sys.argv[1:3]
    data = json.load(open(src, encoding="utf-8"))
    frames, times, finals = [], [], []

    def add(im, ms):
        frames.append(im)
        times.append(ms)

    for i, scene in enumerate(data["scenes"]):
        line = scene.get("shell") or scene["prompt"]
        for n in range(0, len(line), 3):
            add(frame(data, i, typed=n), 60)
        add(frame(data, i, typed=len(line)), 250)
        add(frame(data, i), 350)
        if "shell" in scene:
            for n in range(1, len(scene["output"])):
                add(frame(data, i, lines=n), 180)
        add(frame(data, i, lines=len(scene["output"])), 400)
        finals.append(frame(data, i, lines=len(scene["output"]), badge=True))
        add(finals[-1], 2300 if i < len(data["scenes"]) - 1 else 4000)

    sheet = Image.new("RGB", (W, H * len(finals)))
    for i, im in enumerate(finals):
        sheet.paste(im, (0, H * i))
    # Swatches keep the small colored marks from being merged into grey.
    colors = [TEXT, DIM, ACCENT] + list(TONES.values())
    swatches = Image.new("RGB", (W, sheet.height + 60 * len(colors)))
    swatches.paste(sheet, (0, 0))
    for i, color in enumerate(colors):
        swatches.paste(color, (0, sheet.height + 60 * i, W, sheet.height + 60 * (i + 1)))
    palette = swatches.quantize(128, dither=Image.Dither.NONE)
    small = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    small[0].save(out, save_all=True, append_images=small[1:], duration=times, loop=0, optimize=True, disposal=1)
    print("%d frames, %.1f s, %d KB" % (len(frames), sum(times) / 1000, os.path.getsize(out) // 1024))
    if "--frames" in sys.argv:
        sheet.save(os.path.join(sys.argv[sys.argv.index("--frames") + 1], "sheet.png"))


if __name__ == "__main__":
    main()
