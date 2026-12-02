"""Index a fixed vocabulary against full, redacted restaurant reviews."""

import re
import unicodedata
from collections import defaultdict

TERMS = set("""
口味 味道 份量 价格 环境 服务 体验 菜品 上菜 出餐 等位 排队 排队时间 等待时间
堂食 外卖 配送 配送速度 打包 包装 漏送 送错 送餐 自取 保温 洒漏 包装破损
卫生 干净 整洁 吵闹 安静 座位 空调 停车 位置 好找 动线 餐具 油渍 桌面
收银 收银台 点餐 下单 加单 结账 买单 叫号 预订 发票 优惠 折扣 团购 套餐
性价比 实惠 划算 偏贵 便宜 贵了 价格合理 价格便宜
午餐 晚餐 早餐 夜宵 午高峰 晚高峰 周末 高峰时段
热乎 香脆 鲜嫩 新鲜 干柴 软烂 入味 咸鲜 咸淡 偏咸 太咸 清淡 偏淡 少油
油腻 太辣 微辣 辣度 偏甜 太甜 酸甜 够辣 不辣 火候 温度 凉了 太凉 不够热
好吃 一般 难吃 可口 下饭 可选 菜量 分量 量足 量少 辣椒 配菜 食材 米饭
面条 细面 米粉 拉面 面汤 汤底 汤汁 高汤 牛肉 羊肉 鸡肉 鸡蛋 五花肉 猪肉
牛腩 排骨 鱼虾 青菜 蔬菜 萝卜 豆腐 豆皮 豆芽 蒜泥 蘸料 饮料 小菜 馄饨 水饺
饺子 蒸饺 煎饺 包子 炒饭 炒面 牛肉面 牛肉粉 炸鸡 烧烤 烤串 火锅
服务态度 态度好 热情 贴心 周到 主动 耐心 态度差 冷淡 方便 方便快捷
上菜快 上菜慢 出餐快 出餐慢 等太久 排队久 等位久 慢了 速度快 速度慢
配送快 配送慢 骑手 漏单 加热 餐品凉 味道不错 招牌 回购 常来
退款 催单 缺货 售罄 推荐 满意 失望 改进 家庭聚餐 朋友聚餐 工作餐
""".split())
# Longer terms took precedence in the former rank-based links.
TOKENS = re.compile("|".join(map(re.escape, sorted(TERMS, key=lambda term: (-len(term), term)))))
ALIASES = {"入味": ("够味", "味道足"), "服务态度": ("接待态度", "待客态度")}
FORMAT_CONTROLS = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
LEGACY_PII = re.compile(
    r"https?://[^\s，。！？；]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"(?<!\d)(?:\d[ \-–—.]*){6,}[\dXx](?!\d)|"
    r"(?<!\w)@[^\s@，。！？；]+|"
    r"(?:姓名|名字|联系人|手机|电话|微信(?:号)?|账号|订单号|地址|身份证|住址|昵称|QQ)"
    r"\s*[:：=]\s*[^，。！？；\s]+|"
    r"(?:[\u3400-\u9fff]{1,3}(?:先生|女士|小姐)|(?:小|老)[赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦许何吕张刘黄徐马胡郭林罗梁宋谢唐邓曹彭曾肖田董袁潘于苏叶程蔡丁魏薛魏孟傅范汪姚])",
    re.IGNORECASE,
)
SOURCE_NAMES = {"美团", "大众点评", "点评", "美团外卖", "美团评价", "点评评价", "meituan", "dianping"}
SURNAMES = r"(?:欧阳|司马|上官|诸葛|[赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦许何吕张刘黄徐马胡郭林罗梁宋谢唐邓曹彭曾肖田董袁潘于苏叶程蔡丁魏薛魏孟傅范汪姚])"
PRIVATE_TEXT = re.compile(
    r"https?://[^\s,，。!?！？;；]+(?<![.)\]])|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|"
    r"(?<![A-Z0-9@])@[A-Z0-9_\u3400-\u9fff](?:[A-Z0-9_.\-\u3400-\u9fff]{0,30}[A-Z0-9_\u3400-\u9fff])?|"
    r"(?<![\d.])(?:\+?86[ \t-]*)?1[3-9](?:[ \t-]*\d){9}(?!\d)|"
    r"(?<!\d)(?:\(?0\d{2,3}\)?[ \t-]+)\d{7,8}(?:[ \t-]+\d{1,5})?(?!\d)|"
    r"(?<![\d.])\d{7,}[Xx]?(?!\d)|"
    r"[\u3400-\u9fff]{1,24}(?:路|街|巷|胡同|弄)[ \t]*\d{1,5}号(?:[ \t]*\d{1,5}(?:楼|栋|幢|单元|层|室|房))*|"
    r"(?<!\d)\d{1,4}(?:楼|栋|幢|单元)[ \t]*\d{1,5}(?:单元|层|室|房)(?:[ \t]*\d{1,5}(?:层|室|房))*|"
    rf"{SURNAMES}[\u3400-\u9fff]{{0,2}}(?:先生|女士|小姐)|"
    rf"(?:小|老){SURNAMES}(?=$|[\s,，。!?！？;；、]|师傅|店长|老板|服务员)",
    re.IGNORECASE,
)
LABELED_PRIVATE_TEXT = re.compile(
    r"(?:姓名|名字|联系人|昵称|收件人|收货人|身份证(?:号)?|手机(?:号)?|电话|微信(?:号)?|QQ(?:号)?|账号)"
    r"(?:[ \t]*[:=][ \t]*|[ \t]+)(?P<contact>[^\s,，。!?！？;；]+(?<![.)]))|"
    r"(?:微信(?:号)?|QQ(?:号)?|账号)[ \t]*(?:为|是)[ \t]*(?P<handle>[A-Z0-9_][A-Z0-9_.-]{2,31})|"
    rf"(?:姓名|联系人|收件人|收货人)[ \t]*(?:为|是)[ \t]*(?P<name>{SURNAMES}[\u3400-\u9fff]{{1,2}})"
    r"(?=$|[\s,，。!?！？;；、])|"
    r"(?:订单(?:号|编号|ID)|单号|交易号|流水号|取餐码)"
    r"[ \t]*(?:[:=]|为|是)?[ \t]*#?(?P<identifier>[A-Z0-9][A-Z0-9_-]{2,})|"
    r"(?:收货地址|送餐地址|家庭地址|地址|住址)[ \t]*(?:[:=]|为|是)[ \t]*(?P<address>[^\n\r,.，。!?！？;；]+)",
    re.IGNORECASE,
)


