# 3DGS Scene Studio Lite

一套在本地运行的 **3D Gaussian Splatting（3DGS）** 小工具：用浏览器上传多视角照片，后台自动完成相机估计与训练，最后在网页里交互查看导出的 `.ply` 模型。

![应用界面](img.png)

---

## 这个项目是做什么的？

### 背景：从照片到可旋转的 3D

**3D Gaussian Splatting** 是一种神经渲染方法：不建传统三角网格，而是用大量带颜色、透明度、朝向的 **3D 高斯椭球（splat）** 表示场景。训练完成后，从任意角度「渲染」这些高斯，就能得到与输入照片一致的观感，并支持实时旋转、缩放。

典型用途：

- 小物体/静物扫描（手办、产品、家具）
- 快速验证「照片能不能重建出像样的 3D」
- 本地 demo，不依赖云端训练平台

### 本项目的定位

**Lite** 表示刻意做轻量：

| 有 | 无（需自行扩展） |
|----|------------------|
| 上传 → 排队训练 → 查看 PLY | 用户登录、多租户 |
| 对接 COLMAP + Nerfstudio `splatfacto` | 分布式训练集群 |
| 内置椅子样例相机参数 | 在线支付、模型市场 |
| 浏览器 Gaussian / 点云双模式查看 | 视频输入、AR 导出 |

一句话：**把「多张照片 → 3DGS 模型 → 网页预览」串成一条本地流水线。**

### 技术栈

| 层级 | 技术 |
|------|------|
| Web 服务 | Python 3.10+、FastAPI、Uvicorn |
| 训练 | PowerShell 编排、COLMAP、Nerfstudio（`ns-process-data` / `ns-train` / `ns-export`） |
| 前端 | 原生 HTML/CSS/JS、`@mkkellogg/gaussian-splats-3d`、Three.js 点云回退 |
| 存储 | 本地磁盘（`data/`），任务状态在内存中 |

---

## 端到端流程

```mermaid
sequenceDiagram
    participant U as 浏览器
    participant API as FastAPI (main.py)
    participant TM as TaskManager
    participant PS as train_pipeline.ps1
    participant COL as COLMAP / transforms
    participant NS as Nerfstudio
    participant FS as data/

    U->>API: POST /upload (多张 JPG)
    API->>FS: 写入 uploads/{task_id}/
    API->>API: 样例匹配 → 可选附加 transforms.json
    API->>TM: create_task(task_id)
    API-->>U: task_id, status=pending

    loop 轮询
        U->>API: GET /status/{task_id}
        API-->>U: pending / running / done / failed
    end

    TM->>PS: subprocess 启动训练
    alt 真实照片
        PS->>COL: ns-process-data (COLMAP SfM)
        COL->>FS: output/.../ns_data/transforms.json
    else 椅子样例 / 自带 transforms
        PS->>FS: 复制预计算 transforms.json
    end
    PS->>NS: ns-train splatfacto
    NS->>FS: output/.../ns_output/
    PS->>NS: ns-export gaussian-splat
    NS->>FS: static/models/{task_id}.ply

  TM-->>U: status=done, ply_url

    U->>API: GET /scene/{task_id}
    U->>FS: 加载 /models/{task_id}.ply
    U->>U: Gaussian Splat 或点云渲染
```

---

## 代码结构与职责

```text
3DGS Scene Studio Lite/
├── main.py                 # FastAPI 入口：上传、状态、静态资源挂载
├── app/
│   ├── config.py           # 从 .env 读取 DATA_ROOT、队列上限等
│   ├── models.py           # Pydantic：TaskRecord、UploadResponse
│   ├── task_manager.py     # 内存任务队列 + 后台线程调训练脚本
│   ├── sample_profiles.py  # 内置样例图集自动挂 transforms.json
│   └── train_stub.py       # USE_TRAIN_STUB=1 时的假训练（演示用）
├── static/app/
│   ├── index.html          # 上传 / 进度 / 查看器三页 UI
│   ├── app.js              # 上传、轮询、PLY 解析、Gaussian/点云渲染
│   └── vendor/             # 本地 Gaussian Splat 库（CDN 回退）
├── scripts/
│   ├── train_pipeline.ps1  # 核心：COLMAP → 训练 → 导出 PLY
│   ├── ns_*_wrapper.py     # 修补 COLMAP 4.x 参数、PATH 注入
│   ├── cleanup_data.ps1    # 清理 uploads/output/logs/cache
│   ├── download_sample_images.py      # 从 HF 拉 Nerfstudio 官方样例图
│   └── generate_chair_sample_images.py # 生成合成椅子样例 + 相机 JSON
├── samples/
│   └── chair_closeup/      # 椅子样例 profile + transforms（随仓库提交）
└── data/                   # 运行时数据（默认 .gitignore）
```

