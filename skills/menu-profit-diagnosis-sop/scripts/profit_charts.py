"""Four offline SVG views of the supplied evidence. Ratios are fractions, not points."""

from decimal import Decimal, ROUND_HALF_UP
from html import escape

BLUE, GOLD, RED, GREEN = "#365d89", "#be8725", "#bf4031", "#187563"
INK, MUTED, HAIR = "#202c3a", "#596577", "#dde2e9"


def pct(x):
    if x is None:
        return "待核"
    return f"{(Decimal(str(x)) * 100).quantize(Decimal('.1'), rounding=ROUND_HALF_UP)}%"


def text(x, y, label, size=13, color=INK, anchor="start", bold=False):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
        f'text-anchor="{anchor}" font-weight="{600 if bold else 400}">{escape(str(label))}</text>'
    )


def bar(x, y, w, h, color, r=4):
    return f'<rect x="{x:.2f}" y="{y}" width="{w:.2f}" height="{h}" rx="{r}" fill="{color}"/>'


def figure(label, height, children):
    return (
        f'<div class="profit-chart" tabindex="0" aria-label="{escape(label)}">'
        f'<svg viewBox="0 0 680 {height}" role="img" aria-label="{escape(label)}">'
        f"<title>{escape(label)}</title>{''.join(children)}</svg></div>"
    )


def tiers(rows):
    """(name, count, revenue_share, profit_share) for head, middle and tail."""
    parts = [
        text(222, 24, "毛利额占比", 14, BLUE, "end", True),
        text(458, 24, "营业额占比", 14, GOLD, bold=True),
        '<path d="M340 32L422 149 340 266 258 149Z" fill="#f6f3ee" stroke="#e9dfca"/>',
    ]
    scale = max([1] + [abs(float(v)) for _, _, rev, gp in rows for v in (rev, gp) if v is not None])
    for i, (name, n, rev, gp) in enumerate(rows):
        y = 68 + i * 80
        parts.append(text(340, y, name, 15, INK, "middle", True))
        parts.append(text(340, y + 19, "待核" if n is None else f"{n} 道", 12, MUTED, "middle"))
        for left, val, color in [(True, gp, BLUE), (False, rev, GOLD)]:
            edge = 254 if left else 426
            if val is not None:
                w = abs(float(val)) * 180 / scale
                parts.append(bar(edge - 180 if left else edge, y - 6, 180, 14, "#f0f2f6"))
                parts.append(bar(edge - w if left else edge, y - 6, w, 14, color if val >= 0 else RED))
            parts.append(text(68 if left else 612, y + 6, pct(val), 12, color, "end" if left else "start", True))
    parts.append(text(340, 290, "两侧尺度一致，条长为占比绝对值，负贡献用红色表示。", 12, MUTED, "middle"))
    return figure("图 1 · 头腰尾贡献对照", 300, parts)


def concentration(shares, count):
    parts = []
    for i, (n, share) in enumerate(zip((1, 3, 10, 20), shares)):
        y = 10 + 35 * i
        parts.append(text(8, y + 15, f"前 {n} 道" if count >= n else f"前 {n} · 仅 {count} 道", 13))
        if share is not None:
            parts.extend([bar(118, y, 466, 20, "#f1f3f5"), bar(118, y, 466 * float(share), 20, BLUE if i != 2 else GOLD)])
        parts.append(text(662, y + 15, pct(share), 14, INK, "end", True))
    return figure("图 2 · 营业额集中度", 150, parts)


def grid(cells):
    """Cell values are (count, revenue_share, profit_share, representative)."""
    parts = [text(18, 20, "毛利额由高到低 ↓", 12, MUTED), text(663, 20, "营业额由低到高 →", 12, MUTED, "end")]
    for i, ab in enumerate(("CA", "BA", "AA", "CB", "BB", "AB", "CC", "BC", "AC")):
        x, y = 12 + (i % 3) * 221, 34 + (i // 3) * 114
        color = {"AA": GOLD, "CC": RED, "BB": BLUE}.get(ab, HAIR)
        parts.append(
            f'<rect x="{x}" y="{y}" width="212" height="104" rx="8" stroke="{color}" stroke-width="2" fill="white"/>'
        )
        parts.append(text(x + 13, y + 25, ab, 18, INK, bold=True))
        if ab not in cells:
            parts.append(text(x + 106, y + 67, "本期未分档", 13, MUTED, "middle"))
            continue
        n, rev, profit, name = cells[ab]
        parts.extend(
            [
                text(x + 199, y + 24, f"{n} 道", 13, INK, "end"),
                text(x + 13, y + 48, "营业额 " + pct(rev), 13, "#815912"),
                text(x + 199, y + 48, "毛利 " + pct(profit), 13, BLUE, "end"),
            ]
        )
        if name:
            short = str(name)
            parts.extend(
                [
                    f"<g><title>{escape(short)}</title>",
                    text(x + 13, y + 81, short[:13] + ("…" if len(short) > 13 else ""), 13, INK, bold=True),
                    "</g>",
                ]
            )
        else:
            parts.append(text(x + 13, y + 81, "本格无菜品", 12, MUTED))
    return figure("图 3 · 营业额与毛利额双维 ABC", 380, parts)


def mismatch(bands):
    """(price_band, quantity_share minus gross_profit_share)."""
    parts = [text(180, 21, "← 毛利贡献较高", 13, GREEN), text(560, 21, "销量占比较高 →", 13, RED, "end")]
    height = 56 + 34 * len(bands)
    parts.append(bar(369, 31, 1, height - 43, HAIR, 0))
    limit = max((abs(float(gap)) for _, gap in bands if gap is not None), default=0) or 1
    for i, (label, gap) in enumerate(bands):
        y = 40 + 34 * i
        parts.append(text(10, y + 14, label))
        if gap is None:
            parts.append(text(665, y + 14, "不可比较", 12, MUTED, "end"))
            continue
        width = abs(float(gap)) / limit * 190
        color = RED if gap > 0 else GREEN if gap < 0 else MUTED
        parts.append(bar(370 - width if gap < 0 else 370, y, width, 17, color, 3))
        value = (Decimal(str(gap)) * 100).quantize(Decimal(".1"), rounding=ROUND_HALF_UP)
        parts.append(text(665, y + 14, f"{value:+} 个百分点" if value else "0.0 个百分点", 12, color, "end", True))
    return figure("图 4 · 销量占比减毛利额占比", height, parts)
