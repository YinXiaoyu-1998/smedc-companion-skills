"""Count a fixed vocabulary in the authorized, deduplicated restaurant reviews."""

import re
import unicodedata
from collections import defaultdict

# Only exact, allow-listed phrases and neutral modifiers can enter automatic excerpts.
# Longer terms take precedence at any position (e.g. 排队时间 before 排队).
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
TOKENS = re.compile("|".join(map(re.escape, sorted(TERMS, key=lambda term: (-len(term), term)))))
SAFE_CONTEXT = re.compile(r"(?:的|了|也|又|还|有点|一点|非常|比较|特别|总是|真的|太|很|更|较|久|快|慢|好|差|少|多|大|小|不|挺|一直|最|和|与|、|\s)*")
PII = re.compile(
    r"https?://[^\s，。！？；]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"(?<!\d)(?:\d[ \-–—.]*){6,}[\dXx](?!\d)|"
    r"(?<!\w)@[^\s@，。！？；]+|"
    r"(?:姓名|名字|联系人|手机|电话|微信(?:号)?|账号|订单号|地址|身份证|住址|昵称|QQ)"
    r"\s*[:：=]\s*[^，。！？；\s]+|"
    r"(?:[\u3400-\u9fff]{1,3}(?:先生|女士|小姐)|(?:小|老)[赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦许何吕张刘黄徐马胡郭林罗梁宋谢唐邓曹彭曾肖田董袁潘于苏叶程蔡丁魏薛魏孟傅范汪姚])",
    re.IGNORECASE,
)
SOURCE_NAMES = {"美团", "大众点评", "点评", "美团外卖", "meituan", "dianping"}


def clean_review(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", text)
    return PII.sub("[已隐去]", text).strip()


def contextual_excerpt(sentence: str, matches: list, index: int) -> str:
    match = matches[index]
    start, end = match.span()
    if index and SAFE_CONTEXT.fullmatch(sentence[matches[index - 1].end():start]):
        start = matches[index - 1].start()
    if index + 1 < len(matches) and SAFE_CONTEXT.fullmatch(sentence[end:matches[index + 1].start()]):
        end = matches[index + 1].end()
    return sentence[start:end]


def review_word_groups(groups: list[dict]) -> dict:
    by_store = {row["store_name"]: defaultdict(list) for row in groups}
    overall = defaultdict(list)
    seen = set()
    for row in sorted(groups, key=lambda item: (
        item["store_name"], item["date"], item["source"], item["text"],
    )):
        store = row["store_name"]
        text = clean_review(row["text"])
        identity = store, re.sub(r"\s+|\[[^\]]+\]", "", text)
        if identity in seen:
            continue
        seen.add(identity)
        observed = {}
        for sentence in re.split(r"[。!！?？;；,，\n]", text):
            matches = list(TOKENS.finditer(sentence))
            for index, match in enumerate(matches):
                observed.setdefault(match.group(), contextual_excerpt(sentence, matches, index))
        source = row["source"] if row["source"] in SOURCE_NAMES else "顾客评价"
        for term, excerpt in observed.items():
            item = {"store_name": store, "source": source, "date": row["date"], "excerpt": excerpt}
            by_store[store][term].append(item)
            overall[term].append(item)

    def pack(index: dict) -> list:
        ranked = sorted(index.items(), key=lambda entry: (-len(entry[1]), entry[0]))[:36]
        return [{
            "id": f"w{order}", "label": term, "count": len(evidence),
            "evidence": sorted(evidence, key=lambda item: item["date"], reverse=True)[:6],
        } for order, (term, evidence) in enumerate(ranked, 1)]

    return {
        "all": pack(overall),
        "stores": {store: pack(index) for store, index in by_store.items()},
        "review_count": len(seen),
        "store_counts": {store: sum(name == store for name, _ in seen) for store in by_store},
    }