### `main.py` — Web 层

1. **`POST /upload`**  
   - 为每个任务生成 `task_id`，图片统一转 **JPEG**（Pillow，`quality=92`），写入 `data/uploads/{task_id}/`。  
   - 可选接收 `transforms.json`；也可由 `try_attach_bundle_transforms()` 根据文件名自动挂载。  
   - 校验张数（3–200）、单张大小，然后 `task_manager.create_task()`。

2. **`GET /status/{task_id}`**  
   - 返回内存中的 `TaskRecord`（`pending` / `running` / `done` / `failed`）。  
   - 服务重启后内存丢失：若 `data/static/models/{task_id}.ply` 仍存在，仍返回 `done`（便于直接打开旧链接）。

3. **`GET /scene/{task_id}`**  
   - 重定向到 `/app/?task_id=...` 查看页。

4. **`GET /runtime-check`**  
   - 检查 `.env` 里 COLMAP、ffmpeg、Nerfstudio 可执行文件是否存在。

### `app/task_manager.py` — 任务调度

- **内存状态**：`dict[task_id → TaskRecord]`，不持久化到数据库。  
- **队列**：`deque` 记录 pending 顺序；`Queue` 喂给 worker 线程。  
- **并发**：`MAX_CONCURRENT_TRAIN` 决定启动几个 worker（默认 1，即串行训练）。  
- **执行训练**：`subprocess` 调用 `TRAIN_SCRIPT_PATH`（默认 `train_pipeline.ps1 {task_id}`），stdout/stderr 写入 `data/logs/{task_id}.log`。  
- **失败文案**：解析日志关键字，返回中文提示（COLMAP 过低、ffmpeg 解码失败、transforms BOM 等）。

### `app/sample_profiles.py` — 样例自动匹配

- 扫描 `samples/*/profile.json` + `transforms.json`。  
- 当前内置 **`chair_closeup`**：恰好 100 张、文件名 `frame_00001` … `frame_00100` 时，自动复制 `samples/chair_closeup/transforms.json` 到上传目录。  
- **用户无需每次上传 transforms.json**；训练脚本里也有相同规则的兜底。

### `scripts/train_pipeline.ps1` — 训练流水线

对单个 `TaskId` 依次执行：

| 步骤 | 命令 / 逻辑 | 输出 |
|------|-------------|------|
| 1. 准备数据 | 若有 `transforms.json` → 复制图片到 `ns_data/images/` 并写入 JSON；否则 `ns-process-data images`（COLMAP） | `output/{id}/ns_data/` |
| 2. 质量门控 | 匹配帧数 &lt; 阈值则失败（可配 `NS_MIN_MATCHED_IMAGES` / `NS_MIN_MATCHED_RATIO`） | — |
| 3. 训练 | `ns-train splatfacto`，默认 15000 iter | `output/{id}/ns_output/` |
| 4. 导出 | `ns-export gaussian-splat` | `output/{id}/ns_export/*.ply` |
| 5. 发布 | 复制最新 `.ply` → `data/static/models/{id}.ply` | 供 `/models/` 访问 |

依赖通过 `.env` 注入：`COLMAP_PATH`、`FFMPEG_PATH`、`NS_*_PATH` 等。  
`ns_process_data_wrapper.py` 会修补 COLMAP 4.x 与 Nerfstudio 1.1.5 的 GPU 参数名差异。

### `static/app/app.js` — 前端查看器

