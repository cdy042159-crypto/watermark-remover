# 架构说明

本文档说明 `watermark-remover` 的模块划分、调用链、检测/修复算法流程、全部可调参数与关键约定。内容与当前代码（v1.4.0）保持一致。

配套文档：[README.md](README.md)（功能与用法）、[DEPLOY.md](DEPLOY.md)（从 0 部署与运维）、[DEVELOPMENT.md](DEVELOPMENT.md)（开发指南与测试约定）。

## 1. 总览

- **定位**：命令行 + 网页版的水印去除工具，纯 CPU 运行，不依赖深度学习文本检测；自动检测为 OpenCV / NumPy 启发式（Lab 局部色差 + 字形/文本行结构），修复主后端为 LaMa ONNX，不可用时回退 OpenCV Telea。
- **核心原则**：只修复掩码（白色）覆盖的像素，其余像素与原图逐像素一致，不重绘整图；可调参数集中在 `watermark_remover/config.py`；文件与网络操作失败必须记录 errno 原因。

分层关系：

```text
入口层
├─ CLI : watermark_remover/__main__.py → cli.py（argparse、批量调度、输出/掩码路径）
└─ Web : watermark_remover/web/__main__.py → web/app.py（Flask）
         └─ web/static/index.html（单文件前端，无构建步骤）

业务层
├─ pipeline.py     : remove_watermark()（选区域/掩码 → 检测或自定义掩码 → 叠加矩形 → 修复）
├─ detect.py       : detect_mask()（笔画候选 → 连通块 → 字形过滤 → 成行聚类 → 位置筛选 → 生成掩码）
├─ inpaint.py      : create_inpainter()（OnnxLamaInpainter / OpenCvInpainter）
└─ model_store.py  : ensure_model()（模型缓存与下载）

基础层
├─ io_utils.py     : 图片/掩码读写与编解码（兼容中文路径、errno 日志）
└─ config.py       : 全部可调参数与常量
```

## 2. 目录与模块职责

```text
watermark_remover/
├── __init__.py        # 版本号 __version__（当前 1.4.0）
├── __main__.py        # python -m watermark_remover 入口，转调 cli.main()
├── cli.py             # 命令行解析与批量处理调度
├── config.py          # 全部可调参数（位置预设、检测、修复、下载、输出）
├── detect.py          # 水印掩码自动检测（笔画候选 + 文本行结构）
├── inpaint.py         # 修复后端：LaMa ONNX（主选）/ OpenCV Telea（回退）
├── model_store.py     # LaMa 模型本地缓存与自动下载
├── pipeline.py        # 处理流水线：区域/掩码解析 + 检测/修复
├── io_utils.py        # 图片/掩码编解码与读写工具
└── web/
    ├── __init__.py    # 导出 create_app
    ├── __main__.py    # python -m watermark_remover.web 启动入口
    ├── app.py         # Flask 应用：GET /、POST /api/remove、懒加载 InpainterHolder
    └── static/
        └── index.html # 单页前端（上传/对比/下载/手动选区/空掩码警告）
tests/
├── test_detect.py     # 检测、掩码合并、OpenCV 修复、流水线单元测试（22 项）
└── test_web.py        # 网页接口测试，Flask test_client + opencv 后端（18 项）
```

## 3. 入口与调用链

### 3.1 命令行（`cli.py`）

入口：`python -m watermark_remover ...` 或安装后 `watermark-remover ...`。

执行顺序：

