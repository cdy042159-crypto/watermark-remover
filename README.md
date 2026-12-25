# watermark-remover
界面：
<img width="3840" height="1907" alt="image" src="https://github.com/user-attachments/assets/65ec73e2-d2e0-425d-89cd-84cd07ae3b06" />

自动检测并去除图片中文字水印（如「豆包AI生成」）的工具：不再局限于半透明白色，深色、彩色、实心或描边文字均可自动识别；默认聚焦右下角，也可选择其他角落或全图扫描，网页版还支持手动框选/涂抹选区作为任意水印的兜底，提供**命令行**和**网页版**两种用法。

核心思路：只在检测到水印笔画的像素上做局部修复，**其余像素与原图逐像素保持一致**，不重绘整张图片，不改变人物、构图与画质。

配套文档：[DEPLOY.md](DEPLOY.md)（从 0 部署与运维）、[ARCHITECTURE.md](ARCHITECTURE.md)（架构、算法流程与全部参数）、[DEVELOPMENT.md](DEVELOPMENT.md)（开发指南、测试与扩展约定）。

## 工作原理

1. **水印检测**（`detect.py`）——先收集笔画候选，再按「文本行」结构定位整行水印
   - **搜索区域**：默认取图片右下角 60% 宽 × 25% 高的大区域（`config.DEFAULT_REGION_RATIO`），避免水印偏大时被搜索区截断；也可按水印位置改用左下/右上/左上预设（各自取对应角落 60% 宽 × 25% 高），或 `anywhere` 全图扫描；
   - **笔画候选**：把搜索区域转 Lab 并用中值滤波估计局部背景（窗口随图片短边缩放，下限 `MEDIAN_BG_KERNEL`，避免大字号污染背景估计），逐像素计算与局部背景的色差距离（亮度 + 色度综合）后双阈值滞后连通（`STROKE_SEED_DIFF` / `STROKE_WEAK_DIFF`），弱像素需与邻近强种子色差同向（`STROKE_ALIGN_WINDOW`），提取相对局部背景产生偏移的笔画，因此深色、彩色、实心、半透明文字都能命中；同时保留亮底灰描边检测（绝对差 + 低饱和 + 高亮度）；只用搜索区域外扩中值半径的 ROI 参与计算，结果与整图像素一致；
   - **字形过滤**：按字号高度范围（相对图片短边）、长宽比、填充率筛出像单个字符的连通块，并校验色差方向一致性（`STROKE_COHERENCE_MIN`，文字笔画相对局部背景整体同向偏移）剔除自然明暗纹理与大块高光；
   - **成行聚类**：高度相近、垂直居中对齐、水平间距小的字块聚成候选文本行（至少 2 个字符，整体呈横向条状）；
   - **位置筛选**：角落模式下在候选行中选取最靠近锚定角落的一行作为水印所在行；全图扫描模式不过滤位置，所有候选文本行都参与修复；
   - **沿行扩展 + 成掩码**：沿文本行方向接上同行孤立碎片（只使用色差方向一致的连通块；向右放宽以接住只剩描边的细碎字符，向左收紧避免蔓延进背景纹理；单侧扩展距离不超过行高的 `EXTEND_MAX_DISTANCE_RATIO` 倍，防止噪声背景连锁蔓延）；只保留该行范围内的候选笔画，再膨胀 + 闭运算盖住抗锯齿边缘得到最终掩码（255 = 需要修复）。
2. **局部修复**（`inpaint.py`）
   - 默认后端 **LaMa ONNX**：以 512×512 窗口裁切推理，仅把掩码内的像素替换为模型补全结果；
   - 回退后端 **OpenCV Telea**：模型不可用时的传统修复方案，仅作兜底。
3. **写出结果**（`io_utils.py`）
   - 兼容中文路径；所有文件读写失败都会打印 errno 原因。

## 安装

> 从零部署（含虚拟环境、模型准备、后台运行、开机自启、故障排查）见 [DEPLOY.md](DEPLOY.md)。

```powershell
# 1) 克隆仓库（也可直接在 GitHub 页面 Code → Download ZIP 下载）
git clone https://github.com/cdy042159-crypto/watermark-remover.git
cd watermark-remover

# 2) 安装依赖
pip install -r requirements.txt
# 可选：安装为命令（安装后可直接用 watermark-remover / watermark-remover-web 命令）
pip install -e .
```

