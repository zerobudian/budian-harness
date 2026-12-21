"""Sidebar UI proportions (DSH parity) static contract.

Guards the CSS-only sidebar pass appended to ``dist/zd-home-shell.css``:
- the brand row renders "BUDIAN HARNESS" uppercase while the markup stays
  lowercase (the desktop titlebar is handled elsewhere);
- the primary "new chat" action is a filled, centered, 40px rounded button
  and stays >= 40px on coarse pointers;
- plugin rows and the footer settings row are 36px with 17px icons;
- every appended rule stays scoped under ``#app > .sidebar``, wins the
  cascade by ID specificity + order, and adds no glass/blur layer.
"""
from __future__ import annotations

import re
from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"
MARKER = "Sidebar proportions (DSH parity)"


def _css(name: str = "zd-home-shell.css") -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _tail() -> str:
    """The appended, clearly-labelled sidebar-proportions block."""
    css = _css()
    index = css.find(MARKER)
    assert index != -1, "appended sidebar-proportions block is missing"
    return css[index:]


def _rule(text: str, selector: str) -> str:
    """Return the declaration body of the first rule opening at ``selector``."""
    match = re.search(re.escape(selector) + r"[^{}]*?\{([^{}]*)\}", text)
    assert match, f"missing rule: {selector}"
    return match.group(1)


def test_brand_is_uppercase_visually_and_markup_stays_lowercase():
    html = (DIST / "index.html").read_text(encoding="utf-8")
    # Selector hooks exist and the brand copy stays lowercase in the DOM: the
    # visual uppercase is CSS-only. (The document <title> is already uppercase
    # and is scoped out here.)
    assert 'class="home-brand"' in html
    brand_html = html.split('class="home-brand"', 1)[1].split("</div>", 1)[0]
    assert 'class="brand"' in brand_html
    assert "budian harness" in brand_html
    assert "BUDIAN HARNESS" not in brand_html

    tail = _tail()
    brand = _rule(tail, "#app > .sidebar .home-brand .brand")
    assert "text-transform: uppercase;" in brand
    assert "font-weight: 600;" in brand
    assert "gap: 10px;" in brand
    assert "letter-spacing: 0.04em;" in brand

    home_brand = _rule(tail, "#app > .sidebar .home-brand")
    assert "min-height: 52px;" in home_brand
    assert "padding: 0 12px;" in home_brand

    icon = _rule(tail, "#app > .sidebar .home-brand .budian")
    assert "width: 24px;" in icon and "height: 24px;" in icon


def test_side_main_and_new_chat_proportions():
    tail = _tail()
    assert "padding: 10px 10px 12px;" in _rule(tail, "#app > .sidebar .side-main")

    button = _rule(tail, "#app > .sidebar .new-chat")
    for decl in (
        "position: relative;",
        "justify-content: center;",
        "height: 40px;",
        "min-height: 40px;",
        "gap: 10px;",
        "padding: 0 12px;",
        "margin: 0 0 6px;",
        "border: 0;",
        "border-radius: var(--zd-radius-lg, 12px);",
        "background: var(--zd-surface-hover, var(--zd-hover));",
        "color: var(--zd-fg);",
        "font-size: var(--zd-text-base, 14px);",
        "font-weight: 500;",
        "box-shadow: none;",
    ):
        assert decl in button, decl
    # A real token fill, not the old transparent 32px row.
    assert "background: transparent;" not in button

    hover = _rule(tail, "#app > .sidebar .new-chat:hover")
    assert "background: var(--zd-selected, var(--zd-hover));" in hover
    assert "color: var(--zd-fg);" in hover
    assert "#app > .sidebar .new-chat:focus-visible {" in tail

    kbd = _rule(tail, "#app > .sidebar .new-chat kbd")
    assert "position: absolute;" in kbd
    assert "right: 10px;" in kbd
    assert "margin: 0;" in kbd
    assert "color: var(--zd-fg-subtlest);" in kbd
    assert "font-size: var(--zd-text-xs, 10px);" in kbd
    assert "white-space: nowrap;" in kbd