1. `build_parser()` 解析参数（`inputs` 至少 1 个；`-o/--output`、`--region`、`--region-ratio`、`--position`、`--mask`、`--rect`（可重复）、`--backend`、`--model`、`--no-download`、`--quality`、`--save-mask`、`-v/--verbose`、`--version`）。
2. 参数校验：`--mask` 与 `--save-mask` 同时指定时记录错误并返回退出码 `2`；多张输入 + `--save-mask` 时提示掩码将保存到目录。
3. 初始化（失败返回退出码 `1`）：`inpaint.create_inpainter(backend, model_path, auto_download=not no_download)`；`--mask` 时读取灰度掩码 `io_utils.read_mask_gray()`。
4. 逐张处理（单张失败记录错误并将退出码置 `1`，其余输入继续）：
   - `io_utils.read_image_bgr()` 读图；
   - 自定义掩码尺寸必须等于图片宽高，否则报错并跳过该张；
   - 区域解析 `_resolve_region()`：`--region` 与 `--region-ratio` 只能指定一个（同时给出抛错）；都未给出时用 `position` 预设；
   - `--rect` 逐个解析为矩形并入掩码；
   - `pipeline.remove_watermark(image, inpainter, region=region, custom_mask=custom_mask, rects=rects, position=position)`；
   - 输出路径 `_resolve_output()`：默认 `<原名>_no_watermark.<后缀>`（与输入同目录）；`-o` 在单张输入时视为文件路径，但若已存在目录或以 `/`、`\` 结尾则视为目录；多张输入时必须为目录；
   - 掩码路径 `_resolve_mask_path()`：单张保存到 `--save-mask` 指定路径；多张时视为目录并命名为 `<原名>_mask.png`；
   - `io_utils.write_image(..., jpeg_quality=--quality)`、`write_mask()`。

退出码：`0` 全部成功；`1` 初始化失败或存在处理失败的图片；`2` `--mask` 与 `--save-mask` 冲突。区域优先级：`region / region-ratio` > `position`。

### 3.2 网页版（`web/__main__.py` + `web/app.py`）

`web/__main__.py`：解析 `--host`（默认 `127.0.0.1`）、`--port`（默认 `8000`）、`--backend`（`auto`/`lama`/`opencv`，默认 `auto`）、`--model`、`--no-download`、`--no-open`、`-v/--verbose`、`--version`；`create_app()` 后 `app.run(threaded=True)`，非 `--no-open` 时 1 秒后自动打开浏览器。

`web/app.py`：

- 常量：`STATIC_DIR`、`MAX_UPLOAD_MB = 30`、`DEFAULT_HOST = "127.0.0.1"`、`DEFAULT_PORT = 8000`。
- `InpainterHolder`：线程安全（`threading.Lock`）的懒加载容器，**首次请求才创建修复器**（不阻塞服务启动，也避免无请求时加载模型）。
- `create_app(backend, model_path, auto_download)`：`MAX_CONTENT_LENGTH = 30MB`；`app.json.ensure_ascii = False`（错误信息保持中文）；注册 413 处理函数（`{"error": "图片过大，最大支持 30MB"}`）；路由：
  - `GET /`：返回 `static/index.html`；
  - `POST /api/remove`：校验 `image` 文件字段非空（否则 400 `缺少图片文件字段 image`），交给 `_remove_and_respond()`。
- `_remove_and_respond()` 处理顺序：
  1. `io_utils.decode_image_bytes()` 解码图片；
  2. `_parse_mask(request.files.get("mask"), request.form)` 解析掩码（未传返回 `None`；传了但不是文件 / 空文件名 / 解码失败 / 无白色像素均抛 `ValueError`）；`_check_mask_shape()` 校验尺寸与图片一致；
  3. 存在合法 mask 时**忽略且不校验** `region` / `position`；否则 `_parse_target()` 解析 `region`（优先）与 `position`（非法位置抛 `ValueError`）；
  4. `holder.get()` 取修复器，`pipeline.remove_watermark(image, inpainter, region=region, position=position, custom_mask=custom_mask)`；
  5. 输出格式：上传文件名为 `.png` 则输出 PNG（无损），其余统一 JPEG；输出名 `<原名>_no_watermark<后缀>`；编码质量取 `config.DEFAULT_JPEG_QUALITY`（95）；
  6. 响应为图片字节流，并附加响应头 `X-Mask-Pixels = str((mask > 0).sum())`。
  - 异常映射：`ValueError` → 400 `{"error": "..."}`；其它异常 → 记录堆栈并返回 500 `{"error": "处理失败: ..."}`。

接口参数与错误码汇总：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `image` | 文件 | 是 | 待处理图片；最大请求 30MB（超过返回 413） |
| `mask` | 文件 | 否 | 手动选区掩码，与图片同尺寸，白色（灰度 > 127）= 需要修复；给出时跳过自动检测并忽略 `region`/`position` |
| `region` | 文本 | 否 | `x0,y0,x1,y1`（原图像素坐标）；优先于 `position`；自定义区域检测时锚定该区域右下角 |
| `position` | 文本 | 否 | `bottom-right`（默认）/ `bottom-left` / `top-right` / `top-left` / `anywhere`；非法值返回 400 |

优先级：`mask > region > position`。未检测到水印或掩码为空时仍返回 200：内容为原图，`X-Mask-Pixels: 0`。

## 4. 检测管线（`detect.py`）

`detect_mask(image_bgr, region, anchor=ANCHOR_BOTTOM_RIGHT)` 共 5 步：

区域工具函数：`region_from_ratio(shape, ratio)` 把 0~1 比例（需 4 个数）换算为像素区域；`clamp_region(region, shape)` 裁剪到图片边界并校验非空（无效抛 `ValueError`）；`parse_region_text(text)` 解析 `x0,y0,x1,y1` 文本（支持浮点，四舍五入为整数）；`_validate_anchor(anchor)` 校验锚定角落取值（未知值抛 `ValueError`）。

### 4.1 笔画候选 `_stroke_candidates(image_bgr, region)`

- 计算 ROI：`region` 向四周外扩中值核半径（`kernel // 2`），并裁剪到图片范围内，返回偏移 `(rx0, ry0)`；检测结果与整图计算逐像素一致。
- 局部背景中值核 `_median_bg_kernel(shape) = max(MEDIAN_BG_KERNEL, round(短边 × MEDIAN_BG_KERNEL_RATIO)) | 1`（保证奇数）：小图用 21，720p 约 61，1080p 约 93，用于覆盖较大字号、避免字形污染背景估计。
- `_local_color_delta(crop_bgr, kernel)`：转 Lab，逐通道 `medianBlur(kernel)` 作局部背景，返回 `lab.float32 - bg.float32` 的色差向量 `(ΔL, Δa, Δb)` 及模长 `dist`。
- 通用笔画（覆盖深色、彩色、实心、半透明）：
  - 强种子 `seed = dist > STROKE_SEED_DIFF`；弱像素 `weak = dist > STROKE_WEAK_DIFF`（都在 `region` 的 band 内）；
  - `_aligned_weak()`：用 `STROKE_ALIGN_WINDOW × STROKE_ALIGN_WINDOW` 窗口统计邻近强种子的色差向量和，只保留与当前色差点积为正（同向）的弱像素，避免大字号时被污染背景引入反向桥接；
  - `_hysteresis(seed, weak & aligned)`：对弱像素做连通域标记，只保留与强种子连通的像素（滞后阈值）。
