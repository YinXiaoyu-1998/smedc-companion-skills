import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from review_words import clean_review, legacy_review_text, review_word_groups


class ReviewWordsTests(unittest.TestCase):
    @staticmethod
    def row(text, store="测试一店", source="点评评价", date="2026-07-26"):
        return {"store_name": store, "source": source, "date": date,
                "text": legacy_review_text(text), "original_text": text,
                "id": "transport-row-id", "reviewerName": "account-handle", "merchantReply": "店家回复"}

    def test_links_all_exact_and_alias_reviews_once_and_preserves_store_scope(self):
        direct = [self.row(f"第{i}份很入味，入味。服务态度好。") for i in range(13)]
        alias = self.row("味道足，够味；接待态度好。", "测试二店", "美团评价")
        rows = [*direct, alias, dict(direct[0]), self.row("服务不错，味道清淡。")]
        result = review_word_groups(rows)
        self.assertEqual(result, review_word_groups(list(reversed(rows))))
        score = {row["label"]: row for row in result["all"]}
        seasoning = score["入味"]
        refs = seasoning["review_ids"]
        self.assertEqual((seasoning["id"], seasoning["count"], len(set(refs))), ("word-入味", 14, 14))
        self.assertEqual(seasoning["aliases"], ["够味", "味道足"])
        self.assertRegex(seasoning["legacy_id"], r"^w\d+$")
        self.assertEqual(score["服务态度"]["count"], 14)
        self.assertEqual(score["服务"]["count"], 14)
        self.assertEqual(score["味道"]["count"], 2)
        self.assertEqual(len(result["reviews"]), 15)
        matched = [result["reviews"][key] for key in refs]
        self.assertEqual(sum("入味" in review["text"] for review in matched), 13)
        self.assertIn({"store_name": "测试二店", "source": "美团评价", "date": "2026-07-26",
                       "text": alias["original_text"]}, matched)
        one_store = next(word for word in result["stores"]["测试一店"] if word["label"] == "入味")
        self.assertEqual(one_store["count"], 13)
        self.assertTrue(all(result["reviews"][key]["store_name"] == "测试一店" for key in one_store["review_ids"]))
        for disallowed in ("transport-row-id", "account-handle", "店家回复"):
            self.assertNotIn(disallowed, str(result))

    def test_redacts_identifiers_without_normalizing_original_punctuation_or_linebreaks(self):
        body = ("  ＡＢＣ很入味！ 👩‍🍳\n老陈醋、Ｃｏｏｌ。电话是打不通的。\n"
                "发信给qa@example.invalid。电话：１３８ ００１３ ８０００。\n"
                "联系张先生，订单号：#SAMPLE-0919，微信号：Private_Handle，@demo_user.\n"
                "收货地址：北京市示例路８号 ２栋３０１室，<b>够味</b>。  ")
        expected = ("  ＡＢＣ很入味！ 👩‍🍳\n老陈醋、Ｃｏｏｌ。电话是打不通的。\n"
                    "发信给[已隐去]。电话：[已隐去]。\n"
                    "联系[已隐去]，订单号：#[已隐去]，微信号：[已隐去]，[已隐去].\n"
                    "收货地址：[已隐去]，<b>够味</b>。  ")
        self.assertEqual(clean_review(body), expected)
        self.assertEqual(clean_review(expected), expected)

    def test_legacy_excerpt_is_not_indexed_as_a_full_review(self):
        row = self.row("举例：很入味。")
        del row["original_text"]
        result = review_word_groups([row])
        self.assertEqual(result["all"], [])
        self.assertEqual(result["reviews"], {})


if __name__ == "__main__":
    unittest.main()
