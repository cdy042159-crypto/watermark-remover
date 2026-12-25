"""处理流水线：读图 → 生成掩码 → 修复 → 输出。"""

import logging

import numpy as np

from . import config, detect

logger = logging.getLogger(__name__)


def add_rectangles(mask: np.ndarray, rects, shape) -> np.ndarray:
    """把若干矩形 (x0, y0, x1, y1) 并入掩码（整块视为需修复区域）。"""
    out = mask.copy()
    for rect in rects:
        x0, y0, x1, y1 = detect.clamp_region(rect, shape)
        out[y0:y1, x0:x1] = 255
    return out


def _resolve_search(shape, region, position):
    """确定搜索区域与锚定角落：自定义 region 优先，否则按位置预设。"""
    if region is not None:
        return region, config.ANCHOR_BOTTOM_RIGHT
    key = position or config.DEFAULT_POSITION
    if key not in config.POSITION_PRESETS:
        allowed = ", ".join(config.POSITION_PRESETS)
        raise ValueError(f"未知的水印位置: {key}（可选: {allowed}）")
    preset = config.POSITION_PRESETS[key]
    return detect.region_from_ratio(shape, preset["ratio"]), preset["anchor"]


def remove_watermark(
    image_bgr: np.ndarray,
    inpainter,
    region=None,
    custom_mask=None,
    rects=None,
    position=None,
):
    """执行水印去除，返回 (修复后的图片, 实际使用的掩码)。

    - custom_mask 为 None 时自动检测：region 指定时在 region 内按右下角锚定检测；
      否则按 position（config.POSITION_*，缺省右下角）取预设区域与锚定角落；
    - rects 中的矩形会额外并入掩码，用于兜底覆盖自动检测遗漏的区域。
    """
    if custom_mask is None:
        region, anchor = _resolve_search(image_bgr.shape, region, position)
        mask = detect.detect_mask(image_bgr, region, anchor=anchor)
    else:
        mask = custom_mask

    if rects:
        mask = add_rectangles(mask, rects, image_bgr.shape)
    if not np.any(mask):
        if custom_mask is not None:
            logger.warning("掩码为空：自定义掩码中没有需要修复的像素")
        else:
            logger.warning("掩码为空：区域 %s 内未检测到水印笔画", region)
        return image_bgr.copy(), mask

    logger.info("掩码面积: %d 像素，使用后端: %s", int((mask > 0).sum()), inpainter.name)
    return inpainter.inpaint(image_bgr, mask), mask
