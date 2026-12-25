"""水印掩码自动检测：先收集笔画候选，再按“文本行”结构定位整行水印。"""

import logging

import cv2
import numpy as np

from . import config

logger = logging.getLogger(__name__)

_REGION_LEN = 4
_ANCHORS = (
    config.ANCHOR_BOTTOM_RIGHT,
    config.ANCHOR_BOTTOM_LEFT,
    config.ANCHOR_TOP_RIGHT,
    config.ANCHOR_TOP_LEFT,
    config.ANCHOR_ANY,
)


def region_from_ratio(shape, ratio):
    """按整图宽高比例换算像素区域 (x0, y0, x1, y1)。"""
    if len(ratio) != _REGION_LEN:
        raise ValueError(f"region 比例需要 4 个数字，实际: {ratio}")
    h, w = shape[:2]
    x0, y0, x1, y1 = ratio
    return (int(round(x0 * w)), int(round(y0 * h)), int(round(x1 * w)), int(round(y1 * h)))


def clamp_region(region, shape):
    """把像素区域裁剪到图片范围内并做合法性校验。"""
    h, w = shape[:2]
    x0, y0, x1, y1 = (int(v) for v in region)
    x0, x1 = max(0, min(x0, w)), max(0, min(x1, w))
    y0, y1 = max(0, min(y0, h)), max(0, min(y1, h))
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"无效区域 {region}，图片尺寸为 {w}x{h}")
    return (x0, y0, x1, y1)


def parse_region_text(text):
    """解析命令行里的 'x0,y0,x1,y1' 文本为整数四元组。"""
    parts = [p.strip() for p in str(text).split(",")]
    if len(parts) != _REGION_LEN:
        raise ValueError(f"区域格式应为 x0,y0,x1,y1，实际: {text}")
    return tuple(int(round(float(p))) for p in parts)


def _validate_anchor(anchor):
    """校验锚定角落取值，避免未知值静默按某个角落处理。"""
    if anchor not in _ANCHORS:
        allowed = ", ".join(_ANCHORS)
        raise ValueError(f"未知的锚定角落: {anchor}（可选: {allowed}）")


def _ellipse_kernel(size):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _hysteresis(seed, weak):
    """双阈值滞后掩码：只保留与强种子连通的弱像素。"""
    _, labels = cv2.connectedComponents(
        weak.astype(np.uint8), connectivity=config.COMPONENT_CONNECTIVITY
    )
    keep = np.unique(labels[seed])
    keep = keep[keep > 0]
    return np.isin(labels, keep).astype(np.uint8)


def _stroke_candidates(image_bgr: np.ndarray, region) -> np.ndarray:
    """在 region 内提取水印笔画候选，返回 0/1 掩码。

    两类笔画：
    1. 深色底（布料等）上的亮色笔画：与局部中值背景的正向差值 + 滞后阈值；
    2. 亮底（白纸等）上的灰色描边：与局部背景的绝对差 + 低饱和 + 高亮度，
       且仅当局部背景本身是亮色时才启用，避免误伤布料高光。
    """
    x0, y0, x1, y1 = clamp_region(region, image_bgr.shape)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    gray_f = gray.astype(np.float32)
    bg = cv2.medianBlur(gray, config.MEDIAN_BG_KERNEL).astype(np.float32)
    diff = gray_f - bg
    sat = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)[:, :, 1].astype(np.float32)

    band = np.zeros(gray.shape, bool)
    band[y0:y1, x0:x1] = True
    bright = _hysteresis(
        (diff > config.BRIGHT_SEED_DIFF) & band,
        (diff > config.BRIGHT_WEAK_DIFF) & band,
    )
    outline = (
        (np.abs(diff) > config.OUTLINE_ABS_DIFF)
        & (sat < config.OUTLINE_MAX_SAT)
        & (gray_f > config.OUTLINE_MIN_GRAY)
        & (bg > config.OUTLINE_MIN_LOCAL_GRAY)
        & band
    ).astype(np.uint8)
    return np.maximum(bright, outline)


def _components(raw):
    """返回 raw 中全部连通块的 (x, y, w, h, area) 列表。"""
    n, _, stats, _ = cv2.connectedComponentsWithStats(
        raw, connectivity=config.COMPONENT_CONNECTIVITY
    )
    return [tuple(int(v) for v in stats[i]) for i in range(1, n)]


def _glyph_blocks(comps, shape):
    """筛出尺寸、长宽比、填充率像单个字符的连通块。"""
    short_side = min(shape[:2])
    h_min = config.GLYPH_HEIGHT_MIN_RATIO * short_side
    h_max = config.GLYPH_HEIGHT_MAX_RATIO * short_side
    blocks = []
    for x, y, w, h, area in comps:
        if not h_min <= h <= h_max:
            continue
        if w > config.GLYPH_MAX_ASPECT * h:
            continue
        if area < config.GLYPH_MIN_FILL * h * h:
            continue
        blocks.append((x, y, w, h, area))
    return blocks


