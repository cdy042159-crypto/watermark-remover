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

    def test_non_image_data_is_400(self):
        data = {"image": (io.BytesIO(b"not an image"), "fake.png")}
        resp = self.client.post("/api/remove", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