1. 上传完成后每 2s 轮询 `/status/{task_id}`。  
2. `done` 时加载 `/models/{task_id}.ply`。  
3. **优先 Gaussian Splat**（`@mkkellogg/gaussian-splats-3d`）：Nerfstudio 导出为 **z-up**，查看器会设 `verticalAxis: 'z'`。  
4. 失败则回退 **Three.js 点云**（解析 PLY 顶点颜色，按需降采样至约 40 万点）。  
5. 底部状态栏显示当前渲染模式、splat/点数量。

---

## 数据目录说明

```text
data/
├── uploads/{task_id}/           # 用户上传的 JPG（+ 可选 transforms.json）
├── output/{task_id}/
│   ├── ns_data/                 # transforms.json + images/（Nerfstudio 数据集）
│   ├── ns_output/               # 训练 checkpoint、config.yml
│   └── ns_export/               # 导出中间 PLY
├── static/models/{task_id}.ply  # 最终对外模型（静态文件服务）
├── logs/{task_id}.log           # 训练完整日志
└── cache/                       # PyTorch 扩展等缓存
```

`samples/` 在仓库内，**不**放在 `data/` 下：只存样例匹配规则与相机 JSON，不存 100 张大图。

---

## 文件与路径说明

### 仓库内：应提交 vs 忽略

| 路径 | 提交 Git | 约体积 | 说明 |
|------|----------|--------|------|
| `main.py`、`app/`、`static/`、`scripts/` | ✅ | ~2 MB | 应用与训练脚本源码 |
| `samples/chair_closeup/` | ✅ | ~0.1 MB | 椅子样例 `profile.json` + `transforms.json` |
| `README.md`、`img.png` | ✅ | ~1 MB | 文档与界面截图 |
| `.env.example` | ✅ | 极小 | 环境变量模板 |
| `.env` | ❌ | 极小 | **本机路径**，见 `.gitignore` |
| `.venv/`、`.venv1/` | ❌ | ~5–6 GB | PyTorch + Nerfstudio，本地 `pip` 安装 |
| `tools/` | ❌ | 可达数十 GB | CUDA 安装包等，**禁止入库** |
| `data/` | ❌ | 视训练次数 | 上传、中间结果、`.ply`、日志 |
| `.idea/` | ❌ | 极小 | IDE 配置 |

完整忽略列表见根目录 **[`.gitignore`](.gitignore)**。

### 仓库内：`data/` 运行时路径（均在 `DATA_ROOT`，默认 `./data`）

| 路径 | 内容 |
|------|------|
| `data/uploads/{task_id}/` | 上传 JPG、`transforms.json`（若有） |
| `data/output/{task_id}/ns_data/` | COLMAP / 合成数据集 |
| `data/output/{task_id}/ns_output/` | 训练 checkpoint、`config.yml` |
| `data/output/{task_id}/ns_export/` | 导出中间 PLY |
| `data/static/models/{task_id}.ply` | **最终模型**（浏览器 `/models/` 访问） |
| `data/logs/{task_id}.log` | 训练完整日志 |
| `data/cache/torch_extensions/` | PyTorch 扩展编译缓存（`TORCH_EXTENSIONS_DIR`） |
| `data/server_*.log`、`data/tmp_*`、`data/verify_*.png` | 调试残留，可删 |

### 仓库外：样例图片（不纳入 Git）