def _center_y(comp):
    return comp[1] + comp[3] / 2.0


def _h_gap(a, b):
    return max(b[0] - (a[0] + a[2]), a[0] - (b[0] + b[2]), 0)


def _same_row(a, b):
    """两个字块是否属于同一文本行：高度相近、垂直居中对齐、水平间距小。"""
    min_h = min(a[3], b[3])
    if max(a[3], b[3]) > config.ROW_MAX_HEIGHT_RATIO * min_h:
        return False
    if abs(_center_y(a) - _center_y(b)) > config.ROW_CENTER_TOLERANCE * min_h:
        return False
    return _h_gap(a, b) <= config.ROW_MAX_GAP_RATIO * min_h


def _union_find(parent, i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def _line_bbox(members):
    x0 = min(c[0] for c in members)
    y0 = min(c[1] for c in members)
    x1 = max(c[0] + c[2] for c in members)
    y1 = max(c[1] + c[3] for c in members)
    return x0, y0, x1, y1


def _make_line(members):
    """把同一行的字块汇总成候选文本行；不像文本行时返回 None。"""
    if len(members) < config.LINE_MIN_GLYPHS:
        return None
    x0, y0, x1, y1 = _line_bbox(members)
    w, h = x1 - x0, y1 - y0
    heights = sorted(c[3] for c in members)
    median_h = heights[len(heights) // 2]
    if w < config.LINE_MIN_ASPECT * h:
        return None
    if h > config.LINE_MAX_HEIGHT_SPREAD * median_h:
        return None
    return {"x": x0, "y": y0, "w": w, "h": h, "count": len(members)}


def _row_lines(blocks):
    """把字形块按“同行关系”聚类，返回候选文本行列表。"""
    parent = list(range(len(blocks)))
    for i in range(len(blocks)):
        for j in range(i + 1, len(blocks)):
            if _same_row(blocks[i], blocks[j]):
                root_i = _union_find(parent, i)
                root_j = _union_find(parent, j)
                if root_i != root_j:
                    parent[root_j] = root_i
    groups = {}
    for i, block in enumerate(blocks):
        groups.setdefault(_union_find(parent, i), []).append(block)
    lines = []
    for members in groups.values():
        line = _make_line(members)
        if line is not None:
            lines.append(line)
    return lines


def _edge_distances(line, region):
    """候选行到搜索区域四条边（左、上、右、下）的距离。"""
    rx0, ry0, rx1, ry1 = region
    return (
        line["x"] - rx0,
        line["y"] - ry0,
        rx1 - (line["x"] + line["w"]),
        ry1 - (line["y"] + line["h"]),
    )


def _corner_distance(line, region, anchor):
    """候选文本行到锚定角落的距离（越小越靠近角落）。"""
    left, top, right, bottom = _edge_distances(line, region)
    if anchor == config.ANCHOR_BOTTOM_RIGHT:
        return right + bottom
    if anchor == config.ANCHOR_BOTTOM_LEFT:
        return left + bottom
    if anchor == config.ANCHOR_TOP_RIGHT:
        return right + top
    if anchor == config.ANCHOR_TOP_LEFT:
        return left + top
    raise ValueError(f"未知的锚定角落: {anchor}")


def _near_corner(line, region, anchor):
    """候选行是否位于搜索区域的锚定角落附近；全图扫描（any）不过滤。"""
    if anchor == config.ANCHOR_ANY:
        return True
    _validate_anchor(anchor)
    left, top, right, bottom = _edge_distances(line, region)
    rx0, ry0, rx1, ry1 = region
    h_margin = config.ANCHOR_CORNER_MARGIN * (rx1 - rx0)
    v_margin = config.ANCHOR_CORNER_MARGIN * (ry1 - ry0)
    if anchor in (config.ANCHOR_BOTTOM_RIGHT, config.ANCHOR_TOP_RIGHT):
        ok_h = right <= h_margin
    else:
        ok_h = left <= h_margin
    if anchor in (config.ANCHOR_BOTTOM_RIGHT, config.ANCHOR_BOTTOM_LEFT):
        ok_v = bottom <= v_margin
    else:
        ok_v = top <= v_margin
    return ok_h and ok_v


def _extend_line(line, comps):
    """沿文本行向两侧拼接同一行里未被聚类的碎片。

    - 向右：允许拼接小碎片（亮底上只剩描边的字符往往被切成细碎小块）；
    - 向左：只拼接高度接近字形的块，避免从行首向背景纹理里蔓延。
    """
    x0, y0 = line["x"], line["y"]
    x1, y1 = x0 + line["w"], y0 + line["h"]
    line_h = y1 - y0
    changed = True
    while changed:
        changed = False
        for cx, cy, cw, ch, _ in comps:
            center = cy + ch / 2.0
            if not y0 <= center <= y1:
                continue
            if cx + cw < x0 and x0 - (cx + cw) <= config.EXTEND_LEFT_GAP_RATIO * line_h:
                in_height = config.EXTEND_LEFT_H_MIN_RATIO * line_h <= ch <= config.EXTEND_LEFT_H_MAX_RATIO * line_h
                if in_height:
                    x0, changed = cx, True
            elif cx > x1 and cx - x1 <= config.EXTEND_RIGHT_GAP_RATIO * line_h:
                if ch <= config.EXTEND_RIGHT_H_MAX_RATIO * line_h:
                    x1, changed = cx + cw, True
    return x0, y0, x1, y1


def _line_mask(raw, line, comps, shape):
    """只在文本行附近的 ROI 上生成掩码，膨胀/闭运算盖住抗锯齿边缘后贴回整图。"""
    x0, y0, x1, y1 = _extend_line(line, comps)
    line_h = y1 - y0
    pad = max(config.BAND_MIN_PAD, int(round(config.BAND_PAD_RATIO * line_h)))
    bx0, by0 = max(0, x0), max(0, y0 - pad)
    bx1, by1 = min(shape[1], x1), min(shape[0], y1 + pad)
    if bx1 <= bx0 or by1 <= by0:
        return np.zeros(shape[:2], np.uint8)
    dilate_radius = config.MASK_DILATE_KERNEL // 2
    close_radius = config.MASK_CLOSE_KERNEL // 2
    # 膨胀 + 闭运算最多外扩 dilate_radius + close_radius，
    # 再多留一圈 close_radius 零像素，使 ROI 内的腐蚀边界与整图运算一致
    margin = dilate_radius + 2 * close_radius
    rx0, ry0 = max(0, bx0 - margin), max(0, by0 - margin)
    rx1, ry1 = min(shape[1], bx1 + margin), min(shape[0], by1 + margin)
    roi = np.zeros((ry1 - ry0, rx1 - rx0), np.uint8)
    roi[by0 - ry0 : by1 - ry0, bx0 - rx0 : bx1 - rx0] = raw[by0:by1, bx0:bx1] * 255
    roi = cv2.dilate(roi, _ellipse_kernel(config.MASK_DILATE_KERNEL))
    roi = cv2.morphologyEx(roi, cv2.MORPH_CLOSE, _ellipse_kernel(config.MASK_CLOSE_KERNEL))
    mask = np.zeros(shape[:2], np.uint8)
    mask[ry0:ry1, rx0:rx1] = roi
    return mask


def _scan_any_mask(raw, lines, comps, shape):
    """全图扫描模式：所有候选文本行都修复。"""
    mask = np.zeros(shape[:2], np.uint8)
    for line in lines:
        mask = np.maximum(mask, _line_mask(raw, line, comps, shape))
    logger.info(
        "全图扫描命中 %d 条候选文本行，掩码面积 %d 像素",
        len(lines), int((mask > 0).sum()),
    )
    return mask


def detect_mask(image_bgr: np.ndarray, region, anchor=config.ANCHOR_BOTTOM_RIGHT) -> np.ndarray:
    """在 region 内检测半透明白色水印文字，返回 uint8 掩码（255=需修复）。

    步骤：
    1. 在搜索区域内提取亮色笔画 / 亮底描边候选；
    2. 按字形尺寸、长宽比、填充率筛出像单个字符的连通块；
    3. 把高度相近、垂直居中对齐、间距小的字块聚成候选文本行；
    4. 按 anchor 筛选候选行：
       - 角落模式（br/bl/tr/tl）：取最靠近该角落的一行作为水印，沿行拼接相邻碎片；
       - 全图扫描（any）：不过滤位置，所有候选文本行都修复；
    5. 只保留选中行范围内的候选笔画，膨胀 + 闭运算生成最终掩码。
    """
    region = clamp_region(region, image_bgr.shape)
    _validate_anchor(anchor)
    raw = _stroke_candidates(image_bgr, region)
    comps = _components(raw)
    blocks = _glyph_blocks(comps, image_bgr.shape)
    lines = [line for line in _row_lines(blocks) if _near_corner(line, region, anchor)]
    if not lines:
        logger.info("未在区域 %s 内找到成行的水印文字", region)
        return np.zeros(image_bgr.shape[:2], np.uint8)
    if anchor == config.ANCHOR_ANY:
        return _scan_any_mask(raw, lines, comps, image_bgr.shape)
    best = min(lines, key=lambda line: _corner_distance(line, region, anchor))
    logger.info(
        "定位到水印文本行: x=%d y=%d w=%d h=%d（%d 个字块）",
        best["x"], best["y"], best["w"], best["h"], best["count"],
    )
    return _line_mask(raw, best, comps, image_bgr.shape)