- 亮底灰色描边 `_outline_candidates()`：`|gray - medianBlur(gray, kernel)| > OUTLINE_ABS_DIFF`、HSV 饱和度 `< OUTLINE_MAX_SAT`、灰度 `> OUTLINE_MIN_GRAY`、局部背景灰度 `> OUTLINE_MIN_LOCAL_GRAY`（仅白纸等亮底启用）。
- `raw = max(generic, outline)`，返回 `(raw, delta, dist, offset)`。

### 4.2 连通块与方向一致性 `_components(raw, delta, dist, offset)`

- `connectedComponentsWithStats(raw, connectivity=COMPONENT_CONNECTIVITY)`；
- 每个连通块计算 `coherence = |mean(Δ)| / mean(|Δ|)`：文字笔画相对局部背景整体同向偏移（接近 1），自然纹理/明暗交错的噪点方向相互抵消（接近 0）；
- 返回整图坐标的 `(x, y, w, h, area, coherence)` 列表。

### 4.3 字形过滤 `_glyph_blocks(comps, shape)`

保留同时满足以下条件的连通块（返回 `(x, y, w, h, area)`）：

- `coherence >= STROKE_COHERENCE_MIN`（0.35）；
- 高度在 `[GLYPH_HEIGHT_MIN_RATIO, GLYPH_HEIGHT_MAX_RATIO] × 图片短边`（1.5%~6.5%）；
- 宽高比 `w <= GLYPH_MAX_ASPECT × h`（1.6）；
- 填充率 `area >= GLYPH_MIN_FILL × h × h`（0.08）。

### 4.4 成行聚类与位置筛选 `_row_lines(blocks)` / `_near_corner(line, region, anchor)`

- `_same_row(a, b)`：高度比 `max/min <= ROW_MAX_HEIGHT_RATIO`（1.6）、垂直中心偏差 `<= ROW_CENTER_TOLERANCE × 较矮块高度`（0.28）、水平间隙 `<= ROW_MAX_GAP_RATIO × 较矮块高度`（1.0）；
- 并查集聚类后 `_make_line(members)`：至少 `LINE_MIN_GLYPHS`（2）个块；行宽/行高 `>= LINE_MIN_ASPECT`（1.5）；行总高/字高中位数 `<= LINE_MAX_HEIGHT_SPREAD`（2.0，兼容大小写升部/降部）；
- `_near_corner()`：角落模式下候选行到锚定两边距离须分别 `<= ANCHOR_CORNER_MARGIN × 区域宽/高`（0.45）；`any`（全图扫描）不过滤；`_corner_distance()` 用于取最靠角落的一行（`br: right+bottom`，`bl: left+bottom`，`tr: right+top`，`tl: left+top`）。

