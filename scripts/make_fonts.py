"""Makes the TTF files the report PDF embeds (edge/assets/fonts), once, from the @fontsource
packages. Not part of the app: it needs `fonttools` and `brotli`, in an environment of their
own, and the unpacked package @fontsource/noto-sans.

    python scripts/make_fonts.py <frontend/node_modules/@fontsource> <noto-sans package>
"""

import shutil
import sys
import tempfile
from pathlib import Path

from fontTools.merge import Merger
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent.parent / "edge" / "assets" / "fonts"
LATIN = ("latin", "latin-ext")
MORE = ("greek", "greek-ext", "cyrillic", "cyrillic-ext", "vietnamese", "devanagari", "extra")
FONTS = (  # file, package, weight and style, subsets
    ("SchibstedGrotesk-Regular", "schibsted-grotesk", "400-normal", LATIN),
    ("SchibstedGrotesk-SemiBold", "schibsted-grotesk", "600-normal", LATIN),
    ("SchibstedGrotesk-Italic", "schibsted-grotesk", "400-italic", LATIN),
    ("Newsreader-Regular", "newsreader", "400-normal", LATIN),
    ("Outfit-Bold", "outfit", "700-normal", LATIN),
    ("NotoSans-Regular", "noto-sans", "400-normal", LATIN + MORE),
    ("NotoSans-SemiBold", "noto-sans", "600-normal", LATIN + MORE),
)
UNUSED = ("GSUB", "GPOS", "GDEF", "STAT", "DSIG", "kern", "gasp", "meta", "MVAR", "HVAR")


def make(name: str, folder: Path, package: str, style: str, subsets, tmp: Path) -> None:
    parts = []
    for subset in subsets:
        font = TTFont(folder / "files" / f"{package}-{subset}-{style}.woff2")
        font.flavor = None
        for tag in UNUSED:  # the PDF only needs the shapes, widths and names
            if tag in font:
                del font[tag]
        parts.append(tmp / f"{name}-{subset}.ttf")
        font.save(parts[-1])
    font = Merger().merge([str(p) for p in parts])
    for record in font["name"].names:
        if record.nameID in (4, 6):
            record.string = name
    font.save(OUT / f"{name}.ttf")
    print(name, len(font.getBestCmap()), "characters", (OUT / f"{name}.ttf").stat().st_size)


def main(fontsource: str, noto: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    folders = {p: Path(fontsource) / p for p in ("schibsted-grotesk", "newsreader", "outfit")}
    folders["noto-sans"] = Path(noto)
    with tempfile.TemporaryDirectory() as tmp:
        for name, package, style, subsets in FONTS:
            make(name, folders[package], package, style, subsets, Path(tmp))
    for package, folder in folders.items():
        shutil.copyfile(folder / "LICENSE", OUT / f"LICENSE-{package}.txt")


if __name__ == "__main__":
    main(*sys.argv[1:3])
