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
MEDIAN_BG_KERNEL = 21        # 局部背景估计的中值滤波基础窗口（奇数，小图下限）
MEDIAN_BG_KERNEL_RATIO = 0.085  # 中值窗口随图片短边缩放，覆盖最大允许字高，避免大字号把背景估计污染成字形色
# 通用笔画阈值：像素与局部中值背景的 Lab 色差（0~255 尺度，L/2.55 与 a/b 偏移 128）
STROKE_SEED_DIFF = 14.0      # 强种子阈值：色差超过它的像素作为笔画种子
STROKE_WEAK_DIFF = 10.0      # 弱阈值：只保留与强种子连通的像素（滞后阈值，过低会让相邻字符粘连）
STROKE_ALIGN_WINDOW = 9      # 弱像素色差方向对齐检查的窗口（奇数）：排除与邻近种子反向的桥接像素
STROKE_COHERENCE_MIN = 0.35  # 连通块色差方向一致性下限 |mean(Δ)|/mean(|Δ|)，过滤自然明暗纹理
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
LINE_MAX_HEIGHT_SPREAD = 2.0  # 文本行总高 / 字块高度中位数 上限（兼容大小写混排的升部/降部）

# 文本行位置与行向扩展
ANCHOR_CORNER_MARGIN = 0.45     # 候选行距锚定角落两条边的最大距离（占区域宽/高）
EXTEND_LEFT_GAP_RATIO = 0.8     # 向左扩展：最大水平间隙 / 行高
EXTEND_LEFT_H_MIN_RATIO = 0.5   # 向左扩展：相邻块高度下限 / 行高
EXTEND_LEFT_H_MAX_RATIO = 1.2   # 向左扩展：相邻块高度上限 / 行高
EXTEND_RIGHT_GAP_RATIO = 1.2    # 向右扩展：最大水平间隙 / 行高（允许拼接小碎片）
EXTEND_RIGHT_H_MAX_RATIO = 1.5  # 向右扩展：相邻块高度上限 / 行高
EXTEND_MAX_DISTANCE_RATIO = 1.5  # 沿文本行向单侧拼接碎片的最大距离 / 行高（防止噪声背景连锁蔓延）
BAND_PAD_RATIO = 0.12         # 文本行上下扩展留白 / 行高
BAND_MIN_PAD = 2              # 文本行上下扩展留白最小值（像素）
MASK_DILATE_KERNEL = 13      # 掩码膨胀椭圆核尺寸（盖住笔画抗锯齿边缘，避免残留）
MASK_CLOSE_KERNEL = 9        # 掩码闭运算椭圆核尺寸
MASK_BINARY_THRESHOLD = 127  # 掩码/手动选区二值化阈值：灰度大于它视为需要修复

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
