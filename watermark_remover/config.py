"""集中管理可调参数，避免魔法数字散落在业务代码中。"""

from pathlib import Path

# ---- 水印位置预设 ----
POSITION_BOTTOM_RIGHT = "bottom-right"
POSITION_BOTTOM_LEFT = "bottom-left"
POSITION_TOP_RIGHT = "top-right"
POSITION_TOP_LEFT = "top-left"
POSITION_ANYWHERE = "anywhere"      # 全图扫描：不限定角落，修复所有候选文本行
DEFAULT_POSITION = POSITION_BOTTOM_RIGHT

# 锚定角落：在搜索区域内取最靠近该角落的候选文本行作为水印
ANCHOR_BOTTOM_RIGHT = "br"
ANCHOR_BOTTOM_LEFT = "bl"
ANCHOR_TOP_RIGHT = "tr"
ANCHOR_TOP_LEFT = "tl"
ANCHOR_ANY = "any"

# 位置名 -> 搜索区域比例 (x0,y0,x1,y1) + 锚定角落；四角区域均为 60% 宽 × 25% 高
POSITION_PRESETS = {
    POSITION_BOTTOM_RIGHT: {"ratio": (0.40, 0.75, 1.0, 1.0), "anchor": ANCHOR_BOTTOM_RIGHT},
    POSITION_BOTTOM_LEFT: {"ratio": (0.0, 0.75, 0.60, 1.0), "anchor": ANCHOR_BOTTOM_LEFT},
    POSITION_TOP_RIGHT: {"ratio": (0.40, 0.0, 1.0, 0.25), "anchor": ANCHOR_TOP_RIGHT},
    POSITION_TOP_LEFT: {"ratio": (0.0, 0.0, 0.60, 0.25), "anchor": ANCHOR_TOP_LEFT},
    POSITION_ANYWHERE: {"ratio": (0.0, 0.0, 1.0, 1.0), "anchor": ANCHOR_ANY},
}

# ---- 水印检测参数 ----
# 默认搜索区域（右下角 60% 宽 × 25% 高）：先放宽，再靠文本行结构定位真正的水印，
# 避免固定窄区域截断水印
DEFAULT_REGION_RATIO = POSITION_PRESETS[DEFAULT_POSITION]["ratio"]
MEDIAN_BG_KERNEL = 21        # 局部背景估计的中值滤波窗口（奇数）
BRIGHT_SEED_DIFF = 18        # 亮色笔画种子阈值：灰度 - 局部背景
BRIGHT_WEAK_DIFF = 8         # 亮色笔画弱阈值：仅保留与种子连通的像素
OUTLINE_ABS_DIFF = 9         # 亮底灰色描边：与局部背景的绝对差阈值
OUTLINE_MAX_SAT = 60         # 描边判定：低饱和度上限（HSV 的 S）
OUTLINE_MIN_GRAY = 150       # 描边判定：高亮度下限（灰度值）
OUTLINE_MIN_LOCAL_GRAY = 200  # 描边判定：局部背景亮度下限（仅白纸等亮底才启用）
COMPONENT_CONNECTIVITY = 8   # 连通块分析的邻域连通性

# 字形连通块过滤（高度相对图片短边，长宽比/填充率相对自身高度）
GLYPH_HEIGHT_MIN_RATIO = 0.015  # 字形高度下限：图片短边的 1.5%
GLYPH_HEIGHT_MAX_RATIO = 0.065  # 字形高度上限：图片短边的 6.5%
GLYPH_MAX_ASPECT = 1.6          # 字形块宽/高上限（过滤长条状背景噪声）
GLYPH_MIN_FILL = 0.08           # 字形块面积 / (高×高) 下限（过滤稀疏碎点）

# 同一行字块聚合条件
ROW_MAX_HEIGHT_RATIO = 1.6    # 同行字块高度比上限
ROW_CENTER_TOLERANCE = 0.28   # 同行字块垂直中心偏差 / 较矮字块高度
ROW_MAX_GAP_RATIO = 1.0       # 同行字块最大水平间隙 / 较矮字块高度
LINE_MIN_GLYPHS = 2           # 一行至少包含的字块数
LINE_MIN_ASPECT = 1.5         # 文本行宽/高下限（文字横向排列）
LINE_MAX_HEIGHT_SPREAD = 1.6  # 文本行总高 / 字块高度中位数 上限

# 文本行位置与行向扩展
ANCHOR_CORNER_MARGIN = 0.45     # 候选行距锚定角落两条边的最大距离（占区域宽/高）
EXTEND_LEFT_GAP_RATIO = 0.8     # 向左扩展：最大水平间隙 / 行高
EXTEND_LEFT_H_MIN_RATIO = 0.5   # 向左扩展：相邻块高度下限 / 行高
EXTEND_LEFT_H_MAX_RATIO = 1.2   # 向左扩展：相邻块高度上限 / 行高
EXTEND_RIGHT_GAP_RATIO = 1.2    # 向右扩展：最大水平间隙 / 行高（允许拼接小碎片）
EXTEND_RIGHT_H_MAX_RATIO = 1.5  # 向右扩展：相邻块高度上限 / 行高
BAND_PAD_RATIO = 0.12         # 文本行上下扩展留白 / 行高
BAND_MIN_PAD = 2              # 文本行上下扩展留白最小值（像素）
MASK_DILATE_KERNEL = 13      # 掩码膨胀椭圆核尺寸（盖住笔画抗锯齿边缘，避免残留）
MASK_CLOSE_KERNEL = 9        # 掩码闭运算椭圆核尺寸

# ---- LaMa 修复模型参数 ----
LAMA_INPUT_SIZE = 512        # ONNX 模型固定输入边长
LAMA_IMAGE_INPUT = "image"   # 模型图像输入名
LAMA_MASK_INPUT = "mask"     # 模型掩码输入名
MODEL_FILENAME = "lama_fp32.onnx"
DEFAULT_MODEL_DIR = Path.home() / ".cache" / "watermark_remover"
DEFAULT_MODEL_URLS = (
    "https://hf-mirror.com/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx",
    "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx",
)
DOWNLOAD_CHUNK_SIZE = 1024 * 1024  # 1MB
DOWNLOAD_TIMEOUT_SECONDS = 60
DOWNLOAD_LOG_STEP_PERCENT = 10

# ---- OpenCV 传统修复回退参数 ----
OPENCV_INPAINT_RADIUS = 5

# ---- 输出参数 ----
DEFAULT_JPEG_QUALITY = 95
OUTPUT_SUFFIX = "_no_watermark"
MASK_SUFFIX = "_mask"
