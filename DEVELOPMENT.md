# 开发指南

本文档面向维护与二次开发者：说明开发环境、代码约定、测试写法、常见修改场景的完整步骤与踩坑提示。算法流程与全部参数见 [ARCHITECTURE.md](ARCHITECTURE.md)；使用与安装见 [README.md](README.md)；部署运维见 [DEPLOY.md](DEPLOY.md)。

- 当前版本：1.4.0（`watermark_remover/__init__.py` 与 `pyproject.toml` 两处同步）
- 支持 Python 3.9+（实测 3.12），纯 CPU 运行

## 1. 开发环境准备

```powershell
cd e:\code\watermark_remover

# 1) 虚拟环境（PowerShell 用 ; 分隔命令）
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip

# 2) 安装依赖
pip install -r requirements.txt

# 3) 可选：可编辑安装，获得 watermark-remover / watermark-remover-web 命令
pip install -e .
```

依赖说明（与 `requirements.txt` / `pyproject.toml` 一致）：

| 包 | 用途 |
| --- | --- |
| `numpy>=1.24` | 数组计算 |
| `opencv-python-headless>=4.8` | 图片编解码、检测、OpenCV 回退修复（不要混装 `opencv-python`，两者都提供 `cv2` 会互相覆盖） |
| `onnxruntime>=1.16` | 运行 LaMa ONNX 模型（主修复后端，可选——缺失时 `auto` 回退 OpenCV） |
| `flask>=2.3` | 网页版后端 |

可选工具：Node.js（仅用于把 `index.html` 里的内联 `<script>` 抽出做 `node --check` 语法校验，非运行依赖）。

**免模型开发**：LaMa 模型约 208MB，缓存于 `~/.cache/watermark_remover/lama_fp32.onnx`。本地调试不想下载模型时统一加 `--backend opencv --no-download`；单测本身不依赖模型与网络。

## 2. 常用开发命令

```powershell
# 运行全部测试（当前 40 项：test_detect.py 22 项 + test_web.py 18 项）
python -X utf8 -m unittest discover -s tests -v

# 只跑某个模块 / 某个用例（tests 目录无 __init__.py，用 discover + -p / -k）
python -X utf8 -m unittest discover -s tests -p "test_web.py" -v
python -X utf8 -m unittest discover -s tests -k "manual_mask" -v

# 命令行调试（-v 输出 INFO/DEBUG 日志；--save-mask 导出掩码检查）
python -X utf8 -m watermark_remover photo.jpg -o out.jpg --save-mask mask.png -v
python -X utf8 -m watermark_remover photo.jpg --backend opencv --no-download

# 网页版调试（不自动开浏览器；改 Python 代码后需重启进程）
python -X utf8 -u -m watermark_remover.web --port 8000 --no-open --backend opencv --no-download -v

# 版本号
python -m watermark_remover --version
```

注意事项：

- **改 `web/static/index.html` 不需要重启服务**：`GET /` 通过 `send_from_directory` 每次请求实时读取文件，浏览器 F5 刷新即可；改任何 `.py` 需重启进程（服务未开启 reloader）。
- Web 端修复器是懒加载（`InpainterHolder`，首次 `/api/remove` 才创建），启动快；首次请求慢通常是正在下载/加载模型。
- 终端中文乱码时给 Python 加 `-X utf8`（Windows 控制台默认编码不是 UTF-8）。

## 3. 目录速览

