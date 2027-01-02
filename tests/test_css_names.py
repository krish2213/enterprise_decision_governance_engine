"""frontend/src: one icon set, and in index.css a top-level class or keyframe name is defined once.

Two pages once shared `.big` (the sign-in mark and the board percentage): the sign-in
rules moved the board's numbers off the board and hid them on phones. A second rule for
the same bare class at the top level is how that starts, so it fails here. Overrides
inside @media blocks are allowed: they refine the one top-level rule.
"""

import re
from collections import defaultdict
from pathlib import Path

CSS = Path(__file__).resolve().parents[1] / "frontend" / "src" / "index.css"


def top_level_names(css: str) -> tuple[dict, dict]:
    """(bare classes, keyframes) defined at the top level, each with the lines it is on."""
    css = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group().count("\n"), css, flags=re.S)
    classes, frames = defaultdict(list), defaultdict(list)
    depth, start = 0, 0
    for i, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                head = css[start:i].strip()
                line = css.count("\n", 0, i) + 1
                if head.startswith("@keyframes"):
                    frames[head.split()[1]].append(line)
                elif not head.startswith("@"):
                    for sel in head.split(","):
                        if re.fullmatch(r"\.[\w-]+", sel.strip()):
                            classes[sel.strip()].append(line)
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                start = i + 1
        elif ch == ";" and depth == 0:  # @import and similar
            start = i + 1
    return classes, frames


def _twice(names: dict) -> dict:
    return {k: v for k, v in names.items() if len(v) > 1}


def test_no_class_or_keyframe_is_defined_twice():
    classes, frames = top_level_names(CSS.read_text(encoding="utf-8"))
    assert classes, "the parser found no classes: it is broken"
    assert _twice(classes) == {}, f"class defined twice at the top level: {_twice(classes)}"
    assert _twice(frames) == {}, f"keyframes defined twice: {_twice(frames)}"


def test_the_check_catches_a_second_definition():
    css = """
    /* .big { } in a comment does not count */
    .big { font-size: 52px; }
    .a, .big { color: red; }
    .big li { margin: 0; }
    @media (max-width: 900px) { .big { display: none; } }
    @keyframes bh { from { opacity: 0; } }
    @keyframes bh { to { opacity: 1; } }
    """
    classes, frames = top_level_names(css)
    assert _twice(classes) == {".big": [3, 4]}  # not the descendant or the media override
    assert list(_twice(frames)) == ["bh"]


# The mark's two halves, the live map's lines, and the gauge and charts. Every other icon
# comes from lucide-react.
DRAWN = {"components/EdgeMark.jsx", "pages/Running.jsx", "pages/Result.jsx", "pages/Report.jsx"}


def test_no_icon_is_drawn_by_hand():
    src = CSS.parent
    found = {
        f.relative_to(src).as_posix()
        for f in src.rglob("*.js*")
        if "<path" in f.read_text(encoding="utf-8")
    }
    assert found == DRAWN
