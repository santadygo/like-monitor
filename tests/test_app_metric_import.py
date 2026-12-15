#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""截图识别「30日互动粉丝」的解析测试（不访问网络）。"""
import unittest

from panel_metrics import app_metric_import as importer


def block(content, x, y, w=120, h=40):
    return {
        "content": content,
        "top_left_x": x, "top_left_y": y,
        "bottom_right_x": x + w, "bottom_right_y": y + h,
        "confidence": 0.99,
    }


class ParseNumberTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(importer.parse_number("123.4万"), 1_234_000)
        self.assertEqual(importer.parse_number("278.9万"), 2_789_000)
        self.assertEqual(importer.parse_number("1.7万"), 17_000)
        self.assertEqual(importer.parse_number("2.3亿"), 230_000_000)
        self.assertEqual(importer.parse_number("1000万"), 10_000_000)
        self.assertEqual(importer.parse_number("12"), 12)
        self.assertIsNone(importer.parse_number("粉丝指数"))
        self.assertIsNone(importer.parse_number("12-12"))


class ParseOcrTest(unittest.TestCase):
    def test_fans_page_layout(self):
        blocks = [
            block("11:18", 178, 76, 133, 44),
            block("示例账号二", 603, 226, 112, 59),
            block("关注81", 237, 358, 188, 54),
            block("粉丝指数", 56, 640, 219, 40),
            block("30日互动粉丝", 666, 644, 272, 36),
            block("278.9万", 60, 711, 231, 54),
            block("123.4万", 662, 707, 157, 62),
            block("12-12", 664, 1335, 97, 35),
        ]
        parsed = importer.parse_ocr(blocks)
        self.assertEqual(parsed["nickname"], "示例账号二")
        self.assertEqual(parsed["fans_index"], 2_789_000)
        self.assertEqual(parsed["interactive_fans_30d"], 1_234_000)
        self.assertEqual(parsed["date"], "12-12")

    def test_chart_label_does_not_hijack_value(self):
        """提示条里的「30日互动粉丝 123.4万」不能被当成指标卡。"""
        blocks = [
            block("30日互动粉丝趋势", 63, 1107, 409, 40),
            block("数据48小时内更新", 892, 1108, 364, 35),
            block("30日互动粉丝", 680, 1400, 251, 30),
            block("123.4万", 971, 1397, 105, 38),
        ]
        parsed = importer.parse_ocr(blocks)
        self.assertIsNone(parsed["interactive_fans_30d"])

    def test_missing_labels_gives_none(self):
        parsed = importer.parse_ocr([block("随便什么", 100, 100)])
        self.assertIsNone(parsed["interactive_fans_30d"])
        self.assertIsNone(parsed["fans_index"])

    def test_clock_and_percent_are_not_nickname(self):
        blocks = [
            block("11:18", 178, 76, 133, 44),
            block("关注81", 237, 358, 188, 54),
        ]
        self.assertEqual(importer.parse_ocr(blocks)["nickname"], "")


if __name__ == "__main__":
    unittest.main()