```text
watermark_remover/            # 仓库根
├── watermark_remover/        # 包源码
│   ├── __init__.py           # __version__
│   ├── __main__.py           # python -m watermark_remover → cli.main()
│   ├── cli.py                # 参数解析、输出/掩码路径、批量调度、退出码
│   ├── config.py             # 全部可调参数（唯一放阈值/比例/常量改动的文件）
│   ├── detect.py             # 自动检测：笔画候选 → 连通块 → 字形 → 文本行 → 掩码
│   ├── pipeline.py           # remove_watermark()：区域/掩码解析 → 检测 → 合并矩形 → 修复
│   ├── inpaint.py            # OnnxLamaInpainter / OpenCvInpainter / create_inpainter()
│   ├── model_store.py        # 模型缓存与下载（.part、进度日志、errno）
│   ├── io_utils.py           # 读写与编解码（np.fromfile/tofile 兼容中文路径）
│   └── web/
│       ├── app.py            # Flask：GET /、POST /api/remove、InpainterHolder
│       ├── __main__.py       # python -m watermark_remover.web
│       └── static/index.html # 单文件前端（无构建、无外部依赖）
├── tests/
│   ├── test_detect.py        # 检测算法 + 流水线 + OpenCV 修复（22 项）
│   └── test_web.py           # Web 接口契约（18 项）
├── ARCHITECTURE.md           # 架构、算法流程、参数总表、接口约定
├── DEPLOY.md                 # 从 0 部署与运维
├── DEVELOPMENT.md            # 本文件
└── README.md                 # 功能与用法
```

分层与调用链详见 [ARCHITECTURE.md](ARCHITECTURE.md) 第 1~3 节：入口层（cli / web）→ 业务层（pipeline / detect / inpaint / model_store）→ 基础层（io_utils / config）。

## 4. 开发约定（必须遵守）

### 4.1 不准魔法数字

阈值、比例、核尺寸、文件名后缀、上传上限、默认地址端口等一律放 `watermark_remover/config.py`（Web 专属常量在 `web/app.py` 顶部，如 `MAX_UPLOAD_MB`、`DEFAULT_HOST`、`DEFAULT_PORT`）。代码里只允许**结构与协议类常量**，例如：

- `detect.py`：`_REGION_LEN = 4`、`_LAB_CHANNELS = 3`（维度）
- `io_utils.py`：`_JPEG_SUFFIXES = (".jpg", ".jpeg")`（后缀协议）
- `web/app.py`：`_MIME_BY_SUFFIX`（MIME 映射）
- `inpaint.py`：`_MODEL_OUTPUT_MAX_FLOAT = 1.5`（模型输出范围判据）
- `index.html`：`MIN_RECT_NORM`、`MIN_POINT_STEP` 等前端交互阈值（集中在 `<script>` 顶部）

调整检测/修复效果时只改 `config.py`，并同步 ARCHITECTURE 第 9 节参数表。

### 4.2 圈复杂度 ≤ 15

新逻辑拆成小函数（参考 `detect.py` 的 `_same_row` / `_local_color_delta` / `_line_bbox` 与 `inpaint.py` 的 `_axis_windows`），多用早返回，避免深层嵌套与超长条件表达式。

### 4.3 错误处理与日志

- **文件与网络操作失败必须打印 errno 原因，不得静默吞掉**：
  - 统一用 `io_utils.describe_os_error(exc)` → `"<原因> (errno=<n>)"`；
  - 下载场景用 `model_store._describe_download_error(exc)`；
  - 记录后按语义 `raise`（或包装为 `ValueError`/`RuntimeError`）。
- 可回退的失败（`auto` 后端缺 onnxruntime/模型）记 `warning` 后回退 OpenCV；不可恢复的继续抛出。
- 日志：`logger = logging.getLogger(__name__)`，文案中文；`-v` 打开 DEBUG。
- Web 异常映射：`ValueError` → 400 `{"error": "..."}`；其它异常 `logger.exception("处理图片失败")` → 500 `{"error": "处理失败: ..."}`；超过 30MB 由 413 处理器返回。
- 注释与 docstring 一律中文，风格与现有模块保持一致。

### 4.4 坐标、掩码与优先级约定

