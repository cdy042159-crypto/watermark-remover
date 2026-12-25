"""启动网页版服务：python -m watermark_remover.web。"""

import argparse
import logging
import sys
import threading
import webbrowser

from .. import __version__, inpaint
from .app import DEFAULT_HOST, DEFAULT_PORT, MAX_UPLOAD_MB, create_app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="watermark-remover-web",
        description="启动网页版去水印服务（浏览器上传图片，后端处理后返回）。",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"监听地址，默认 {DEFAULT_HOST}")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"监听端口，默认 {DEFAULT_PORT}")
    parser.add_argument(
        "--backend",
        choices=[inpaint.BACKEND_AUTO, inpaint.BACKEND_LAMA, inpaint.BACKEND_OPENCV],
        default=inpaint.BACKEND_AUTO,
        help="修复后端，默认 auto（优先 LaMa，失败回退 OpenCV）",
    )
    parser.add_argument("--model", help="本地 LaMa ONNX 模型路径，缺省自动下载到缓存目录")
    parser.add_argument("--no-download", action="store_true", help="禁止自动下载模型")
    parser.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    app = create_app(
        backend=args.backend,
        model_path=args.model,
        auto_download=not args.no_download,
    )
    url = f"http://{args.host}:{args.port}"
    logging.getLogger(__name__).info(
        "网页版已启动: %s （上传上限 %dMB，Ctrl+C 退出）", url, MAX_UPLOAD_MB
    )
    if not args.no_open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host=args.host, port=args.port, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
