"""Flask 应用：提供单页前端与 /api/remove 去水印接口。"""

import io
import logging
import threading
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory

from .. import config, detect, inpaint, io_utils, pipeline

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_MB = 30
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
_MIME_BY_SUFFIX = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class InpainterHolder:
    """线程安全的懒加载修复器：首次请求时才加载模型，避免启动阻塞。"""

    def __init__(self, backend: str, model_path, auto_download: bool):
        self._backend = backend
        self._model_path = model_path
        self._auto_download = auto_download
        self._inpainter = None
        self._lock = threading.Lock()

    def get(self):
        with self._lock:
            if self._inpainter is None:
                self._inpainter = inpaint.create_inpainter(
                    backend=self._backend,
                    model_path=self._model_path,
                    auto_download=self._auto_download,
                )
            return self._inpainter


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _output_format(filename: str):
    """PNG 输入保持 PNG（无损），其余统一输出 JPEG。"""
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".png":
        return ".png", _MIME_BY_SUFFIX[".png"]
    return ".jpg", _MIME_BY_SUFFIX[".jpg"]


def _parse_region(form):
    region_text = (form.get("region") or "").strip()
    if not region_text:
        return None
    return detect.parse_region_text(region_text)


def _parse_position(form):
    position = (form.get("position") or "").strip()
    if not position:
        return None
    if position not in config.POSITION_PRESETS:
        allowed = ", ".join(config.POSITION_PRESETS)
        raise ValueError(f"无效的水印位置: {position}（可选: {allowed}）")
    return position


def _remove_and_respond(uploaded, holder: InpainterHolder):
    """解析上传图片与区域参数，执行去水印并返回图片字节流。"""
    try:
        image = io_utils.decode_image_bytes(uploaded.read())
        region = _parse_region(request.form)
        position = _parse_position(request.form)
        inpainter = holder.get()
        result, mask = pipeline.remove_watermark(image, inpainter, region=region, position=position)
    except ValueError as exc:
        return _error(str(exc), 400)
    except Exception as exc:
        logger.exception("处理图片失败")
        return _error(f"处理失败: {exc}", 500)

    suffix, mime = _output_format(uploaded.filename)
    out_name = f"{Path(uploaded.filename).stem}{config.OUTPUT_SUFFIX}{suffix}"
    out_bytes = io_utils.encode_image_bytes(result, suffix, config.DEFAULT_JPEG_QUALITY)
    resp = send_file(io.BytesIO(out_bytes), mimetype=mime, download_name=out_name)
    resp.headers["X-Mask-Pixels"] = str(int((mask > 0).sum()))
    return resp


def create_app(backend: str = inpaint.BACKEND_AUTO, model_path=None, auto_download: bool = True) -> Flask:
    """创建 Flask 应用；测试时可传入 backend='opencv' 避免依赖模型。"""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
    if hasattr(app, "json"):
        app.json.ensure_ascii = False
    holder = InpainterHolder(backend, model_path, auto_download)

    @app.errorhandler(413)
    def _too_large(_err):
        return _error(f"图片过大，最大支持 {MAX_UPLOAD_MB}MB", 413)

    @app.get("/")
    def index():
        return send_from_directory(str(STATIC_DIR), "index.html")

    @app.post("/api/remove")
    def api_remove():
        uploaded = request.files.get("image")
        if uploaded is None or not uploaded.filename:
            return _error("缺少图片文件字段 image", 400)
        return _remove_and_respond(uploaded, holder)

    return app