- 区域统一 `(x0, y0, x1, y1)` 原图像素坐标；越界用 `detect.clamp_region(region, shape)` 裁剪校验（空区域抛 `ValueError`）；比例换像素用 `detect.region_from_ratio()`。
- **切片先行后列**：区域 `(x0, y0, x1, y1)` 对应 `img[y0:y1, x0:x1]`，最容易写反。
- 掩码：`uint8`，`255` = 需要修复，`0` = 保持原样；外部掩码二值化阈值 `config.MASK_BINARY_THRESHOLD`（127）。
- 检测内部坐标：`_stroke_candidates()` 返回的 `raw`/`delta`/`dist` 是 ROI 局部坐标，必须配合 `offset=(rx0, ry0)` 使用；`_components()` 输出的连通块已换算为整图坐标；`_line_mask()` 通过交集切片把 ROI 贴回整图。
- 优先级：`Web/CLI 均为 mask > region > position`。`pipeline._resolve_search()` 中 `region` 优先且锚定固定 `ANCHOR_BOTTOM_RIGHT`；Web 存在合法 `mask` 时不再校验 `region`/`position`。
- 空掩码不是错误：`remove_watermark()` 记 warning 并返回原图拷贝；CLI 正常输出原图；Web 返回 200 + `X-Mask-Pixels: 0`，前端据此显示黄色警告并高亮「手动选区」。

### 4.5 精准修改、简洁优先

- 只改与需求相关的代码，不顺手重构相邻逻辑与无关注释。
- 不引入未要求的抽象/配置项/外部框架；前端保持单文件无构建。
- 改动行为必须配套测试与文档同步（见 6.7）。

## 5. 测试指南

### 5.1 测试分布（当前 40 项，全部通过）

| 文件 / 类 | 数量 | 覆盖内容 |
| --- | --- | --- |
| `tests/test_detect.py` `DetectMaskTest` | 17 | 黄布上半透明白字、白纸灰描边、浅底深色实心、绿底彩色（Lab 色度）、随机纹理不误检、贴边宽水印、亮斑/零散高光不误检、左上/左下/右上锚定、未知锚定抛错、`anywhere` 多行/空图、`region_from_ratio`、`clamp_region`、大字号 `cv2.putText` 紧凑行、噪声背景大字号不沿行蔓延 |
| `tests/test_detect.py` `PipelineTest` | 5 | `add_rectangles` 不修改入参、OpenCV 修复只改掩码像素、空掩码返回拷贝、`position=top-left`、`region` 优先于 `position` |
| `tests/test_web.py` `WebApiTest` | 18 | 首页可访问；PNG/JPEG 输出格式；缺 `image` 400；非法 `region`/`position` 400；`top-left` 定位；`region` 优先 `position`；手动 `mask` 精确修复像素数；空掩码/尺寸不符/非法数据/普通表单字段/空文件名/空内容 400；`mask` 优先且不校验 `region`/`position`；自动未命中 200 + `X-Mask-Pixels: 0`；非图片数据 400 |

### 5.2 测试约定

- **不依赖 LaMa 模型与网络**：Web 测试用 `create_app(backend="opencv", auto_download=False)` 的 `test_client()`；流水线测试直接传 `inpaint.OpenCvInpainter()`。
- **构造合成图**（复用 `test_detect.py` 的 `_draw_glyph_row` / `_draw_stroke_glyph_row`）时注意检测器硬性条件，否则用例会莫名「检测不到」：
  - 字形高度须在 `[GLYPH_HEIGHT_MIN_RATIO, GLYPH_HEIGHT_MAX_RATIO] × 图片短边`（1.5%~6.5%）；例如短边 300 时字高约 10~18px；
  - 一行至少 `LINE_MIN_GLYPHS`（2）个等高块、垂直居中对齐、间隙 ≤ `ROW_MAX_GAP_RATIO`（1.0）×较矮块高、行宽/高 ≥ `LINE_MIN_ASPECT`（1.5）；
  - 角落锚定：行到锚定两边的距离须 ≤ `ANCHOR_CORNER_MARGIN`（0.45）× 区域宽/高；测其他角落要传对应 `anchor` 与预设区域；
  - 随机数据固定种子（如 `np.random.default_rng(7)`），保证可复现。
