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


def remove_watermark(
    image_bgr: np.ndarray,
    inpainter,
    region=None,
    custom_mask=None,
    rects=None,
):
    """执行水印去除，返回 (修复后的图片, 实际使用的掩码)。

    - custom_mask 为 None 时，在 region（缺省用默认右下角区域）内自动检测笔画；
    - rects 中的矩形会额外并入掩码，用于兜底覆盖自动检测遗漏的区域。
    """
    if custom_mask is None:
        if region is None:
            region = detect.region_from_ratio(image_bgr.shape, config.DEFAULT_REGION_RATIO)
        mask = detect.detect_mask(image_bgr, region)
    else:
        mask = custom_mask

    if rects:
        mask = add_rectangles(mask, rects, image_bgr.shape)
    if not np.any(mask):
        logger.warning("掩码为空：区域 %s 内未检测到水印笔画", region)
        return image_bgr.copy(), mask

    logger.info("掩码面积: %d 像素，使用后端: %s", int((mask > 0).sum()), inpainter.name)
    return inpainter.inpaint(image_bgr, mask), mask
