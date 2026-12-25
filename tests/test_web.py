"""网页版接口测试：使用 Flask test_client 和 opencv 后端，不依赖模型文件。"""

import io
import unittest

import numpy as np

from watermark_remover import io_utils
from watermark_remover.web.app import create_app


class WebApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app(backend="opencv", auto_download=False)
        cls.client = cls.app.test_client()

    @staticmethod
    def _fake_png_bytes():
        img = np.full((120, 160, 3), 40, np.uint8)
        # 默认区域（右下角）内放一行亮色“字形块”模拟水印文字
        for x in range(118, 140, 8):
            img[106:112, x : x + 5] = 220
        return io_utils.encode_image_bytes(img, ".png")

    @staticmethod
    def _top_left_png_bytes():
        img = np.full((120, 160, 3), 40, np.uint8)
        # 左上角放一行亮色“字形块”模拟水印文字
        for x in range(8, 30, 8):
            img[8:14, x : x + 5] = 220
        return io_utils.encode_image_bytes(img, ".png")

    @staticmethod
    def _mask_png_bytes(shape=(120, 160), rect=(20, 30, 60, 50)):
        x0, y0, x1, y1 = rect
        mask = np.zeros(shape, np.uint8)
        mask[y0:y1, x0:x1] = 255
        return io_utils.encode_image_bytes(mask, ".png")

    def _post_image(self, **form_fields):
        data = {"image": (io.BytesIO(self._fake_png_bytes()), "test.png")}
        data.update(form_fields)
        return self.client.post("/api/remove", data=data, content_type="multipart/form-data")

    def test_index_page_served(self):
        resp = self.client.get("/")
        try:
            self.assertEqual(resp.status_code, 200)
            self.assertIn("去水印", resp.get_data(as_text=True))
        finally:
            resp.close()

    def test_remove_returns_png(self):
        resp = self._post_image()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "image/png")
        self.assertGreater(int(resp.headers["X-Mask-Pixels"]), 0)
        out = io_utils.decode_image_bytes(resp.get_data())
        self.assertEqual(out.shape, (120, 160, 3))

    def test_remove_jpeg_returns_jpeg(self):
        img = np.full((64, 64, 3), 60, np.uint8)
        data = {"image": (io.BytesIO(io_utils.encode_image_bytes(img, ".jpg")), "photo.jpg")}
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "image/jpeg")

    def test_remove_without_file_is_400(self):
        resp = self.client.post("/api/remove", data={}, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.get_json())

    def test_invalid_region_is_400(self):
        resp = self._post_image(region="abc")
        self.assertEqual(resp.status_code, 400)

    def test_remove_with_top_left_position(self):
        data = {
            "image": (io.BytesIO(self._top_left_png_bytes()), "test.png"),
            "position": "top-left",
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(int(resp.headers["X-Mask-Pixels"]), 0)

    def test_invalid_position_is_400(self):
        resp = self._post_image(position="diagonal")
        self.assertEqual(resp.status_code, 400)

    def test_region_takes_priority_over_position(self):
        data = {
            "image": (io.BytesIO(self._top_left_png_bytes()), "test.png"),
            "region": "0,0,40,20",
            "position": "bottom-right",
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(int(resp.headers["X-Mask-Pixels"]), 0)

    def test_remove_with_manual_mask(self):
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (io.BytesIO(self._mask_png_bytes()), "mask.png"),
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        # 提供 mask 时跳过自动检测，只修复掩码区域 (60-20)×(50-30)=800 像素
        self.assertEqual(resp.headers["X-Mask-Pixels"], str((60 - 20) * (50 - 30)))

    def test_empty_mask_is_400(self):
        empty = np.zeros((120, 160), np.uint8)
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (io.BytesIO(io_utils.encode_image_bytes(empty, ".png")), "mask.png"),
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("掩码为空", resp.get_json()["error"])

    def test_mask_size_mismatch_is_400(self):
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (
                io.BytesIO(self._mask_png_bytes(shape=(60, 80), rect=(10, 10, 40, 30))),
                "mask.png",
            ),
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("掩码尺寸", resp.get_json()["error"])

    def test_invalid_mask_data_is_400(self):
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (io.BytesIO(b"not an image"), "mask.png"),
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)

    def test_mask_as_plain_form_field_is_400(self):
        # 传了 mask 但不是文件：不能静默回退为自动检测
        resp = self._post_image(mask="not-a-file")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("掩码", resp.get_json()["error"])

    def test_mask_with_empty_filename_is_400(self):
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (io.BytesIO(self._mask_png_bytes()), ""),
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("掩码", resp.get_json()["error"])

    def test_mask_with_empty_content_is_400(self):
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (io.BytesIO(b""), "mask.png"),
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)

    def test_mask_takes_priority_over_region_and_position(self):
        # 存在合法 mask 时忽略 region/position（不因非法自动检测参数报错）
        data = {
            "image": (io.BytesIO(self._fake_png_bytes()), "test.png"),
            "mask": (io.BytesIO(self._mask_png_bytes()), "mask.png"),
            "region": "invalid-region",
            "position": "diagonal",
        }
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["X-Mask-Pixels"], str((60 - 20) * (50 - 30)))

    def test_no_watermark_returns_zero_mask_pixels(self):
        # 自动检测未命中时返回原图且 X-Mask-Pixels 为 0（前端据此提示换位置/手动选区）
        img = np.full((120, 160, 3), 40, np.uint8)
        data = {"image": (io.BytesIO(io_utils.encode_image_bytes(img, ".png")), "blank.png")}
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["X-Mask-Pixels"], "0")

    def test_non_image_data_is_400(self):
        data = {"image": (io.BytesIO(b"not an image"), "fake.png")}
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