### 4.5 沿行扩展与成掩码 `_extend_line()` / `_line_mask()` / `_scan_any_mask()`

- `_extend_line(line, comps)`：只用 `coherence >= STROKE_COHERENCE_MIN` 的连通块沿行向两侧拼接同一行的孤立碎片。向右放宽（`EXTEND_RIGHT_GAP_RATIO` 1.2、`EXTEND_RIGHT_H_MAX_RATIO` 1.5，接住只剩描边的细碎字符）；向左收紧（`EXTEND_LEFT_GAP_RATIO` 0.8、高度比 0.5~1.2）；单侧累计扩展距离不超过 `EXTEND_MAX_DISTANCE_RATIO × 行高`（1.5），防止噪声背景连锁蔓延。
- `_line_mask(raw, line, comps, shape, offset)`：行上下各留 `max(BAND_MIN_PAD, round(BAND_PAD_RATIO × 行高))` 的 padding；只拷贝行 bbox 与 raw 交集范围内的分量；在含边距的 ROI 上做膨胀（椭圆核 `MASK_DILATE_KERNEL` 13）与闭运算（椭圆核 `MASK_CLOSE_KERNEL` 9）盖住抗锯齿边缘，再把 ROI 贴回整图掩码（uint8，255 = 需修复）。
- 角落模式：`best = min(lines, key=_corner_distance)` 取最靠近锚定角落的一行；`anywhere` 模式：`_scan_any_mask()` 对全部候选行取并集。
- 日志：未成行时 `未在区域 %s 内找到成行的水印文字`；命中时 `定位到水印文本行: x=.. y=.. w=.. h=..（N 个字块）`；全图扫描时 `全图扫描命中 N 条候选文本行，掩码面积 M 像素`。

区域/锚定预设（`config.POSITION_PRESETS`）：

| 预设名 | ratio (x0,y0,x1,y1) | anchor | 说明 |
| --- | --- | --- | --- |
| `bottom-right` | (0.40, 0.75, 1.0, 1.0) | `br` | 默认：右下角 60% 宽 × 25% 高 |
| `bottom-left` | (0.0, 0.75, 0.60, 1.0) | `bl` | 左下角 |
| `top-right` | (0.40, 0.0, 1.0, 0.25) | `tr` | 右上角 |
| `top-left` | (0.0, 0.0, 0.60, 0.25) | `tl` | 左上角 |
| `anywhere` | (0.0, 0.0, 1.0, 1.0) | `any` | 全图扫描，所有候选文本行都修复 |

## 5. 处理流水线（`pipeline.py`）

`remove_watermark(image_bgr, inpainter, region=None, custom_mask=None, rects=None, position=None) -> (修复图, 掩码)`：

1. `custom_mask is None` 时自动检测：`_resolve_search(shape, region, position)` 中 `region` 优先（此时锚定固定为右下角 `ANCHOR_BOTTOM_RIGHT`）；否则按 `position or DEFAULT_POSITION` 取 `POSITION_PRESETS` 的区域与锚定；未知位置抛 `ValueError`。随后 `detect.detect_mask(image, region, anchor)`。
2. `custom_mask` 非空时直接使用（不再检测）。
3. `rects` 非空时用 `add_rectangles()` 把矩形整块填 255 并入掩码（返回新数组，不修改入参；矩形经 `clamp_region` 校验）。
4. 掩码为空（无任何非零像素）：记录 warning（`掩码为空：区域 %s 内未检测到水印笔画` 或 `掩码为空：自定义掩码中没有需要修复的像素`），返回 `image_bgr.copy()` 与原掩码，**不调用修复器**。
5. 非空：记录 `掩码面积: N 像素，使用后端: xxx`，返回 `inpainter.inpaint(image_bgr, mask), mask`。

## 6. 修复后端（`inpaint.py`）与模型管理（`model_store.py`）