算法参数集中在 `watermark_remover/config.py`，修改后无需改动业务代码即可调整检测灵敏度和输出质量。

## 快速开始

### 网页版（浏览器上传图片）

```powershell
cd watermark-remover
python -m watermark_remover.web              # 启动后自动打开 http://127.0.0.1:8000
python -m watermark_remover.web --port 8080 --no-open   # 自定义端口/不自动打开浏览器
```

页面支持：点击选择 / 拖拽 / Ctrl+V 粘贴图片 → 自动上传到后端处理 → 并排展示原图与结果 → 一键下载。自动检测不理想时，点原图下方的「手动选区」可在原图上框选或涂抹任意区域（笔刷大小可调，支持撤销/清空），点「去除所选」按上传的选区精确修复，适合彩色 logo、贴纸、艺术字等非文字水印。

网页版接口：

- `GET /`：单页前端
- `POST /api/remove`：`multipart/form-data` 上传字段 `image`（必填），可选字段 `mask`（与图片同尺寸的掩码图片，白色 = 需要修复，给出时跳过自动检测并忽略 `region`/`position`；空掩码、尺寸不符、非法图片、普通文本字段或空文件名均返回 400）、`position`（`bottom-right`（默认）/ `bottom-left` / `top-right` / `top-left` / `anywhere`（全图扫描））与 `region`（`x0,y0,x1,y1`，与 `position` 同时给出时以 `region` 为准；非法 `position` 一律返回 400）；优先级 `mask > region > position`；成功时直接返回处理后的图片字节流（PNG 输入返回 PNG，其余返回 JPEG），响应头 `X-Mask-Pixels` 表示修复的像素数（未检测到水印时返回原图且为 `0`，网页端会以警告提示更换水印位置/全图扫描/手动选区）；失败返回 JSON `{"error": "..."}`（非法参数/图片返回 400，超过 30MB 返回 413，其它异常返回 500）

服务启动参数：`--host`、`--port`、`--backend`、`--model`、`--no-download`、`--no-open`、`-v`、`--version`。

### 命令行

```powershell
# 单张图片（缺省输出 <原名>_no_watermark.<后缀>）
python -m watermark_remover photo.jpg -o photo_clean.jpg

# 批量处理到目录
python -m watermark_remover a.jpg b.jpg -o out_dir

# 保存检测到的掩码，便于查看/调试
python -m watermark_remover photo.jpg --save-mask mask.png

# 水印不在右下角，或位置不确定时
python -m watermark_remover photo.jpg --position top-left
python -m watermark_remover photo.jpg --position anywhere
```

## 命令行参数

| 参数 | 说明 |
| --- | --- |
| `inputs` | 输入图片路径，支持多张 |
| `-o, --output` | 输出文件（单张）或输出目录（多张）；缺省为 `<原名>_no_watermark.<后缀>` |
| `--region x0,y0,x1,y1` | 水印搜索区域像素坐标，缺省为右下角放宽区域（`config.DEFAULT_REGION_RATIO`），区域内再按文本行定位 |
| `--region-ratio x0,y0,x1,y1` | 用比例（0~1）指定检测区域，与 `--region` 二选一 |
| `--position bottom-right/bottom-left/top-right/top-left/anywhere` | 水印位置预设，默认右下角；`anywhere` 为全图扫描（水印可在任意位置）；与 `--region`/`--region-ratio` 同时指定时以自定义区域为准 |
| `--mask mask.png` | 自定义掩码（白色 = 需要修复），指定后跳过自动检测 |
| `--rect x0,y0,x1,y1` | 额外并入掩码的矩形，可重复指定，用于兜底覆盖自动检测遗漏 |
| `--backend auto/lama/opencv` | 修复后端，默认 `auto`：优先 LaMa，失败自动回退 OpenCV |
| `--model PATH` | 本地 LaMa ONNX 模型路径 |
| `--no-download` | 禁止自动下载模型（可配合 `--backend opencv` 离线使用） |
| `--quality N` | JPEG 输出质量，默认 95 |
| `--save-mask PATH` | 保存本次使用的掩码 PNG |
| `-v, --verbose` | 输出调试日志 |
| `--version` | 显示版本号并退出 |

退出码：`0` 全部成功；`1` 初始化失败或存在处理失败的图片；`2` `--mask` 与 `--save-mask` 同时指定。

## 模型下载与缓存

