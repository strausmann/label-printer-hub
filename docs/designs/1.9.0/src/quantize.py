# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shrinks the screenshots: the 390 px shots are taken at 2x and brought to 1x, then every PNG is quantized to 256 colours.
Run after shoot.mjs:  python3 docs/designs/1.9.0/src/quantize.py   (idempotent: 8-bit palette files are skipped)"""
import sys
from pathlib import Path
from PIL import Image

png = Path(__file__).resolve().parent.parent / "png"
for f in sorted(png.glob("*.png")):
    im = Image.open(f)
    if im.mode == "P":
        continue
    if "-390-" in f.name:  # the keyboard shots (390x500) stay at 2x
        im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
    im.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(f, optimize=True)
    print("quantized", f.name, file=sys.stderr)
