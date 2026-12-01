import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from review_words import clean_review, review_word_groups


class ReviewWordsTests(unittest.TestCase):
    def test_fixed_vocabulary_counts_distinct_reviews_and_links_only_safe_evidence(self):
        rows = [
            {"store_name": "测试一店", "source": "美团", "date": "2026-07-26",
             "text": "早餐排队，排队。牛肉面很好吃。联系张先生，电话：13800138000。"},
            {"store_name": "测试二店", "source": "大众点评", "date": "2026-07-25",
             "text": "午餐排队时间较久，环境很安静。"},
            {"store_name": "测试一店", "source": "meituan", "date": "2026-07-24",
             "text": "早餐排队，好吃。有疑问发信给qa@example.invalid。"},
        ]
        result = review_word_groups(rows)
        self.assertEqual(result, review_word_groups(list(reversed(rows))))
        score = {row["label"]: row for row in result["all"]}
        self.assertEqual(score["排队"]["count"], 2)
        self.assertEqual(score["排队时间"]["count"], 1)
        self.assertEqual(score["排队时间"]["evidence"][0]["store_name"], "测试二店")
        self.assertEqual(score["牛肉面"]["evidence"][0]["excerpt"], "牛肉面很好吃")
        self.assertNotIn("牛肉", score)
        self.assertNotIn("张先生", str(result))
        self.assertNotIn("13800138000", clean_review(rows[0]["text"]))
        self.assertNotIn("qa@example.invalid", clean_review(rows[-1]["text"]))
        self.assertNotIn("张先生", clean_review(rows[0]["text"]))


if __name__ == "__main__":
    unittest.main()
