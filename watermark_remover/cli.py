"""命令行入口：watermark-remover / python -m watermark_remover。"""

import argparse
import logging
import sys
from pathlib import Path

from . import __version__, config, detect, inpaint, io_utils, pipeline

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="watermark-remover",
        description="自动检测并去除图片中的文字水印（支持半透明白、描边、深色、彩色文字；默认右下角，可选位置或全图扫描）。",
    )
    parser.add_argument("inputs", nargs="+", help="输入图片路径，支持多张")
    parser.add_argument(
        "-o", "--output",
        help="输出文件（单张输入）或输出目录（多张输入）；缺省为 <原名>_no_watermark.<后缀>",
    )
    parser.add_argument("--region", help="检测区域像素坐标 x0,y0,x1,y1")
    parser.add_argument("--region-ratio", help="检测区域比例坐标 x0,y0,x1,y1（取值 0~1）")
    parser.add_argument(
        "--position",
        choices=list(config.POSITION_PRESETS),
        default=config.DEFAULT_POSITION,
        help="水印位置预设：四角之一，或 anywhere 全图扫描（水印在任意位置）；"
             "与 --region/--region-ratio 同时指定时以自定义区域为准",
    )
    parser.add_argument("--mask", help="自定义掩码图片（白色=需要修复），指定后跳过自动检测")
    parser.add_argument(
        "--rect", action="append", default=[],
        help="额外并入掩码的矩形 x0,y0,x1,y1，可重复指定，用于兜底覆盖自动检测遗漏",
    )
    parser.add_argument(
        "--backend", choices=[inpaint.BACKEND_AUTO, inpaint.BACKEND_LAMA, inpaint.BACKEND_OPENCV],
        default=inpaint.BACKEND_AUTO, help="修复后端，默认 auto（优先 LaMa，失败回退 OpenCV）",
    )
    parser.add_argument("--model", help="本地 LaMa ONNX 模型路径，缺省自动下载到缓存目录")
    parser.add_argument("--no-download", action="store_true", help="禁止自动下载模型")
    parser.add_argument(
        "--quality", type=int, default=config.DEFAULT_JPEG_QUALITY,
        help=f"JPEG 输出质量 1-100，默认 {config.DEFAULT_JPEG_QUALITY}",
    )
    parser.add_argument("--save-mask", help="保存检测到的掩码 PNG 路径（仅单张输入时生效）")
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _resolve_region(args, shape):
    """命令行 --region / --region-ratio 只允许二选一。"""
    if args.region and args.region_ratio:
        raise ValueError("--region 与 --region-ratio 只能指定一个")
    if args.region:
        return detect.parse_region_text(args.region)
    if args.region_ratio:
        ratio = [float(v) for v in args.region_ratio.split(",")]
        return detect.region_from_ratio(shape, ratio)
    return None


def _resolve_output(input_path: Path, output_arg, multi: bool) -> Path:
    """根据输入路径与 -o 参数推导单张图片的输出路径。"""
    default_name = f"{input_path.stem}{config.OUTPUT_SUFFIX}{input_path.suffix}"
    if output_arg is None:
        return input_path.with_name(default_name)
    out = Path(output_arg)
    is_dir = multi or out.is_dir() or str(output_arg).endswith(("/", "\\"))
    return out / default_name if is_dir else out


def _resolve_mask_path(input_path: Path, save_mask_arg, multi: bool) -> Path:
    if save_mask_arg is None:
        return None
    if multi:
        return Path(save_mask_arg) / f"{input_path.stem}{config.MASK_SUFFIX}.png"
    return Path(save_mask_arg)


def _process_one(input_path, args, inpainter, custom_mask) -> int:
    image = io_utils.read_image_bgr(input_path)
    if custom_mask is not None and custom_mask.shape != image.shape[:2]:
        logger.error(
            "掩码尺寸 %s 与图片 %s 尺寸 %s 不一致",
            custom_mask.shape, input_path, image.shape[:2],
        )
        return 1

    region = _resolve_region(args, image.shape)
    rects = [detect.parse_region_text(t) for t in args.rect]
    result, mask = pipeline.remove_watermark(
        image, inpainter, region=region, custom_mask=custom_mask, rects=rects,
        position=args.position,
    )
    multi = len(args.inputs) > 1
    output_path = _resolve_output(Path(input_path), args.output, multi)
    io_utils.write_image(output_path, result, jpeg_quality=args.quality)

    mask_path = _resolve_mask_path(Path(input_path), args.save_mask, multi)
    if mask_path is not None:
        io_utils.write_mask(mask_path, mask)
        logger.info("掩码已保存: %s", mask_path)
    logger.info("处理完成: %s -> %s", input_path, output_path)
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    if args.mask and args.save_mask:
        logger.error("--mask 与 --save-mask 不能同时使用")
        return 2
    if len(args.inputs) > 1 and args.save_mask:
        logger.info("多张输入时，掩码将保存到目录: %s", args.save_mask)

    try:
        inpainter = inpaint.create_inpainter(
            backend=args.backend, model_path=args.model, auto_download=not args.no_download,
        )
        custom_mask = io_utils.read_mask_gray(args.mask) if args.mask else None
    except Exception as exc:
        logger.error("初始化失败: %s", exc)
        return 1

    exit_code = 0
    for input_path in args.inputs:
        try:
            exit_code |= _process_one(input_path, args, inpainter, custom_mask)
        except Exception as exc:
            logger.error("处理 %s 失败: %s", input_path, exc)
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
