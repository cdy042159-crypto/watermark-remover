# 部署文档（从 0 到 1）

本文档说明如何在一台新机器上从零部署并启动 `watermark-remover`（网页版 + 命令行版），以及日常运维与排查方法。

- 项目路径示例：`e:\code\watermark_remover`（Windows），Linux 以 `/opt/watermark_remover` 为例
- 当前版本：1.4.0
- 默认端口：`8000`

---

## 0. 部署前检查清单

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10/11 或 Linux（macOS 同理） |
| Python | 3.9 及以上（实测 3.12） |
| CPU / 内存 | 普通 CPU 即可；建议内存 ≥ 4GB（加载 LaMa 模型约需 1GB） |
| 磁盘空间 | 约 1.5GB（依赖约 1GB + 模型 208MB） |
| 网络 | 首次运行需联网下载模型（约 208MB）；之后可完全离线使用 |
| 端口 | 8000（可改） |

---

## 1. 安装 Python

- Windows：到 python.org 下载安装 Python 3.9+，安装时勾选 **Add python.exe to PATH**。
- Linux：`sudo apt install python3 python3-pip python3-venv`

验证（Windows 下若 `python` 不可用，尝试 `py` 或 `python3`）：

```powershell
python --version
```

---

## 2. 准备项目代码

方式 A：拷贝项目目录（把 `watermark_remover` 整个文件夹放到目标机器的目标位置）：

```powershell
# 目标目录示例
e:\code\watermark_remover
```

方式 B（推荐）：从 GitHub 克隆：

```powershell
git clone https://github.com/cdy042159-crypto/watermark-remover.git e:\code\watermark_remover
```

项目根目录应包含：

```
watermark_remover\
├── watermark_remover\        # 包源码（含 web\ 网页版）
├── tests\                    # 单元测试
├── requirements.txt          # 依赖清单
├── pyproject.toml            # 可选安装配置
├── README.md                 # 使用说明
├── DEPLOY.md                 # 本文档
├── ARCHITECTURE.md           # 架构说明（算法流程、参数总表、接口约定）
├── DEVELOPMENT.md            # 开发指南（环境、约定、测试与扩展）
└── LICENSE                   # MIT 开源协议
```

---

## 3. 创建虚拟环境并安装依赖（推荐）

虚拟环境可以把依赖隔离在项目内，避免污染系统 Python。

### Windows PowerShell

```powershell
cd e:\code\watermark_remover
python -m venv .venv
.\.venv\Scripts\Activate.ps1     # 若提示禁止执行脚本：Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Linux

```bash
cd /opt/watermark_remover
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

依赖说明（`requirements.txt`）：

| 包 | 用途 |
| --- | --- |
| `numpy` | 数组计算 |
| `opencv-python-headless` | 图片读写、水印检测、OpenCV 回退修复 |
| `onnxruntime` | 运行 LaMa ONNX 模型（主修复后端） |
| `flask` | 网页版后端服务 |

可选：把项目安装为命令（之后可直接用 `watermark-remover` / `watermark-remover-web`）：

```powershell
pip install -e .
```

---

## 4. 准备 LaMa 模型（208MB）

### 方式 A：自动下载（默认）

无需任何操作。首次调用修复功能时会自动下载到：

- Windows：`C:\Users\<用户名>\.cache\watermark_remover\lama_fp32.onnx`
- Linux：`~/.cache/watermark_remover/lama_fp32.onnx`

下载顺序：先 `hf-mirror.com`，失败再 `huggingface.co`（见 `watermark_remover/config.py` 的 `DEFAULT_MODEL_URLS`）。

> 网页版是**懒加载**：服务启动时不下载、不加载模型，第一次上传图片时才下载并加载（可能等十几秒到几分钟，取决于网速），之后每次处理只需几秒。

### 方式 B：手动下载（离线/内网机器）

先在有网的机器下载：

```powershell
curl.exe -L -o lama_fp32.onnx https://hf-mirror.com/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx
```

拷贝到目标机器后放到默认缓存路径，或启动时用 `--model` 指定：

```powershell
# 放到默认缓存路径（推荐）
mkdir %USERPROFILE%\.cache\watermark_remover
copy lama_fp32.onnx %USERPROFILE%\.cache\watermark_remover\lama_fp32.onnx

# 或者启动时显式指定
python -m watermark_remover.web --model D:\models\lama_fp32.onnx
```

### 方式 C：不下载模型（仅 OpenCV 回退）

没有模型时可用 `--backend opencv --no-download`，能跑通但纹理修复效果明显差于 LaMa，仅作应急。