- `BACKEND_AUTO = "auto"`、`BACKEND_LAMA = "lama"`、`BACKEND_OPENCV = "opencv"`。
- `OpenCvInpainter`（`name = "opencv"`）：`cv2.inpaint(image, mask, OPENCV_INPAINT_RADIUS=5, cv2.INPAINT_TELEA)`；掩码为空时直接返回拷贝。速度快、纹理效果一般，只作兜底。
- `OnnxLamaInpainter`（`name = "lama"`）：
  - 构造时 `onnxruntime.InferenceSession(model_path, providers=["CPUExecutionProvider"])`，加载成功记录 `已加载 LaMa 模型: <path>`；
  - 输入固定 `LAMA_INPUT_SIZE = 512`；`_pad_to_min_size()`：图片高或宽不足 512 时用 `BORDER_REFLECT_101` 向右/下补齐，并把补出的掩码区域清 0；推理后裁回原尺寸；
  - `_axis_windows()` 按 512 窗口覆盖掩码 bbox（区间 ≤512 时取居中窗口并 clamp；更大时按步长 512 平铺并去重），逐窗口推理后只把窗口内掩码像素（`mask > 0`）回填到输出；
  - 预处理：BGR→RGB、`float32 / 255`、HWC→CHW、增加 batch 维；输入名取 `LAMA_IMAGE_INPUT = "image"`、`LAMA_MASK_INPUT = "mask"`（掩码 >0 转 float32）；输出 `pred` 若最大值 `<= 1.5` 则视为 0~1 浮点并乘以 255，`clip(0,255)` 转 uint8、RGB→BGR。
- `create_inpainter(backend="auto", model_path=None, auto_download=True)`：
  - `opencv`：直接返回 OpenCV 修复器；
  - `lama`：`model_store.ensure_model(model_path, auto_download)` 后返回 LaMa 修复器（失败直接抛异常）；
  - `auto`：先检查能否 `import onnxruntime`（否则 warning `未安装 onnxruntime，无法使用 LaMa 后端`）；能则尝试 `ensure_model()` 并创建 LaMa 修复器，任何异常都 warning `LaMa 后端不可用（...），回退到 OpenCV 修复` 并返回 OpenCV 修复器；`model_path` 为空时用默认缓存路径。
- `model_store`：
  - 默认缓存：`DEFAULT_MODEL_DIR / MODEL_FILENAME`，即 `~/.cache/watermark_remover/lama_fp32.onnx`（Windows 为 `C:\Users\<用户>\.cache\watermark_remover\lama_fp32.onnx`，约 208MB）；
  - `ensure_model()`：文件存在且大小 > 0 直接返回；`auto_download=False` 时记录错误并抛 `FileNotFoundError`；下载先写到 `<目标>.part`，成功 `os.replace()` 替换；
  - 下载源按 `DEFAULT_MODEL_URLS` 顺序尝试（先 `hf-mirror.com`，再 `huggingface.co`），全部失败抛 `RuntimeError`；`_describe_download_error()` 输出原因与 `errno`；
  - 下载过程：`DOWNLOAD_CHUNK_SIZE = 1MB` 分块读，`DOWNLOAD_TIMEOUT_SECONDS = 60`，每完成 `DOWNLOAD_LOG_STEP_PERCENT = 10%` 记录一次进度；`Content-Length` 已知但读完后字节数不足时报 `下载不完整`。

## 7. I/O 工具（`io_utils.py`）

| 函数 | 说明 |
| --- | --- |
| `describe_os_error(exc)` | 返回 `"<原因> (errno=<n>)"`，统一 OSError 日志格式 |
| `decode_image_bytes(data)` | 空数据 / 解码失败 / 非法数据均记录 error 并抛 `ValueError`（`图片数据为空` / `无法解码图片数据`） |
| `decode_mask_bytes(data)` | 灰度解码后按 `MASK_BINARY_THRESHOLD`（127）二值化为 0/255；空数据/非法数据抛 `ValueError` |
| `encode_image_bytes(image, suffix, jpeg_quality)` | 按后缀编码；`.jpg/.jpeg` 用 `IMWRITE_JPEG_QUALITY`；不支持的格式抛 `ValueError`，编码失败抛 `RuntimeError` |
| `read_image_bgr(path)` | 用 `np.fromfile` + `cv2.imdecode`（兼容中文路径）；读失败记录 errno 并抛出 |
| `read_mask_gray(path)` | 同上，灰度读入并二值化为 0/255 |
| `write_image(path, image, jpeg_quality)` | 编码 → 自动创建父目录 → `tofile` 写入；各步骤失败均记录原因/errno 并抛出 |
| `write_mask(path, mask)` | 直接复用 `write_image` |

