from datetime import timedelta
from report_ui import e, num, pct

GOLD, BLUE, RED, INK = "#bc8423", "#375b87", "#b94736", "#252d39"
LIGHT = "#e2e6e8"


def label(x, y, s, anchor="start", color=INK, size=15):
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" font-size="{size}">{e(s)}</text>'


def rect(x, y, w, color, h=10):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h}" fill="{color}" rx="3"/>'


def svg(title, height, parts):
    if not parts:
        parts = [label(490, height // 2, "缺少可比证据，暂不绘制数值", "middle")]
    return (
        f'<div class="quarter-plot" tabindex="0" aria-label="{e(title)}">'
        f'<svg role="img" aria-label="{e(title)}" viewBox="0 0 980 {height}">'
        f"<title>{e(title)}</title>{''.join(parts)}</svg></div>"
    )


def short(text):
    return text[:14] + ("…" if len(text) > 14 else "")


def ranking(plan):
    items = [r for r in plan["pool"] if r["id"] in plan["scores"]][:12]
    parts = []
    if items:
        parts = [
            label(10, 21, "优先复核 · 最多十二道"),
            label(690, 21, "拟本季", "start", GOLD),
            label(780, 21, "后续", "start", BLUE),
            label(858, 21, "需先核实", "start", RED),
        ]
    for i, r in enumerate(items):
        y = 42 + i * 32
        score = plan["scores"][r["id"]]
        color = GOLD if r["id"] in plan["exits"] else RED if r["penetration"] < 0.03 else BLUE
        parts.extend(
            [
                f"<g><title>{e(r['label'])}</title>",
                label(10, y + 13, short(r["label"])),
                rect(248, y, 624, LIGHT, 15),
                rect(248, y, 624 * float(score), color, 15),
                label(964, y + 13, pct(score), "end"),
                "</g>",
            ]
        )
    return svg("汰换复核顺序", 432, parts)


def comparison(samples):
    parts = []
    for i, (color, stage) in enumerate(zip((BLUE, GOLD, RED), ("观测", "拟本季", "全池压力测试"))):
        x = 242 + i * 201
        parts.extend([rect(x, 8, 25, color), label(x + 34, 19, stage)])
    for i, title in enumerate(("可比产品数", "原 CC 道数", "毛利率")):
        values = [sample[i] if sample else None for sample in samples]
        limit = max([1] + [abs(float(v)) for v in values if v is not None])
        parts.append(label(12, 66 + 60 * i, title))
        for j, (value, color) in enumerate(zip(values, (BLUE, GOLD, RED))):
            y = 34 + 60 * i + 16 * j
            if value is not None and value >= 0:
                parts.append(rect(167, y, 664 * float(value) / limit, color, 10))
            text = pct(value) if i == 2 else num(value, 0)
            parts.append(label(960, y + 11, text, "end", color, 14))
    return svg("剔除后静态复算，各指标独立刻度", 214, parts)


def sections(rows, minimum):
    parts = []
    if rows:
        parts = [
            label(10, 20, "按结构营业额排序 · 最多十一组"),
            label(680, 20, "实际道数", "start", BLUE),
            label(808, 20, "八人桌参考", "start", GOLD),
        ]
    limit = max([1] + [r["skuCount"] for r in rows] + list(minimum.values()))
    for i, r in enumerate(rows[:11]):
        y = 36 + i * 33
        name = r["name"]
        parts.extend([f"<g><title>{e(name)}</title>", label(10, y + 16, short(name))])
        for j, (value, color) in enumerate(zip((r["skuCount"], minimum.get(name)), (BLUE, GOLD))):
            if value is not None:
                parts.append(rect(247, y + 13 * j, 618 * value / limit, color))
            parts.append(label(924, y + 10 + 13 * j, num(value, 0), "end", color, 13))
        parts.append("</g>")
    return svg("板块实际道数与八人桌建议下限", 404, parts)


STEPS = [
    (-49, "数据体检"),
    (-42, "季度定题"),
    (-35, "存量清算"),
    (-28, "上新需求"),
    (-21, "候选落位"),
    (-14, "试菜定价"),
    (-7, "上线备产"),
    (0, "上线追踪"),
]


def timing(launch, offset):
    return (launch + timedelta(days=offset)).isoformat() if launch else "日期待定"


def timeline(launch):
    parts = [rect(65, 75, 850, LIGHT, 3)]
    for i, (d, stage) in enumerate(STEPS):
        color = BLUE if d else GOLD
        x = 64 + 121 * i
        parts.extend(
            [
                label(x, 47, f"T{d}" if d else "T0", "middle", color, 18),
                f'<circle cx="{x}" cy="76" r="7" fill="{color}"/>',
                label(x, 111, stage, "middle"),
                label(x, 137, timing(launch, d), "middle", color, 14),
            ]
        )
    parts.append(label(490, 183, f"首周查执行，复评区间 {timing(launch, 8)} 至 {timing(launch, 28)}", "middle"))
    return svg("季度推进时间轴", 200, parts)
