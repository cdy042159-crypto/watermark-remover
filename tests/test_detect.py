"""基础单元测试：掩码检测、掩码合并、OpenCV 回退修复。"""

import unittest

import cv2
import numpy as np

from watermark_remover import config, detect, inpaint, pipeline


def _draw_glyph_row(img, x0, y0, count, width, height, gap, color):
    """画一行等高的“字形块”，模拟横向排列的水印文字。"""
    x = x0
    for _ in range(count):
        img[y0 : y0 + height, x : x + width] = color
        x += width + gap
    return x


def _draw_stroke_glyph_row(img, x0, y0, count, width, height, gap, alpha):
    """用矩形边框 + 十字笔画模拟大字号半透明白色字形，返回 (混合图, 字形真值)。"""
    overlay = img.copy()
    thickness = max(2, min(width, height) // 8)
    color = (255, 255, 255)
    for i in range(count):
        x = x0 + i * (width + gap)
        cv2.rectangle(overlay, (x, y0), (x + width - 1, y0 + height - 1), color, thickness)
        cv2.line(overlay, (x + width // 2, y0 + 2), (x + width // 2, y0 + height - 3), color, thickness)
        cv2.line(overlay, (x + 2, y0 + height // 2), (x + width - 3, y0 + height // 2), color, thickness)
    truth = cv2.cvtColor(overlay, cv2.COLOR_BGR2GRAY) != cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blended = cv2.addWeighted(overlay, alpha, img, 1 - alpha, 0)
    return blended, truth


class DetectMaskTest(unittest.TestCase):
    def test_watermark_row_on_cloth_is_detected(self):
        img = np.full((300, 480, 3), 30, np.uint8)
        region = (240, 200, 480, 280)
        img[200:280, 240:480] = (40, 170, 190)  # 黄色布料底
        blocks = [
            (380, 250, 390, 262),
            (394, 250, 404, 262),
            (408, 250, 418, 262),
            (422, 250, 432, 262),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (200, 230, 240)  # 半透明白色字形

        mask = detect.detect_mask(img, region)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))
        self.assertEqual(int(mask[:200].sum()), 0, "区域外的像素不应被标记")
        self.assertEqual(int(mask[:, :240].sum()), 0, "区域外的像素不应被标记")

    def test_gray_outline_row_on_white_paper_is_detected(self):
        img = np.full((200, 300, 3), 20, np.uint8)
        region = (150, 100, 300, 160)
        img[100:160, 150:300] = (245, 245, 245)  # 白纸底
        blocks = [
            (210, 122, 218, 134),
            (222, 122, 230, 134),
            (234, 122, 242, 134),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (190, 190, 190)  # 灰色描边字形

        mask = detect.detect_mask(img, region)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))

    def test_dark_solid_text_on_light_background_is_detected(self):
        img = np.full((300, 480, 3), 200, np.uint8)
        region = detect.region_from_ratio(img.shape, config.DEFAULT_REGION_RATIO)
        blocks = [
            (380, 270, 390, 282),
            (394, 270, 404, 282),
            (408, 270, 418, 282),
            (422, 270, 432, 282),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (25, 25, 25)

        mask = detect.detect_mask(img, region)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))
        self.assertEqual(int(mask[:, :240].sum()), 0, "区域外的像素不应被标记")

    def test_colored_text_is_detected_by_chroma_difference(self):
        # 绿底红字：亮度接近，靠 Lab 色度差异检出
        img = np.full((300, 480, 3), (60, 150, 60), np.uint8)
        region = detect.region_from_ratio(img.shape, config.DEFAULT_REGION_RATIO)
        blocks = [
            (380, 270, 390, 282),
            (394, 270, 404, 282),
            (408, 270, 418, 282),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (40, 40, 210)

        mask = detect.detect_mask(img, region)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))

    def test_noisy_texture_is_not_marked(self):
        rng = np.random.default_rng(7)
        noise = rng.normal(0, 14, (300, 480)).astype(np.float32)
        base = np.full((300, 480), 120, np.float32)
        gray = cv2.GaussianBlur(base + noise, (0, 0), 0.9)
        img = cv2.merge([gray * 0.8, gray * 1.05, gray * 0.7]).clip(0, 255).astype(np.uint8)
        region = detect.region_from_ratio(img.shape, config.DEFAULT_REGION_RATIO)

        mask = detect.detect_mask(img, region)

        self.assertEqual(int(mask.sum()), 0, "细碎随机纹理不应被误检为水印文字")

    def test_wide_watermark_row_outside_narrow_band_is_detected(self):
        # 贴近图片边缘的宽水印：行首在旧版窄区域（右 14%）之外也必须被完整检测
        img = np.full((400, 500, 3), 40, np.uint8)
        blocks = [
            (390, 370, 400, 382),
            (404, 370, 414, 382),
            (418, 370, 428, 382),
            (432, 370, 442, 382),
            (446, 370, 456, 382),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (230, 230, 230)

        region = detect.region_from_ratio(img.shape, config.DEFAULT_REGION_RATIO)
        mask = detect.detect_mask(img, region)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))

    def test_scattered_highlights_are_not_marked(self):
        img = np.full((300, 480, 3), 60, np.uint8)
        region = (240, 200, 480, 280)
        img[200:280, 240:480] = (40, 170, 190)
        img[230:260, 290:430] = (220, 220, 220)  # 大片亮斑：长宽比/高度都不像字形
        for x0, y0 in ((300, 262), (360, 262), (420, 270)):
            img[y0 : y0 + 5, x0 : x0 + 5] = (230, 230, 230)  # 零散小亮点

        mask = detect.detect_mask(img, region)

        self.assertEqual(int(mask.sum()), 0, "非文本行的零散高光不应被误检为水印")

    def test_top_left_anchor_detects_top_left_watermark(self):
        img = np.full((300, 480, 3), 40, np.uint8)
        blocks = [
            (20, 20, 30, 32),
            (34, 20, 44, 32),
            (48, 20, 58, 32),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (230, 230, 230)

        region = detect.region_from_ratio(
            img.shape, config.POSITION_PRESETS[config.POSITION_TOP_LEFT]["ratio"]
        )
        mask = detect.detect_mask(img, region, anchor=config.ANCHOR_TOP_LEFT)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))
        default_mask = detect.detect_mask(img, region)
        self.assertEqual(int(default_mask.sum()), 0, "默认右下角锚定不应命中左上角区域")

    def test_bottom_left_anchor_detects_bottom_left_watermark(self):
        img = np.full((300, 480, 3), 40, np.uint8)
        blocks = [
            (20, 270, 30, 282),
            (34, 270, 44, 282),
            (48, 270, 58, 282),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (230, 230, 230)

        region = detect.region_from_ratio(
            img.shape, config.POSITION_PRESETS[config.POSITION_BOTTOM_LEFT]["ratio"]
        )
        mask = detect.detect_mask(img, region, anchor=config.ANCHOR_BOTTOM_LEFT)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))

    def test_top_right_anchor_detects_top_right_watermark(self):
        img = np.full((300, 480, 3), 40, np.uint8)
        blocks = [
            (420, 20, 430, 32),
            (434, 20, 444, 32),
            (448, 20, 458, 32),
        ]
        for x0, y0, x1, y1 in blocks:
            img[y0:y1, x0:x1] = (230, 230, 230)

        region = detect.region_from_ratio(
            img.shape, config.POSITION_PRESETS[config.POSITION_TOP_RIGHT]["ratio"]
        )
        mask = detect.detect_mask(img, region, anchor=config.ANCHOR_TOP_RIGHT)

        for x0, y0, x1, y1 in blocks:
            self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))

    def test_unknown_anchor_raises(self):
        img = np.full((60, 80, 3), 50, np.uint8)
        with self.assertRaises(ValueError):
            detect.detect_mask(img, (0, 0, 80, 60), anchor="center")

    def test_anywhere_scan_marks_rows_in_multiple_positions(self):
        img = np.full((300, 480, 3), 40, np.uint8)
        rows = [
            [(20, 20, 30, 32), (34, 20, 44, 32), (48, 20, 58, 32)],
            [(380, 260, 390, 272), (394, 260, 404, 272), (408, 260, 418, 272)],
        ]
        for row in rows:
            for x0, y0, x1, y1 in row:
                img[y0:y1, x0:x1] = (230, 230, 230)

        mask = detect.detect_mask(img, (0, 0, 480, 300), anchor=config.ANCHOR_ANY)

        for row in rows:
            for x0, y0, x1, y1 in row:
                self.assertTrue(np.all(mask[y0:y1, x0:x1] == 255))

    def test_anywhere_scan_returns_empty_mask_when_no_text(self):
        img = np.full((120, 160, 3), 50, np.uint8)
        mask = detect.detect_mask(img, (0, 0, 160, 120), anchor=config.ANCHOR_ANY)
        self.assertEqual(int(mask.sum()), 0)

    def test_region_from_ratio(self):
        region = detect.region_from_ratio((1000, 800, 3), (0.5, 0.5, 1.0, 1.0))
        self.assertEqual(region, (400, 500, 800, 1000))

    def test_clamp_region_rejects_invalid(self):
        with self.assertRaises(ValueError):
            detect.clamp_region((10, 10, 5, 20), (100, 100, 3))

    def test_large_compact_puttext_row_is_detected(self):
        # 大字号紧凑字距（审查复现）：局部背景易被字形污染，不能漏检整行
        img = np.full((720, 1280, 3), 30, np.uint8)
        font = cv2.FONT_HERSHEY_SIMPLEX
        text = "AI generated"
        overlay = img.copy()
        cv2.putText(overlay, text, (900, 680), font, 1.2, (255, 255, 255), 3)
        img = cv2.addWeighted(overlay, 0.35, img, 0.65, 0)
        truth = np.zeros((720, 1280), np.uint8)
        cv2.putText(truth, text, (900, 680), font, 1.2, 255, 3)
        truth_bool = truth > 0

        region = detect.region_from_ratio(img.shape, config.DEFAULT_REGION_RATIO)
        mask = detect.detect_mask(img, region)

        self.assertGreater(int(mask.sum()), 0, "大字号紧凑文本行不应被漏检")
        hit = int(((mask > 0) & truth_bool).sum())
        self.assertGreaterEqual(hit / int(truth_bool.sum()), 0.9)

    def test_large_glyph_row_on_noisy_background_does_not_spread(self):
        # 噪声背景上的大字号行：掩码应贴近文本行，不能沿行向连锁蔓延到区域边界
        h, w = 720, 1280
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        base = np.dstack([
            90 + 60 * xx / w,
            100 + 50 * yy / h,
            110 + 40 * (xx + yy) / (w + h),
        ])
        rng = np.random.default_rng(3)
        bg = (base + rng.normal(0, 6, (h, w, 3))).clip(0, 255).astype(np.uint8)
        img, truth = _draw_stroke_glyph_row(bg, 900, 650, 4, 26, 32, 8, 0.35)

        region = detect.region_from_ratio(img.shape, config.DEFAULT_REGION_RATIO)
        mask = detect.detect_mask(img, region)

        hit = int(((mask > 0) & truth).sum())
        self.assertGreaterEqual(hit / int(truth.sum()), 0.9)
        cols = np.where(mask.any(axis=0))[0]
        self.assertLess(
            int(cols.max() - cols.min()), 400,
            "噪声背景上的掩码不应沿行向蔓延到区域边界",
        )