## 8. 网页前端（`web/static/index.html`）

单文件 HTML + CSS + 原生 JS，无外部依赖、无构建步骤。主要行为：

- **上传入口**：点击 `#dropZone` 选择文件、拖拽到 `#dropZone`、`Ctrl+V` 粘贴；统一走 `processFile(file)`。
- **自动处理**：`FormData` 携带 `image` 与 `position`（选择“自定义区域”时改传 `region`，并在 `positionSelect` 切换为 `custom` 时显示 `#regionInput`）；`processFile()` 校验文件类型与自定义区域非空后 POST `/api/remove`。
- **结果展示**：解析响应头 `X-Mask-Pixels`；`download = <base>_no_watermark.<png|jpg>`（PNG 输入保持 PNG，其余 JPEG）；原图/结果并排显示。
- **空掩码提示**：当 `X-Mask-Pixels === "0"` 时，状态栏用警告样式（`.status.warn`）显示 `未检测到水印（修复 0 像素）：请更换水印位置、选全图扫描，或开启“手动选区”框选/涂抹`，并给 `#manualToggleBtn` 加 `.attn` 高亮动画；开启手动选区或换图时清除高亮。
- **请求竞态防护**：全局 `requestSeq` 递增；`sendProcess()` 仅在响应仍属于最新序号且 `currentFile` 存在时更新界面；`resetAll()` 与换图会使旧请求作废。
- **手动选区**：`#manualToggleBtn` 切换手动模式，显示 `#selectCanvas` 与工具条（框选 / 涂抹 / 笔刷 6~80 默认 24 / 撤销 / 清空 / 去除所选）。
  - 坐标换算：`canvasGeometry()` 按 `object-fit: contain` 的实际绘制区域计算缩放与偏移；`eventToNorm()` 得到 0~1 归一化坐标；
  - Pointer 事件只接受主指针与主键（`e.button === 0`），记录 `activePointerId`；`pointerup` 才提交形状（矩形归一化宽或高小于 `MIN_RECT_NORM` 视为误触）；`pointercancel` 丢弃半成品；涂抹相邻点间距小于 `MIN_POINT_STEP` 不追加；
  - `redrawSelection()` 按 `devicePixelRatio` 放大 canvas backing store 并 `setTransform` 缩放坐标系，保证 HiDPI 下选区清晰；
  - `renderMaskBlob()` 用原图尺寸 canvas 黑底白形状生成 PNG（框选=实心矩形，涂抹=圆头粗线/圆点），`applyManualSelection()` 以 `mask` 字段上传；未画任何形状时提示错误；
  - 结果处理与自动处理共用 `sendProcess()`。
- **重置**：`resetAll()` 清空 `currentFile`、作废请求、清空形状、退出手动模式、释放 ObjectURL、隐藏结果区与状态栏。

## 9. 配置参数总表（`watermark_remover/config.py`）

### 9.1 位置预设

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `POSITION_BOTTOM_RIGHT` 等 5 个常量 | `bottom-right` / `bottom-left` / `top-right` / `top-left` / `anywhere` | CLI `--position`、Web `position` 的合法取值 |
| `DEFAULT_POSITION` | `bottom-right` | 未指定位置时的默认预设 |
| `POSITION_PRESETS` | 见第 4.5 节表 | 预设名 → `{"ratio": ..., "anchor": ...}` |
| `DEFAULT_REGION_RATIO` | `POSITION_PRESETS[DEFAULT_POSITION]["ratio"]` | 默认搜索区域比例 |
| `ANCHOR_BOTTOM_RIGHT` 等 5 个常量 | `br` / `bl` / `tr` / `tl` / `any` | 锚定角落取值，未知值抛 `ValueError` |

### 9.2 检测参数