def test_side_entry_and_footer_rows_are_36px_with_17px_icons():
    tail = _tail()
    entry = _rule(tail, "#app > .sidebar .side-entry")
    for decl in (
        "height: 36px;",
        "min-height: 36px;",
        "gap: 10px;",
        "padding: 0 10px;",
        "margin: 0 0 2px;",
    ):
        assert decl in entry, decl
    entry_hover = _rule(tail, "#app > .sidebar .side-entry:hover")
    assert "background: var(--zd-hover);" in entry_hover
    assert "#app > .sidebar .side-entry:focus-visible {" in tail

    footer = _rule(tail, "#app > .sidebar .side-footer")
    assert "padding: 8px 10px;" in footer
    settings = _rule(tail, "#app > .sidebar .side-footer > button:first-child")
    assert "min-height: 36px;" in settings
    assert "gap: 10px;" in settings
    assert "padding: 0 10px;" in settings
    assert "font-size: var(--zd-text-base, 14px);" in settings

    for selector in (
        "#app > .sidebar .new-chat svg",
        "#app > .sidebar .side-entry svg",
        "#app > .sidebar .side-footer > button:first-child svg",
    ):
        block = _rule(tail, selector)
        assert "width: 17px;" in block and "height: 17px;" in block, selector


def test_appended_rules_are_id_scoped_and_win_the_cascade():
    css = _css()
    tail = _tail()
    # Every appended rule opens with #app > .sidebar, so it outranks the
    # legacy class-only .home-mode/.chat-mode and :root[data-theme] overrides
    # in ui.css/model-picker.css; no !important anywhere in the sheet.
    def selectors(text: str) -> list[str]:
        cleaned = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        # _tail() starts at the marker inside the leading block comment.
        first_brace = cleaned.find("{")
        comment_end = cleaned.find("*/")
        if comment_end != -1 and (first_brace == -1 or comment_end < first_brace):
            cleaned = cleaned[comment_end + 2 :]
        found: list[str] = []

        def walk(start: int, end: int) -> None:
            i = start
            while i < end:
                while i < end and cleaned[i] in " \t\r\n;":
                    i += 1
                if i >= end:
                    break
                brace = cleaned.find("{", i, end)
                assert brace != -1, f"unbalanced CSS tail near: {cleaned[i:i+80]!r}"
                prelude = cleaned[i:brace].strip()
                depth = 1
                quote: str | None = None
                k = brace + 1
                while k < end and depth:
                    ch = cleaned[k]
                    if quote:
                        if ch == "\\":
                            k += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in "'\"":
                        quote = ch
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                    k += 1
                assert depth == 0, f"unclosed CSS block: {prelude!r}"
                if prelude.startswith("@"):
                    if prelude.startswith(("@media", "@supports", "@layer")):
                        walk(brace + 1, k - 1)
                else:
                    found.append(prelude)
                i = k

        walk(0, len(cleaned))
        return found

    parsed = selectors(tail)
    assert parsed, "appended sidebar tail contains no rules"
    for selector in parsed:
        for part in selector.split(","):
            assert part.strip().startswith("#app > .sidebar"), selector
    assert "!important" not in css
    assert re.search(r":root\s*\{", re.sub(r"/\*.*?\*/", "", tail, flags=re.S)) is None

    # The block is appended after the compact sidebar rules and the earlier
    # coarse-pointer block, so same-specificity rules resolve to the new ones.
    assert css.index(MARKER) > css.index("#app > .sidebar .new-chat {")
    touch = "@media (hover: none) and (pointer: coarse)"
    assert css.count(touch) >= 2
    assert css.rindex(touch) > css.index(MARKER)


def test_touch_does_not_shrink_new_chat_below_40px():
    tail = _tail()
    touch = tail.split("@media (hover: none) and (pointer: coarse)", 1)
    assert len(touch) == 2, "touch override for new-chat missing"
    button = _rule(touch[1], "#app > .sidebar .new-chat")
    heights = [int(value) for value in re.findall(r"(?:min-)?height:\s*(\d+)px;", button)]
    assert heights, button
    assert min(heights) >= 40, button


def test_existing_row_tokens_and_nav_label_survive():
    css = _css()
    tail = _tail()
    # The appended block does not touch session rows or the 28px nav label.
    assert ".nav-label" not in tail
    assert ".session" not in tail
    nav_label = _rule(css, "#app > .sidebar .nav-label")
    assert "height: 28px;" in nav_label and "min-height: 28px;" in nav_label
    assert "min-height: var(--zd-list-row, 28px);" in css
    assert "min-height: var(--zd-list-row-touch, 36px);" in css


def test_sidebar_sheet_has_no_glass_or_blur_layers():
    css = _css()
    assert "backdrop-filter" not in css
    assert "-webkit-backdrop-filter" not in css
    assert "filter: blur" not in css
    assert "!important" not in css
    # Flat token surfaces: the primary fill is opaque-token driven, not a
    # transparent glass layer.
    assert "transparent" not in _rule(_tail(), "#app > .sidebar .new-chat")