---

## 5. 启动网页版

```powershell
cd e:\code\watermark_remover
python -m watermark_remover.web
```

启动成功后终端输出：

```
INFO: 网页版已启动: http://127.0.0.1:8000 （上传上限 30MB，Ctrl+C 退出）
 * Running on http://127.0.0.1:8000
```

默认会自动打开浏览器访问 `http://127.0.0.1:8000`。停止服务：该终端按 `Ctrl + C`。

### 启动参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--host` | `127.0.0.1` | 监听地址；局域网/其他机器访问改为 `0.0.0.0` |
| `--port` | `8000` | 监听端口；被占用时换一个，如 `8080` |
| `--backend` | `auto` | 修复后端：`auto`（优先 LaMa 失败回退 OpenCV）/ `lama` / `opencv` |
| `--model` | 缓存路径 | 手动指定 LaMa ONNX 模型路径 |
| `--no-download` | 关 | 禁止自动下载模型（离线环境配合手动放好的模型使用） |
| `--no-open` | 关 | 启动后不自动打开浏览器（服务器/后台运行时用） |
| `-v, --verbose` | 关 | 输出调试日志 |

常用示例：

```powershell
# 换端口、不自动开浏览器
python -m watermark_remover.web --port 8080 --no-open

# 允许局域网其他机器访问
python -m watermark_remover.web --host 0.0.0.0 --port 8000 --no-open
```

### 页面使用

1. 点击/拖拽/`Ctrl+V` 粘贴图片；
2. 自动上传后端处理，页面并排显示「原图」与「处理结果」；
3. 点「下载处理结果」保存（文件名 `<原名>_no_watermark.<后缀>`）；
4. 「高级选项」里可选「水印位置」（右下角/左下角/右上角/左上角/全图扫描/自定义区域）；选「自定义区域」时必须填 `x0,y0,x1,y1`（检测锚定该区域右下角，未填会提示错误）；
5. 自动检测未命中时，状态栏会变黄提示「未检测到水印（修复 0 像素）」并高亮「手动选区」；此时点原图下方的「手动选区」：用「框选」拖拽矩形或用「涂抹」按住描画水印（笔刷大小可调，支持撤销/清空），点「去除所选」按选区精确修复（适合彩色 logo、贴纸、艺术字等任意水印）。

### 接口说明（便于脚本/第三方调用）

| 接口 | 说明 |
| --- | --- |
| `GET /` | 单页前端 |
| `POST /api/remove` | `multipart/form-data`：`image` 图片文件（必填），`mask` 手动选区掩码图片（与图片同尺寸，白色 = 需要修复，可选，给出时跳过自动检测并忽略 `region`/`position`；空掩码/尺寸不符/非法图片/普通文本字段/空文件名返回 400），`position` 水印位置（`bottom-right` 默认 / `bottom-left` / `top-right` / `top-left` / `anywhere` 全图扫描，可选），`region` 区域 `x0,y0,x1,y1`（可选，优先于 `position`；非法 `position` 返回 400）。优先级 `mask > region > position`。成功返回图片字节流（PNG 输入返回 PNG，其余 JPEG），响应头 `X-Mask-Pixels` 为修复像素数（未检测到水印时返回原图且为 `0`，网页端会以警告提示换位置/全图扫描/手动选区）；失败返回 JSON `{"error":"..."}`（400/413/500） |

---

## 6. 部署后验证

按顺序执行，全部通过即部署成功：

```powershell
cd e:\code\watermark_remover

# 1) 单元测试（40 项，不依赖模型）
python -m unittest discover -s tests

# 2) 首页可访问（应输出 200）
curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:8000/

# 3) 接口上传测试（准备一张带水印的图片 test.jpg；首次请求会下载/加载模型，需等待）
curl.exe -F "image=@test.jpg" http://127.0.0.1:8000/api/remove -o result.jpg -w "%{http_code}"

# 4) 打开浏览器人工确认：原图有处理前水印，result.jpg 水印已去除
```

---

## 7. 后台运行与开机自启（可选）

### Windows：后台运行

```powershell
Start-Process -FilePath "python" `
  -ArgumentList "-m","watermark_remover.web","--no-open" `
  -WorkingDirectory "e:\code\watermark_remover" `
  -WindowStyle Hidden
```

停止：`Ctrl+C`（前台运行时），或任务管理器结束对应 python 进程；也可用：

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*watermark_remover.web*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

开机自启：任务计划程序 → 创建基本任务 → 触发器「登录时」→ 操作「启动程序」：
程序 `python`，参数 `-m watermark_remover.web --no-open`，起始于 `e:\code\watermark_remover`。

### Linux：systemd 服务

创建 `/etc/systemd/system/watermark-remover.service`：

```ini
[Unit]
Description=Watermark Remover Web
After=network.target