- 用例命名 `test_<场景>_<预期>`；断言尽量贴近业务语义（如 `resp.headers["X-Mask-Pixels"] == "0"`、`np.all(mask[y0:y1, x0:x1] == 255)`、`np.array_equal(out[mask == 0], img[mask == 0])`）。
- 新增/调整检测阈值或算法后必须跑全量 40 项；新增 Web 字段/错误分支必须在 `test_web.py` 补契约用例。

### 5.3 调试与诊断手段

- `--save-mask mask.png`：导出检测掩码（uint8 0/255 的 PNG），人眼核对是否贴合水印、有无误伤。
- `-v`：查看关键日志——`定位到水印文本行: x=.. y=.. w=.. h=..（N 个字块）`、`全图扫描命中 N 条候选文本行，掩码面积 M 像素`、`未在区域 ... 内找到成行的水印文字`、`掩码为空：...`、`掩码面积: N 像素，使用后端: ...`。
- Web 响应头 `X-Mask-Pixels` 可直接判断命中像素数；`0` 表示自动检测未命中（返回原图）。
- 代码级快速验证：

  ```python
  from watermark_remover import io_utils, inpaint, pipeline

  img = io_utils.read_image_bgr("some_photo.jpg")   # 中文路径安全
  result, mask = pipeline.remove_watermark(
      img, inpaint.OpenCvInpainter(), position="bottom-right"
  )
  print(int((mask > 0).sum()))
  ```

- **读图/写图不要直接用 `cv2.imread` / `cv2.imwrite`**：Windows 中文路径下会失败；统一走 `io_utils.read_image_bgr()` / `write_image()`（内部 `np.fromfile` / `tofile` + `cv2.imdecode` / `imencode`）。
- PowerShell 控制台跑 Python 建议带 `-X utf8`；PowerShell 不支持 `&&`，命令连接用 `;`。

## 6. 常见修改场景 Checklist

### 6.1 调检测灵敏度（不改业务代码）

1. 只改 `watermark_remover/config.py`，对照 ARCHITECTURE 9.2 节的「说明 / 调整影响」；
2. 跑全量测试：`python -X utf8 -m unittest discover -s tests`；
3. 用真实图对比 `--save-mask` 输出；
4. 同步 ARCHITECTURE 9.2 参数表（若有新增参数）。

### 6.2 新增/修改水印位置预设

1. `config.py`：新增 `POSITION_*` 常量，并在 `POSITION_PRESETS` 增加 `{"ratio": (x0, y0, x1, y1), "anchor": ...}`（比例 0~1）；
2. 若需要新的锚定角落：在 `config.py` 增加 `ANCHOR_*`，并在 `detect.py` 的 `_ANCHORS`、`_corner_distance()`、`_near_corner()` 增加分支；
3. 前端 `web/static/index.html` 的 `#positionSelect` 增加 `<option>`（与预设名一致）；
4. CLI `--position` 的 choices 与 Web `_parse_position()` 均自动读取 `POSITION_PRESETS`，无需另行修改；
5. 测试：`test_detect.py` 加锚定检测用例、`test_web.py` 加 `position` 用例；同步 ARCHITECTURE 4.5 预设表与 README 参数说明。

### 6.3 新增修复后端

1. `inpaint.py`：新增 `BACKEND_XXX` 常量与实现类（提供 `name` 属性与 `inpaint(image_bgr, mask) -> ndarray`，**只允许修改掩码内像素**，掩码为空时返回 `image_bgr.copy()`）；
2. 在 `create_inpainter()` 增加分支（保持 `auto` 的 LaMa 优先 + 回退 OpenCV 逻辑不变）；
3. `--backend` 的 choices 在两处显式枚举：`cli.py` 的 `build_parser()` 与 `web/__main__.py` 的 `build_parser()`（`[inpaint.BACKEND_AUTO, inpaint.BACKEND_LAMA, inpaint.BACKEND_OPENCV]`），都要加入新常量；
4. 测试参考 `test_opencv_inpainter_only_touches_masked_area`（只改掩码内像素、形状不变、空掩码拷贝）；
5. 同步 README、ARCHITECTURE（6、9.3 节）与 DEPLOY 启动参数表。

