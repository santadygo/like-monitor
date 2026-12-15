"""互动指标定义：分析层各模块共用同一套口径。"""
from __future__ import annotations

# 作品互动四指标（快照列名 / 展示名 / 序列键 / 图表色）。
VIDEO_METRICS = (
    {"key": "digg_delta", "column": "digg_count", "label": "点赞", "color": "#0da184"},
    {"key": "comment_delta", "column": "comment_count", "label": "评论", "color": "#2f6fe4"},
    {"key": "share_delta", "column": "share_count", "label": "分享", "color": "#c77f12"},
    {"key": "collect_delta", "column": "collect_count", "label": "收藏", "color": "#7c5cf0"},
)

FOLLOWER_METRIC = {
    "key": "follower_delta", "column": "follower_count", "label": "粉丝", "color": "#e2446c",
}

METRICS = VIDEO_METRICS + (FOLLOWER_METRIC,)

METRIC_COLUMNS = tuple(metric["column"] for metric in VIDEO_METRICS)