[Service]
WorkingDirectory=/opt/watermark_remover
ExecStart=/opt/watermark_remover/.venv/bin/python -m watermark_remover.web --host 0.0.0.0 --port 8000 --no-open
Restart=on-failure
User=www-data

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now watermark-remover
sudo systemctl status watermark-remover
```

### 多人/生产环境（可选）

Flask 自带服务器仅推荐本机或内网小规模使用。若需更稳的生产服务，可安装 `waitress` 单进程托管（模型占内存，不要开多进程）：

```powershell
pip install waitress
waitress-serve --listen=0.0.0.0:8000 --threads=4 --call watermark_remover.web.app:create_app
```

> 注意：`--call watermark_remover.web.app:create_app` 使用默认参数（auto 后端、模型缓存路径）。

---

## 8. 命令行版（不使用浏览器时）

```powershell
cd e:\code\watermark_remover

# 单张：默认输出 <原名>_no_watermark.<后缀>
python -m watermark_remover "D:\photo.jpg" -o "D:\photo_clean.jpg"

# 批量输出到目录
python -m watermark_remover a.jpg b.jpg -o "D:\out_dir"

# 指定检测区域 / 导出掩码
python -m watermark_remover photo.jpg --region 1467,1208,1706,1261 --save-mask mask.png

# 水印不在右下角 / 位置不确定
python -m watermark_remover photo.jpg --position top-left
python -m watermark_remover photo.jpg --position anywhere
```

完整参数见 `README.md`。

---

## 9. 常见问题排查

| 现象 | 原因与解决 |
| --- | --- |
| `'python' 不是内部或外部命令` | Python 未加入 PATH；改用 `py`，或重装时勾选 Add to PATH |
| 端口被占用（`OSError: [Errno 10048]` / `Address already in use`） | 换端口：`--port 8080`，或先停掉占用 8000 的旧进程 |
| 启动网页正常，但上传后报错「处理失败: ...」 | 多为模型下载/加载失败，看终端日志里的 errno 原因；网络问题可按「4. 方式 B」手动放模型，或临时加 `--backend opencv` |
| 模型下载很慢或超时 | 用方式 B 手动下载后放到 `~/.cache/watermark_remover/lama_fp32.onnx`；或 `--no-download` + 本地模型路径 |
| 上传返回 413 | 图片超过 30MB；压缩图片或调整 `watermark_remover/web/app.py` 的 `MAX_UPLOAD_MB` |
| 处理时报错「无法解码图片数据」 | 文件不是图片或格式不受支持（支持 JPG/PNG/WebP/BMP 等 OpenCV 可解码格式） |
| 终端日志提示「LaMa 后端不可用，回退到 OpenCV」 | onnxruntime 未装或模型不可用；`pip install onnxruntime` 或手动放模型 |
| 上传后等很久才有结果 | 首次请求正在下载/加载模型，属正常；之后每次仅数秒。可先看终端日志确认进度 |
| 局域网其他机器打不开 | 用 `--host 0.0.0.0` 启动，并放行系统防火墙的对应端口 |
| 水印没去干净或没检测到 | 网页端状态栏黄色提示「未检测到水印（修复 0 像素）」即自动检测未命中。自动检测已支持深色/彩色/实心/描边文字，若仍遗漏：按水印位置选 `--position top-left` 等，或 `--position anywhere` 全图扫描（可能误伤图中其他文字）；也可用 `--region x0,y0,x1,y1` / `--region-ratio 0.8,0.9,1,1` 精确框选；网页版可用「手动选区」框选/涂抹后点「去除所选」，命令行用 `--rect`/`--mask` 兜底 |
| 手动选区提示「掩码为空」或「掩码尺寸…不一致」 | 需先在原图上框选/涂抹至少一处区域再点「去除所选」；尺寸不一致说明上传图片与画布不匹配，刷新页面重新上传即可 |

---

## 10. 升级与清理

- **升级代码**：`git pull` 拉取最新代码（或替换 `watermark_remover\` 源码）后重启服务即可；如依赖清单变化，重新 `pip install -r requirements.txt`。
- **模型缓存**：`~/.cache/watermark_remover/lama_fp32.onnx`；删除后下次请求会自动重新下载。
- **临时产物**：项目下 `__pycache__\`、`*.pyc` 可随时删除；`.gitignore` 已忽略。