- 默认缓存路径：`~/.cache/watermark_remover/lama_fp32.onnx`（约 208MB）；
- 首次运行且本地无模型时会自动从镜像下载：先尝试 `hf-mirror.com`，失败再尝试 `huggingface.co`（见 `config.DEFAULT_MODEL_URLS`）；
- 也可手动下载后通过 `--model` 指定路径，或直接放到默认缓存路径；
- 下载失败会打印 errno 原因并回退到 OpenCV 后端（`auto` 模式）。

## 使用建议

- **水印不在右下角**：用 `--position` 选对应角落（水印位置不固定时用 `--position anywhere` 全图扫描）；网页版在「高级选项 → 水印位置」中选择；也可用 `--region` / `--region-ratio` 精确框选（区域内按右下角锚定，仍需呈成行文字才会被自动定位）；
- **个别笔画仍未被覆盖**：用 `--rect x0,y0,x1,y1` 把漏掉的部分整块并入掩码，或用 `--save-mask` 查看检测到的掩码后再调整；网页版可开启「手动选区」框选/涂抹漏掉的部分后点「去除所选」；
- **自动检测仍不适用时**（例如彩色 logo、贴纸、艺术字、超大字号或无法成行的文字）：网页版用「手动选区」框选/涂抹后点「去除所选」，命令行用 `--mask` 手绘掩码或 `--rect` 直接框选；
- **模型输入固定 512×512**：掩码范围超过 512 时自动按窗口分块覆盖；图片小于 512 时会先反射填充再裁回。

## 项目结构

```
watermark_remover/
├── watermark_remover/
│   ├── __init__.py       # 版本号
│   ├── __main__.py       # python -m watermark_remover 入口
│   ├── cli.py            # 命令行解析与批量调度
│   ├── config.py         # 全部可调参数（无魔法数字）
│   ├── detect.py         # 水印掩码自动检测
│   ├── inpaint.py        # LaMa ONNX / OpenCV 修复后端
│   ├── model_store.py    # 模型缓存与下载（带进度、errno 日志）
│   ├── pipeline.py       # 处理流水线（掩码 + 修复）
│   ├── io_utils.py       # 图片读写与字节编解码（兼容中文路径、errno 日志）
│   └── web\              # 网页版
│       ├── app.py        # Flask 应用与 /api/remove 接口
│       ├── __main__.py   # python -m watermark_remover.web 启动入口
│       └── static\
│           └── index.html # 单页前端（上传/拖拽/粘贴/对比/下载/手动选区/空掩码警告）
├── tests\
│   ├── test_detect.py    # 检测、掩码合并与 OpenCV 修复测试（22 项）
│   └── test_web.py       # 网页接口测试（Flask test_client，18 项）
├── requirements.txt
├── pyproject.toml
├── README.md
├── DEPLOY.md             # 从 0 到 1 部署文档
├── ARCHITECTURE.md       # 架构说明（算法流程、参数总表、接口约定）
├── DEVELOPMENT.md        # 开发指南（环境、开发约定、测试与扩展 Checklist）
└── LICENSE               # MIT 开源协议
```

## 运行测试

```powershell
cd watermark-remover
python -m unittest discover -s tests -v
```

共 40 项（`test_detect.py` 22 项 + `test_web.py` 18 项），不依赖 LaMa 模型与网络。测试约定、开发规范与扩展步骤见 [DEVELOPMENT.md](DEVELOPMENT.md)。

## 已知限制

- 自动检测支持半透明白色、灰色描边、深色、彩色、实心等任意颜色的文字水印，但要求水印以至少约 2 个字符的水平文本行出现、字高约占图片短边的 1.5%~6.5%（超出范围可调 `config.GLYPH_HEIGHT_MIN_RATIO` / `MAX_RATIO`）；与背景色差过小、与复杂纹理粘连（毛绒织物、褶皱等）导致字形无法拆分、单个字、logo、贴纸、艺术字等建议用网页版「手动选区」或命令行 `--mask` / `--rect`；
- 全图扫描（`--position anywhere`）会把整张图中所有「成行文字」都当作水印修复；若照片本身带有文字、招牌或字幕，可能被一并去除，已知水印位置时优先选对应角落或 `--region`；
- LaMa 在 CPU 上单次推理约数秒，仅处理掩码所在窗口；
- 掩码覆盖面积越大，补全结果越依赖模型想象，建议让掩码尽量贴合水印笔画。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源，可自由使用、修改和分发。