### 6.4 修改 Web 接口

1. `web/app.py`：解析函数 `_parse_region` / `_parse_position` / `_parse_mask` 与主流程 `_remove_and_respond()`；非法输入抛 `ValueError`（自动映射 400），不要在解析函数里直接拼响应；
2. 若改动响应头或下载文件名，同步 `index.html` 的 `sendProcess()`（读取 `X-Mask-Pixels`、生成 `<base>_no_watermark.<后缀>`）与 `renderMaskBlob()`（`mask` 字段上传格式）；
3. 在 `tests/test_web.py` 补 200 与 400 契约用例；
4. 同步 README「网页版接口」、DEPLOY「接口说明」、ARCHITECTURE 3.2 节。

### 6.5 修改前端（`web/static/index.html`）

- 单文件结构：`:root` 变量与 CSS → HTML 骨架（`#dropZone`、高级选项、`#statusBar`、`#resultArea`/`#selectCanvas`）→ 原生 JS；无构建步骤、无外部依赖，不需要重启服务，F5 即可生效。
- 必须保留的机制：
  - **请求竞态**：`requestSeq` 全局递增；`sendProcess()` 仅在 `seq === requestSeq && currentFile` 时更新界面；换图/重置会递增序号作废旧请求；
  - **画布坐标**：`canvasGeometry()` 按 `object-fit: contain` 的实际显示区域计算缩放偏移，`eventToNorm()` 得 0~1 归一化坐标；`redrawSelection()` 按 `devicePixelRatio` 放大 backing store 并用 `setTransform` 缩放坐标系（HiDPI 清晰）；
  - **Pointer 事件**：只处理主指针主键（`e.button === 0`），`pointerup` 才提交形状（小于 `MIN_RECT_NORM` 视为误触），`pointercancel` 丢弃半成品；
  - **手动选区上传**：`renderMaskBlob()` 用原图尺寸 canvas 黑底白形状生成 PNG（框选=实心矩形，涂抹=圆头粗线/圆点），以 `mask` 字段随 `image` POST；
  - **空掩码提示**：`X-Mask-Pixels === "0"` → `showStatus(..., isWarn=true)` 并给 `#manualToggleBtn` 加 `.attn`；开启手动选区（`setManualMode(true)`）与换图（`processFile`）会移除 `.attn`。
- 改完 `<script>` 后建议把脚本内容抽出保存临时 `.js`，用 `node --check temp.js` 校验语法（用完删除），并在浏览器实测：自动处理、空掩码警告、手动选区（框选/涂抹/撤销/清空/去除所选）、换图与重置。

### 6.6 修改检测算法（`detect.py`）

- 流程与各函数职责见 ARCHITECTURE 第 4 节；修改前先明确改动位于哪一步（笔画候选 / 连通块 / 字形过滤 / 成行 / 位置筛选 / 成掩码）。
- 必须维持的不变量：
  - `detect_mask(image_bgr, region, anchor)` 返回**整图尺寸**的 `uint8` 掩码（0/255）；未命中返回全 0，不抛异常；非法 `anchor` 先抛 `ValueError`；
  - `raw`/`delta`/`dist` 为 ROI 局部坐标，返回与传递时带 `offset=(rx0, ry0)`；`comps` 为整图坐标；
  - `_median_bg_kernel(shape)` 必须返回奇数；`_stroke_candidates()` 只在 `region` 的 band 内产生候选（ROI 外扩只为背景估计一致性）；
  - 新阈值/比例一律进 `config.py`；新增辅助函数保持圈复杂度 ≤ 15；
  - 保留关键中文日志（未成行 / 定位到的行 / anywhere 命中条数），它们是对外排障依据。