class PipelineTest(unittest.TestCase):
    def test_add_rectangles_merges_into_mask(self):
        mask = np.zeros((100, 120), np.uint8)
        out = pipeline.add_rectangles(mask, [(10, 20, 30, 40)], (100, 120, 3))
        self.assertEqual(int(out[20:40, 10:30].min()), 255)
        self.assertEqual(int(out.sum()) // 255, 20 * 20)
        self.assertEqual(int(mask.sum()), 0, "原掩码不应被原地修改")

    def test_opencv_inpainter_only_touches_masked_area(self):
        img = np.full((80, 100, 3), 128, np.uint8)
        mask = np.zeros((80, 100), np.uint8)
        mask[30:40, 40:50] = 255

        out = inpaint.OpenCvInpainter().inpaint(img, mask)

        self.assertEqual(out.shape, img.shape)
        self.assertTrue(np.array_equal(out[mask == 0], img[mask == 0]))

    def test_empty_mask_returns_copy(self):
        img = np.full((60, 60, 3), 10, np.uint8)
        mask = np.zeros((60, 60), np.uint8)
        out = pipeline.remove_watermark(img, inpaint.OpenCvInpainter(), custom_mask=mask)
        self.assertTrue(np.array_equal(out[0], img))

    def test_remove_watermark_with_top_left_position(self):
        img = np.full((120, 160, 3), 40, np.uint8)
        for x in range(8, 30, 8):
            img[8:14, x : x + 5] = 220

        _, mask = pipeline.remove_watermark(
            img, inpaint.OpenCvInpainter(), position=config.POSITION_TOP_LEFT
        )

        self.assertGreater(int((mask > 0).sum()), 0)

    def test_region_takes_priority_over_position(self):
        img = np.full((120, 160, 3), 40, np.uint8)
        for x in (40, 48, 56):
            img[46:52, x : x + 5] = 220

        _, mask = pipeline.remove_watermark(
            img, inpaint.OpenCvInpainter(),
            region=(0, 0, 80, 60), position=config.POSITION_TOP_RIGHT,
        )

        self.assertGreater(int((mask > 0).sum()), 0)


if __name__ == "__main__":
    unittest.main()