| 参数 | 默认值 | 说明 / 调整影响 |
| --- | --- | --- |
| `MEDIAN_BG_KERNEL` | 21 | 局部背景中值核下限（小图用），必须为奇数 |
| `MEDIAN_BG_KERNEL_RATIO` | 0.085 | 中值核随短边缩放比例；调大更能覆盖大字号但计算更慢、细小笔画对比度下降 |
| `STROKE_SEED_DIFF` | 14.0 | 强种子阈值（Lab 色差模长）；调小更灵敏但噪声增多 |
| `STROKE_WEAK_DIFF` | 10.0 | 弱像素阈值（需与强种子连通且同向）；调小易让相邻字符粘连 |
| `STROKE_ALIGN_WINDOW` | 9 | 弱像素色差方向对齐检查窗口（奇数） |
| `STROKE_COHERENCE_MIN` | 0.35 | 连通块方向一致性下限，过滤自然纹理 |
| `OUTLINE_ABS_DIFF` | 9 | 亮底灰色描边：灰度与局部背景的绝对差阈值 |
| `OUTLINE_MAX_SAT` | 60 | 描边判定饱和度上限（HSV S） |
| `OUTLINE_MIN_GRAY` | 150 | 描边判定灰度下限 |
| `OUTLINE_MIN_LOCAL_GRAY` | 200 | 仅局部背景灰度高于此值（白纸等亮底）才启用描边检测 |
| `COMPONENT_CONNECTIVITY` | 8 | 连通块邻域连通性 |
| `GLYPH_HEIGHT_MIN_RATIO` | 0.015 | 字形高度下限（占短边比例）；超小字号可调低但易误检 |
| `GLYPH_HEIGHT_MAX_RATIO` | 0.065 | 字形高度上限（占短边比例） |
| `GLYPH_MAX_ASPECT` | 1.6 | 字形块宽/高上限，过滤横向长条噪声 |
| `GLYPH_MIN_FILL` | 0.08 | 字形块面积/(高×高)下限，过滤稀疏碎点 |
| `ROW_MAX_HEIGHT_RATIO` | 1.6 | 同行字块高度比上限 |
| `ROW_CENTER_TOLERANCE` | 0.28 | 同行字块垂直中心偏差 / 较矮字块高度 |
| `ROW_MAX_GAP_RATIO` | 1.0 | 同行字块最大水平间隙 / 较矮字块高度 |
| `LINE_MIN_GLYPHS` | 2 | 一行最少字块数 |
| `LINE_MIN_ASPECT` | 1.5 | 文本行宽/高下限（横向排列） |
| `LINE_MAX_HEIGHT_SPREAD` | 2.0 | 行总高 / 字高中位数上限 |
| `ANCHOR_CORNER_MARGIN` | 0.45 | 候选行到锚定两边最大距离（占区域宽/高） |
| `EXTEND_LEFT_GAP_RATIO` | 0.8 | 向左扩展：最大水平间隙 / 行高 |
| `EXTEND_LEFT_H_MIN_RATIO` | 0.5 | 向左扩展：相邻块高度下限 / 行高 |
| `EXTEND_LEFT_H_MAX_RATIO` | 1.2 | 向左扩展：相邻块高度上限 / 行高 |
| `EXTEND_RIGHT_GAP_RATIO` | 1.2 | 向右扩展：最大水平间隙 / 行高 |
| `EXTEND_RIGHT_H_MAX_RATIO` | 1.5 | 向右扩展：相邻块高度上限 / 行高 |
| `EXTEND_MAX_DISTANCE_RATIO` | 1.5 | 沿行单侧累计扩展上限 / 行高（防噪声连锁蔓延） |
| `BAND_PAD_RATIO` | 0.12 | 文本行上下留白 / 行高 |
| `BAND_MIN_PAD` | 2 | 文本行上下留白最小值（像素） |
| `MASK_DILATE_KERNEL` | 13 | 掩码膨胀椭圆核尺寸（盖住抗锯齿边缘） |
| `MASK_CLOSE_KERNEL` | 9 | 掩码闭运算椭圆核尺寸 |
| `MASK_BINARY_THRESHOLD` | 127 | 掩码二值化阈值（灰度大于它视为需修复） |

### 9.3 修复模型与下载

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `LAMA_INPUT_SIZE` | 512 | ONNX 模型固定输入边长（同时是分块窗口大小） |
| `LAMA_IMAGE_INPUT` / `LAMA_MASK_INPUT` | `image` / `mask` | 模型输入张量名 |
| `MODEL_FILENAME` | `lama_fp32.onnx` | 缓存文件名 |
| `DEFAULT_MODEL_DIR` | `~/.cache/watermark_remover` | 默认模型缓存目录 |
| `DEFAULT_MODEL_URLS` | 先 `hf-mirror.com` 再 `huggingface.co` 的 `Carve/LaMa-ONNX` 地址 | 依序尝试的下载源 |
| `DOWNLOAD_CHUNK_SIZE` | 1MB | 下载分块大小 |
| `DOWNLOAD_TIMEOUT_SECONDS` | 60 | 下载超时时间（秒） |
| `DOWNLOAD_LOG_STEP_PERCENT` | 10 | 下载进度日志步长（%） |
| `OPENCV_INPAINT_RADIUS` | 5 | OpenCV Telea 修复半径 |