- 回归：全量 40 项测试 + 用真实图跑 `--save-mask` 确认不误伤背景（特别是 `anywhere` 与噪声纹理图）。

### 6.7 文档与版本同步

- 版本号两处同步修改：`watermark_remover/__init__.py` 的 `__version__` 与 `pyproject.toml` 的 `version`（当前 1.4.0）；DEPLOY 顶部「当前版本」同步。
- 行为/参数/接口变更时按下表更新文档：

| 变更类型 | README | ARCHITECTURE | DEPLOY | DEVELOPMENT |
| --- | --- | --- | --- | --- |
| 新增/调整检测参数 | 参数说明（如涉及） | 9.2 参数表 | — | — |
| 新增位置预设 / 后端 | 参数表、使用建议 | 4.5 预设表、6 节、9 节 | 启动参数表 | 6.2 / 6.3 |
| Web 接口变化 | 网页版接口 | 3.2 接口表 | 接口说明、排查表 | 6.4 |
| 前端交互变化 | 页面支持说明 | 8 节 | 页面使用 | 6.5 |
| 测试增删 | 运行测试（数量） | 2 节目录注释 | 6 部署后验证（数量） | 5.1 测试分布 |
| 部署/依赖变化 | 安装 | — | 全文 | 1 依赖说明 |

## 7. 注意事项与常见坑

- **Windows 中文路径**：`cv2.imread` / `cv2.imwrite` 会失败，统一走 `io_utils`（`np.fromfile` + `cv2.imdecode` / `tofile`）。
- **PowerShell**：不支持 `&&`，用 `;`；终端输出中文加 `-X utf8`。
- **模块依赖方向**：`cli` / `web` → `pipeline` / `inpaint` → `detect` / `model_store` / `io_utils` → `config`，基础层不反向依赖 `web` / `flask`。
- **Web 懒加载**：`InpainterHolder` 线程安全且首次请求才创建修复器；`auto` 模式缺少 onnxruntime 或模型时会 warning 并回退 OpenCV，不会让服务起不来。
- **模型下载**：先写 `<目标>.part`，成功后 `os.replace`；失败按 `DEFAULT_MODEL_URLS` 依次重试；`.gitignore` 已忽略 `*.part`、`*.onnx`。
- **检测能力边界**：启发式检测依赖「同向色差 + 独立字形块 + 水平成行」，水印与复杂纹理粘连（毛绒、褶皱）、超大字/超小字、竖排/单字/logo/艺术字可能漏检；兜底用位置预设、`anywhere`、`--region`、`--rect`、`--mask` 或网页版手动选区（详见 ARCHITECTURE 第 11 节）。
- **`anywhere` 副作用**：会修复全图所有成行文字，照片自带招牌/字幕可能被误伤。
- **LaMa 行为**：固定 512×512 窗口推理，仅回填掩码内像素；掩码越大越依赖模型想象，排查时优先缩小掩码。
- **仓库卫生**：临时脚本、调试图片、导出掩码不要留在仓库根目录（`.gitignore` 已忽略 `__pycache__/`、`*.pyc`、`.venv/`、`*.onnx`、`*.part`、`output/` 等）。

## 8. 提交前检查清单

- [ ] 全量测试通过：`python -X utf8 -m unittest discover -s tests`（当前 40 项 OK）
- [ ] 无新增魔法数字：阈值/比例集中在 `config.py`（或前端脚本顶部常量）
- [ ] 新增函数圈复杂度 ≤ 15；文件/网络错误日志包含 errno 原因
- [ ] 改 UI：浏览器实测自动处理、空掩码警告、手动选区全流程
- [ ] 文档同步：README / ARCHITECTURE / DEPLOY / DEVELOPMENT（按 6.7 表格）
- [ ] `git status` 无临时产物；`git diff` 只包含预期改动