def clean_review(text: str) -> str:
    """Redact spans in the original; use normalization only to detect identifiers."""
    search, positions = [], []
    for index, char in enumerate(text):
        if FORMAT_CONTROLS.fullmatch(char):
            continue
        folded = unicodedata.normalize("NFKC", char)
        search.append(folded)
        positions.extend([index] * len(folded))
    folded_text = "".join(search)
    spans = sorted(match.span(match.lastgroup or 0)
                   for pattern in (PRIVATE_TEXT, LABELED_PRIVATE_TEXT) for match in pattern.finditer(folded_text))
    redactions = []
    for start, stop in spans:
        first, last = positions[start], positions[stop - 1] + 1
        if redactions and redactions[-1][1] > first:
            redactions[-1][1] = max(last, redactions[-1][1])
        else:
            redactions.append([first, last])
    parts, offset = [], 0
    for first, last in redactions:
        parts.extend((text[offset:first], "[已隐去]"))
        offset = last
    return "".join((*parts, text[offset:]))


def legacy_review_text(text: str) -> str:
    """Retain the existing advisory citation and duplicate-matching text basis."""
    return LEGACY_PII.sub("[已隐去]", FORMAT_CONTROLS.sub("", unicodedata.normalize("NFKC", text))).strip()


def review_identity(text: str) -> str:
    return re.sub(r"\s+|\[[^\]]+\]", "", text)


def review_source(source) -> str:
    return source if isinstance(source, str) and source in SOURCE_NAMES else "顾客评价"


def review_word_groups(groups: list[dict]) -> dict:
    by_store = {row["store_name"]: defaultdict(list) for row in groups}
    overall, legacy_overall = defaultdict(list), defaultdict(int)
    legacy_by_store = {name: defaultdict(int) for name in by_store}
    store_counts = dict.fromkeys(by_store, 0)
    reviews = {}
    seen = set()
    for row in sorted(groups, key=lambda item: (
        item["store_name"], item["date"], review_source(item["source"]), item["text"],
        item.get("original_text", ""),
    )):
        store = row["store_name"]
        original = row.get("original_text")
        identity = store, review_identity(row["text"])
        if identity in seen or not isinstance(original, str) or not original.strip():
            continue
        seen.add(identity)
        store_counts[store] += 1
        for term in set(TOKENS.findall(row["text"])):
            legacy_by_store[store][term] += 1
            legacy_overall[term] += 1
        text = clean_review(original)
        matches = {term for term in TERMS if term in text or any(
            alias in text for alias in ALIASES.get(term, ()))}
        if matches:
            local_id = f"r{len(reviews) + 1}"
            reviews[local_id] = {"store_name": store, "source": review_source(row["source"]),
                                 "date": row["date"], "text": text}
            for term in matches:
                by_store[store][term].append(local_id)
                overall[term].append(local_id)

    def pack(index: dict, legacy_counts: dict) -> list:
        legacy = {term: f"w{rank}" for rank, (term, _) in enumerate(
            sorted(legacy_counts.items(), key=lambda entry: (-entry[1], entry[0]))[:36], 1)}
        ranked = sorted(index.items(), key=lambda entry: (-len(entry[1]), entry[0]))
        # Keep former ranked links accessible if a few terms leave the cloud due to aliases.
        return [{
            "id": f"word-{term}", "label": term, "count": len(references),
            "aliases": list(ALIASES.get(term, ())), "legacy_id": legacy.get(term),
            "review_ids": sorted(references, key=lambda key: reviews[key]["date"], reverse=True),
        } for rank, (term, references) in enumerate(ranked) if rank < 36 or term in legacy]

    return {
        "all": pack(overall, legacy_overall),
        "stores": {store: pack(index, legacy_by_store[store]) for store, index in by_store.items()},
        "review_count": len(seen),
        "store_counts": store_counts,
        "reviews": reviews,
    }
