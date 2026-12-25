"""掩码修复后端：LaMa ONNX 模型（主选）与 OpenCV Telea（回退）。"""

import logging

import cv2
import numpy as np

from . import config, model_store

logger = logging.getLogger(__name__)

BACKEND_AUTO = "auto"
BACKEND_LAMA = "lama"
BACKEND_OPENCV = "opencv"
_MODEL_OUTPUT_MAX_FLOAT = 1.5  # 输出若为 0~1 浮点则需乘 255


class OpenCvInpainter:
    """基于 OpenCV Telea 算法的传统修复，速度快但纹理效果一般。"""

    name = BACKEND_OPENCV

    def inpaint(self, image_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
        if not np.any(mask):
            return image_bgr.copy()
        return cv2.inpaint(
            image_bgr, mask, config.OPENCV_INPAINT_RADIUS, cv2.INPAINT_TELEA
        )


def _axis_windows(b0: int, b1: int, limit: int):
    """计算覆盖 [b0, b1) 区间、长度为 LAMA_INPUT_SIZE 的窗口起点。"""
    size = config.LAMA_INPUT_SIZE
    if b1 - b0 <= size:
        center = (b0 + b1 - size) // 2
        return [max(0, min(center, limit - size))]
    starts = []
    pos = b0
    while True:
        clamped = min(pos, limit - size)
        if not starts or starts[-1] != clamped:
            starts.append(clamped)
        if clamped + size >= b1:
            break
        pos += size
    return starts


def _pad_to_min_size(image, mask, size):
    """图片不足 size 时用反射填充，避免模型输入尺寸不合法。"""
    h, w = image.shape[:2]
    pad_bottom = max(0, size - h)
    pad_right = max(0, size - w)
    if pad_bottom == 0 and pad_right == 0:
        return image, mask, False
    padded_img = cv2.copyMakeBorder(image, 0, pad_bottom, 0, pad_right, cv2.BORDER_REFLECT_101)
    padded_mask = cv2.copyMakeBorder(mask, 0, pad_bottom, 0, pad_right, cv2.BORDER_REFLECT_101)
    padded_mask[h:, :] = 0
    padded_mask[:, w:] = 0
    return padded_img, padded_mask, True


class OnnxLamaInpainter:
    """LaMa ONNX 推理后端：按 512x512 窗口裁切推理，仅回填掩码内像素。"""

    name = BACKEND_LAMA

    def __init__(self, model_path):
        import onnxruntime as ort

        self._session = ort.InferenceSession(
            str(model_path), providers=["CPUExecutionProvider"]
        )
        logger.info("已加载 LaMa 模型: %s", model_path)

    def inpaint(self, image_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
        if not np.any(mask):
            return image_bgr.copy()
        work_img, work_mask, padded = _pad_to_min_size(
            image_bgr, mask, config.LAMA_INPUT_SIZE
        )
        ys, xs = np.nonzero(work_mask)
        h, w = work_img.shape[:2]
        out = work_img.copy()
        for y0 in _axis_windows(int(ys.min()), int(ys.max()) + 1, h):
            for x0 in _axis_windows(int(xs.min()), int(xs.max()) + 1, w):
                self._inpaint_window(out, work_img, work_mask, x0, y0)
        if padded:
            out = out[: image_bgr.shape[0], : image_bgr.shape[1]]
        return out

    def _inpaint_window(self, out, image, mask, x0: int, y0: int) -> None:
        size = config.LAMA_INPUT_SIZE
        win_img = image[y0 : y0 + size, x0 : x0 + size]
        win_mask = mask[y0 : y0 + size, x0 : x0 + size]
        if not np.any(win_mask):
            return
        rgb = cv2.cvtColor(win_img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        feeds = {
            config.LAMA_IMAGE_INPUT: rgb.transpose(2, 0, 1)[None, ...],
            config.LAMA_MASK_INPUT: (win_mask > 0).astype(np.float32)[None, None, ...],
        }
        pred = self._session.run(None, feeds)[0][0].transpose(1, 2, 0)
        if float(pred.max()) <= _MODEL_OUTPUT_MAX_FLOAT:
            pred = pred * 255.0
        pred_bgr = cv2.cvtColor(np.clip(pred, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
        hole = win_mask > 0
        region = out[y0 : y0 + size, x0 : x0 + size]
        region[hole] = pred_bgr[hole]


def _lama_available() -> bool:
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        logger.warning("未安装 onnxruntime，无法使用 LaMa 后端")
        return False
    return True


def create_inpainter(backend: str = BACKEND_AUTO, model_path=None, auto_download: bool = True):
    """根据后端选项创建修复器；auto 模式优先 LaMa，不可用时回退 OpenCV。"""
    if backend == BACKEND_OPENCV:
        return OpenCvInpainter()
    if backend == BACKEND_LAMA:
        resolved = model_store.ensure_model(model_path, auto_download)
        return OnnxLamaInpainter(resolved)
    if backend != BACKEND_AUTO:
        raise ValueError(f"未知的后端类型: {backend}")

    has_ort = _lama_available()
    candidate = model_store.default_model_path() if model_path is None else model_path
    if has_ort:
        try:
            resolved = model_store.ensure_model(candidate, auto_download)
            return OnnxLamaInpainter(resolved)
        except Exception as exc:  # 模型缺失/下载失败时回退
            logger.warning("LaMa 后端不可用（%s），回退到 OpenCV 修复", exc)
    return OpenCvInpainter()
