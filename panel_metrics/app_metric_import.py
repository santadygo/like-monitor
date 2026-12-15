"""从抖音 App 粉丝页截图批量识别「30日互动粉丝」。

网页接口不返回该指标，所以只能由截图录入。这里把截图交给 mediakit-cli
的 image-ocr，再按版式把两个数字认出来：标签下方的数值块就是对应指标。
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

NUMBER_RE = re.compile(r"^([\d,]+(?:\.\d+)?)\s*(亿|万|w|W)?\+?$")
DATE_RE = re.compile(r"^(\d{1,2})-(\d{1,2})$")
UNITS = {None: 1, "万": 10_000, "w": 10_000, "W": 10_000, "亿": 100_000_000}
SUPPORTED = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic"}


def parse_number(text: str) -> int | None:
    """「278.9万」「123.4万」「1.7万」「2.3亿」→ 整数；不认识返回 None。"""
    value = str(text or "").strip().replace(" ", "")
    match = NUMBER_RE.match(value)
    if not match:
        return None
    number = match.group(1).replace(",", "")
    unit = match.group(2)
    try:
        return int(round(float(number) * UNITS[unit]))
    except (TypeError, ValueError):
        return None


def _is_label(content: str, label: str) -> bool:
    return label in content.replace(" ", "")


def _block_below(blocks: list[dict], label: dict) -> dict | None:
    """标签正下方那一块；粉丝页两栏版式里数值总是紧跟标签下沿。"""
    best = None
    for block in blocks:
        if block is label:
            continue
        dy = block["top_left_y"] - label["bottom_right_y"]
        if dy < -6 or dy > 120:
            continue
        dx = abs((block["top_left_x"] + block["bottom_right_x"])
                 - (label["top_left_x"] + label["bottom_right_x"])) / 2
        if dx > 180:
            continue
        if parse_number(block["content"]) is None:
            continue
        if best is None or abs(dy) < abs(best["top_left_y"] - label["bottom_right_y"]):
            best = block
    return best


def parse_ocr(blocks: list[dict]) -> dict:
    """从 OCR 文本块里取出昵称、粉丝指数、30日互动粉丝和图表日期。"""
    blocks = [block for block in blocks if block.get("content")]
    width = max((block.get("bottom_right_x") or 0) for block in blocks) or 1
    result: dict = {"nickname": "", "fans_index": None, "interactive_fans_30d": None,
                    "date": "", "labels": []}

    for block in blocks:
        text = block["content"].replace(" ", "")
        if _is_label(text, "30日互动粉丝") and "趋势" not in text and "小贴士" not in text:
            value = _block_below(blocks, block)
            if value is not None:
                result["labels"].append("30日互动粉丝")
                result["interactive_fans_30d"] = parse_number(value["content"])
                break

    for block in blocks:
        text = block["content"].replace(" ", "")
        if _is_label(text, "粉丝指数") and "是基于" not in text and "综合指标" not in text:
            value = _block_below(blocks, block)
            if value is not None and value is not block:
                result["fans_index"] = parse_number(value["content"])
                break

    # 昵称：标题栏一行，居中，排除时间、数字和栏目名。
    for block in blocks:
        text = block["content"].strip()
        center = (block["top_left_x"] + block["bottom_right_x"]) / 2
        if block["top_left_y"] > 460:
            continue
        if not (0.25 * width < center < 0.75 * width):
            continue
        if re.search(r"\d", text) or any(word in text for word in ("关注", "粉丝", "指数", "互")):
            continue
        if len(text) < 2:
            continue
        result["nickname"] = text
        break

    for block in blocks:
        match = DATE_RE.match(block["content"].strip())
        if match:
            result["date"] = block["content"].strip()
            break
    return result


def ocr_image(path: str | Path) -> dict:
    """调用 mediakit-cli 的 image-ocr，返回解析后的字段。"""
    completed = subprocess.run(
        ["mediakit-cli", "image", "image-ocr", "--image-url", str(path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if completed.returncode != 0:
        raise RuntimeError(f"OCR 失败：{(completed.stdout or completed.stderr).strip()[:300]}")
    payload = json.loads(completed.stdout)
    blocks = payload.get("ocr_result") or []
    if not blocks:
        raise RuntimeError("OCR 没有识别到文字")
    return parse_ocr(blocks)


def collect_images(directory: str | Path) -> list[Path]:
    directory = Path(directory)
    if not directory.is_dir():
        raise FileNotFoundError(f"目录不存在：{directory}")
    return sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in SUPPORTED
    )