### 9.4 输出

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `DEFAULT_JPEG_QUALITY` | 95 | JPEG 输出质量（CLI 可用 `--quality` 覆盖） |
| `OUTPUT_SUFFIX` | `_no_watermark` | 输出图文件名后缀 |
| `MASK_SUFFIX` | `_mask` | 多张输入保存掩码时的文件名后缀 |

## 10. 关键约定

- **掩码语义**：uint8，255 = 需要修复，0 = 保持原样；灰度阈值 127 二值化；CLI `--mask`、Web `mask`、`--save-mask` 均使用此约定。
- **区域语义**：`x0,y0,x1,y1` 为原图像素坐标，越界会被 `clamp_region()` 裁剪，裁剪后为空抛 `ValueError`；`--region-ratio` 为 0~1 比例；自定义区域检测锚定固定为右下角（取区域内最靠近右下角的候选行）。
- **优先级**：Web/CLI 均为 `mask > region > position`；Web 存在合法 mask 时连 `region`/`position` 的合法性都不再校验。
- **空掩码行为**：检测不到水印（或自定义掩码无白像素）不报错——返回原图拷贝，掩码保持全 0；Web 仍返回 200 且 `X-Mask-Pixels: 0`，前端据此给出警告与手动选区引导；CLI 日志打印 warning。
- **输出格式**：CLI 按输出文件后缀决定（`.jpg/.jpeg` 应用质量参数）；Web 中上传文件名为 `.png` 输出 PNG，其余输出 JPEG（质量 95）。
- **文件名**：缺省 `<原名>_no_watermark.<后缀>`；多张输入保存掩码为 `<原名>_mask.png`。
- **错误日志**：`io_utils`、`model_store` 的文件/下载失败均记录原因与 `errno`；Web 的 500 错误记录完整堆栈，400 错误直接回传 `ValueError` 文本。
- **编码**：源码、日志、注释均为中文；Web 端 JSON 错误体 `ensure_ascii=False`，保持中文错误信息。

## 11. 设计原则与能力边界

- **启发式检测的能力边界**：检测依赖“笔画相对局部背景产生同向色差，且能切成独立字形块并聚成水平文本行”。以下情况可能漏检：水印与复杂纹理/高对比背景（毛绒织物、褶皱、白纸边缘等）粘连成大面积连通块；字高超出 1.5%~6.5% 短边；单字/logo/贴纸/艺术字/竖排文字。兜底方案：更换位置预设或全图扫描、`--region`/`--rect`、网页版「手动选区」、CLI `--mask`。
- **全图扫描的副作用**：`anywhere` 会修复整张图中所有成行文字，照片自带招牌/字幕可能被误伤，已知位置时优先用角落预设或 `--region`。
- **局部修复**：LaMa 以 512×512 窗口推理且只回填掩码内像素；掩码越大补全越依赖模型想象，应尽量贴合笔画（`--save-mask` 可用于检查掩码）。
- **无魔法数字**：阈值/比例集中在 `config.py`，代码中只允许结构与协议类常量（如窗口计算、MIME 映射、数组维度）。
- **简洁优先、精准修改**：不引入外部前端框架和构建步骤；改动集中在单一职责函数，控制圈复杂度（≤15）。

## 12. 扩展指南

- **新增位置预设**：在 `config.py` 增加 `POSITION_*` 常量与 `POSITION_PRESETS` 条目（`ratio` + `anchor`）；若为新锚定角落，需在 `detect._ANCHORS`、`_corner_distance()`、`_near_corner()` 同步支持，并更新前端 `#positionSelect` 的 `<option>`。
- **新增修复后端**：在 `inpaint.py` 增加实现类（提供 `name` 与 `inpaint(image_bgr, mask)`），在 `create_inpainter()` 增加分支，并同步 CLI `--backend` 与 Web `--backend` 的 choices（当前取自 `inpaint.BACKEND_*` 常量）。
- **新增检测参数**：仅改 `config.py` 并在 `detect.py` 引用；同步更新本文件第 9 节参数表与 README 参数说明。
- **新增 Web 接口字段**：在 `web/app.py` 的解析函数与 `_remove_and_respond()` 中接入，补齐 `tests/test_web.py` 用例，并同步 README、DEPLOY、本文件接口表。