脚本默认输出到 **`G:\测试中\`**（本机任意盘符均可，改脚本内路径即可）：

| 文件夹 | 说明 |
|--------|------|
| `00_推荐_poster_原图JPG_100张` | Nerfstudio 官方 poster 样例 |
| `01_dozer_原图JPG_100张` | 推土机样例 |
| `02_redwoods2_高清JPG_100张` | 场景样例 |
| `04_椅子特写_推荐JPG_100张` | 合成椅子（100 张 JPG；相机 JSON 在 `samples/chair_closeup/`） |

生成命令：

```powershell
.\.venv\Scripts\python.exe scripts\download_sample_images.py
.\.venv\Scripts\python.exe scripts\generate_chair_sample_images.py
```

### 磁盘占用与清理

| 目录 | 约体积 | 能否删除 |
|------|--------|----------|
| `.venv/` | ~5–6 GB | 可删后重装依赖；**删后无法训练直到重装** |
| `data/static/models/*.ply` | 数十～数百 MB/个 | 可随时删（旧场景链接失效） |
| `data/uploads/`、`data/output/`、`data/logs/`、`data/cache/` | 不定 | 用 `scripts/cleanup_data.ps1` |

```powershell
# 保留 .ply，清上传/中间结果/日志/缓存
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\cleanup_data.ps1 -KeepModels

# 含 .ply 全部清理
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\cleanup_data.ps1
```

仅打包源码：复制仓库时排除 `.venv/`、`data/`、`tools/`、`.env`（见 `.gitignore`）。

---

## 快速开始

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
# 编辑 .env：填写 COLMAP_PATH、FFMPEG_PATH、NS_*_PATH
.\.venv\Scripts\python main.py
```

- 应用：<http://127.0.0.1:8000/app/>  
- API 文档：<http://127.0.0.1:8000/docs>  
- 环境检查：<http://127.0.0.1:8000/runtime-check>

**注意**：还需在虚拟环境中安装 Nerfstudio 及 CUDA 版 PyTorch（见 Nerfstudio 官方文档）；`requirements.txt` 仅包含 Web 服务依赖。

---

## 上传与样例图

| 来源 | 张数 | transforms.json |
|------|------|-----------------|
| 自己拍摄 | 3–200 | 不需要（COLMAP 估计位姿） |
| `G:\测试中\00_推荐_poster_原图JPG_100张` | 100 | 不需要 |
| `G:\测试中\04_椅子特写_推荐JPG_100张` | 100 张 `frame_*.jpg` | **自动**（`samples/chair_closeup/`） |

拍摄建议：环绕目标一圈、相邻照片约 **70% 重叠**、避免严重模糊与曝光剧烈变化。

生成 / 更新样例图：

```powershell
.\.venv\Scripts\python.exe scripts\download_sample_images.py
.\.venv\Scripts\python.exe scripts\generate_chair_sample_images.py
```

后者会同步更新 `samples/chair_closeup/transforms.json`。

---

## 环境变量与外部工具路径（`.env`）

复制模板并编辑（**不要提交 `.env`**）：

```powershell
copy .env.example .env
```

### 应用与数据

| 变量 | 默认 | 说明 |
|------|------|------|
| `DATA_ROOT` | `./data` | 数据根目录，见上文 `data/` 子路径 |
| `TRAIN_SCRIPT_PATH` | 空 | 训练入口，推荐 `./scripts/train_pipeline.ps1` |
| `USE_TRAIN_STUB` | `0` | `1` = 演示 stub，不跑 COLMAP/Nerfstudio |
| `MAX_CONCURRENT_TRAIN` | `1` | 并行训练任务数 |
| `MAX_PENDING_QUEUE` | `10` | 排队上限 |
| `MIN_IMAGES_PER_TASK` | `3` | 最少上传张数 |
| `MAX_IMAGES_PER_TASK` | `200` | 最多上传张数 |
| `MAX_IMAGE_MB` | `20` | 单张图片上限（MB） |
| `APP_HOST` | `127.0.0.1` | Web 监听地址（`main.py`） |
| `APP_PORT` | `8000` | Web 端口 |
| `APP_RELOAD` | `0` | `1` 开启热重载 |

### 外部可执行文件（Windows 示例路径）

训练前在 `.env` 中配置（或通过 `GET /runtime-check` 检查是否存在）：

| 变量 | 典型路径示例 | 用途 |
|------|----------------|------|
| `COLMAP_PATH` | `G:\软件\colmap-x64-windows-cuda\bin\colmap.exe` | 相机位姿估计 |
| `FFMPEG_PATH` | `G:\path\to\ffmpeg.exe` | `ns-process-data` 读图 |
| `NS_PROCESS_DATA_PATH` | `...\3DGS Scene Studio Lite\.venv\Scripts\ns-process-data.exe` | 数据预处理 |
| `NS_TRAIN_PATH` | `...\3DGS Scene Studio Lite\.venv\Scripts\ns-train.exe` | splatfacto 训练 |
| `NS_EXPORT_PATH` | `...\3DGS Scene Studio Lite\.venv\Scripts\ns-export.exe` | 导出 Gaussian PLY |
| `PYTHON_EXE_PATH` | `...\3DGS Scene Studio Lite\.venv\Scripts\python.exe` | 可选，指定训练用 Python |

### 训练流水线可选参数（`train_pipeline.ps1`）

| 变量 | 默认 | 说明 |
|------|------|------|
| `NS_MAX_ITERS` | `15000` | splatfacto 迭代次数 |
| `NS_CAMERA_TYPE` | `simple_pinhole` | COLMAP 相机模型 |
| `NS_REFINE_INTRINSICS` | `false` | 是否优化内参 |
| `NS_MIN_MATCHED_IMAGES` | `6` | COLMAP 最少匹配张数 |
| `NS_MIN_MATCHED_RATIO` | `0.5` | COLMAP 匹配比例下限 |
| `NS_LPIPS_MODE` | `zero` | 无 LPIPS 权重时的占位模式 |
| `TORCH_EXTENSIONS_DIR` | `data/cache/torch_extensions` | PyTorch 扩展缓存（未设时自动写入 `data/cache`） |

`.env` 示例片段：

```ini
DATA_ROOT=./data
TRAIN_SCRIPT_PATH=./scripts/train_pipeline.ps1
COLMAP_PATH=G:\软件\colmap-x64-windows-cuda\bin\colmap.exe
FFMPEG_PATH=G:\path\to\ffmpeg.exe
NS_PROCESS_DATA_PATH=G:\code\3DGS Scene Studio Lite\.venv\Scripts\ns-process-data.exe
NS_TRAIN_PATH=G:\code\3DGS Scene Studio Lite\.venv\Scripts\ns-train.exe
NS_EXPORT_PATH=G:\code\3DGS Scene Studio Lite\.venv\Scripts\ns-export.exe
```

**注意**：还需在 `.venv` 中安装 **CUDA 版 PyTorch** 与 **Nerfstudio**；`requirements.txt` 仅含 Web 服务依赖。

---

## API 摘要

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/upload` | `multipart` 多张图片；返回 `task_id`、`sample_profile`（若匹配样例） |
| `GET` | `/status/{task_id}` | `status`、`progress`、`ply_url`、`error_msg`、`queue_position` |
| `GET` | `/scene/{task_id}` | 跳转查看页 |
| `GET` | `/models/{task_id}.ply` | 模型文件 |
| `GET` | `/runtime-check` | 依赖路径探测 |

---

## 清理历史数据

保留已训练模型，删除上传、中间结果、日志、缓存：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\cleanup_data.ps1 -KeepModels
```

同时删除所有 `.ply`：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\cleanup_data.ps1
```

预览将删除项（不实际删除）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\cleanup_data.ps1 -KeepModels -WhatIf
```

---

## 常见问题

**为什么背景也被建模？**  
3DGS 会拟合画面里所有可见像素。简化背景、或未来用 mask 训练可减少背景 splat；合成椅子样例仍带少量地面纹理。

**COLMAP 匹配过低？**  
增加重叠与环绕角度；避免纯色无纹理场景；优先用官方 poster 样例验证环境。

**查看器全黑或只有点云？**  
大模型 Gaussian 加载较慢（数十秒）；看底部是否显示 `Gaussian Splat`。失败会自动降级为点云。

**服务重启后任务「找不到」？**  
内存状态会丢；若 PLY 已生成，直接访问 `/scene/{task_id}` 仍可查看。

**训练日志在哪？**  
`data/logs/{task_id}.log`

---

## 扩展方向（未实现）

- 上传 mask、按物体抠图训练  
- 任务状态持久化（SQLite）  
- 更多内置样例 profile  
- 训练进度解析（目前 `progress` 仅为粗粒度）  

欢迎按 `app/` + `scripts/train_pipeline.ps1` 的分层自行扩展。
