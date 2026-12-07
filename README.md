# hpoi-dl — Hpoi 官图·情报图片导出器

一款基于 **PySide6 + httpx + OpenCV** 的桌面图片下载与导出工具，用于从 [Hpoi 手办维基](https://www.hpoi.net/) 词条页面（例如 `https://www.hpoi.net/hobby/95931`）批量抓取并导出全部**官图与情报图片**，同时支持格式转换、画布比例排版、分辨率缩放与体积上限自动压缩。

---

## 功能特性

- **批量词条识别**：支持一次粘贴多个词条链接（`hpoi.net/hobby/<id>`、`hpoi.net.cn/hobby/<id>`）或纯数字编号，支持换行、空格、逗号、分号分隔，自动去重并提示无效输入。
- **全量官图与情报抓取**：不仅抓取页面首屏图片，还会自动翻页加载该词条「官图·情报」相册的全部后续批次高清大图。
- **多格式导出**：支持导出为 `JPG (.jpg)`、`PNG (.png)`、`WebP (.webp)`。
- **画布比例与留白填充**：支持 `原图比例`、`1:1`、`3:4`、`4:3`、`4:5`、`9:16`、`16:9`；固定比例下可选 `纯白背景` 或 `模糊背景` 填充留白，透明通道自动白底合成。
- **尺寸与体积控制**：支持按短边像素缩放（`保持原图`、`720 / 1080 / 1440 / 2160 px` 或自定义 64–8192 px）；对 JPG / WebP 支持设置单图体积上限（MB），超限时自动二分质量并按需缩图。
- **高并发流水线**：异步并发下载 + 独立多进程池（`ProcessPoolExecutor`）处理图像编码，原子写入（`.part` 临时文件替换）防止残缺文件。
- **顺手交互体验**：支持「解析预览」（先看标题与图片数量再下载）、实时进度与日志、随时取消任务、「跳过已存在文件」以及本地配置自动记忆（`QSettings`）。

---

## 默认导出参数

首次启动时的默认设置如下（修改后会自动保存，下次启动沿用）：

| 选项 | 默认值 | 说明 |
| --- | --- | --- |
| 导出格式 | `JPG (.jpg)` | 可选 `JPG` / `PNG` / `WebP` |
| 画布比例 | `1:1（正方形）` | 可选 `原图比例` 或常用比例预设 |
| 留白填充 | `纯白背景` | 可选 `纯白背景` / `模糊背景`（原图比例时自动禁用） |
| 短边像素 | `1080 px` | 可选 `保持原图`、`720–2160 px` 或自定义像素 |
| 体积上限 | `3.0 MB` | 设为 `0.0` 表示不限制；`PNG` 为无损格式时自动禁用 |
| 并发下载 | `6` | 范围 `1–16` |
| 跳过已存在文件 | 关闭 | 勾选后跳过目标目录中已存在的非空同名文件 |
| 保存目录 | `~/Downloads/Hpoi` | 按 `<词条名>_<词条ID>` 自动建子目录 |

---

## 安装与运行

### 环境要求

- Python **3.11** 及以上

### Windows（PowerShell）

```powershell
git clone https://github.com/1yzz/hpoi-dl.git
cd hpoi-dl
python -m venv .venv
.\.venv\Scripts\pip install -e .
```

启动图形界面（二选一）：

```powershell
# 方式 1：直接运行 GUI 入口（无控制台黑框）
.\.venv\Scripts\hpoi-dl.exe

# 方式 2：通过 Python 模块运行
.\.venv\Scripts\python.exe -m hpoi_dl
```

### macOS / Linux

```bash
git clone https://github.com/1yzz/hpoi-dl.git
cd hpoi-dl
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
hpoi-dl
```

### 打包为独立 `.exe`（Windows）

项目内置 PyInstaller 配置文件 `hpoi-dl.spec` 与一键打包脚本 `build.ps1`，运行后会自动安装打包依赖并生成单文件可执行程序 `dist\hpoi-dl.exe`：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

---

## 使用说明

1. 在「**词条链接或编号**」区域粘贴一个或多个 Hpoi 链接或词条 ID，例如：
   ```text
   https://www.hpoi.net/hobby/95931
   ```
2. （可选）点击「**解析预览**」提前查看识别到的词条名称与官图/情报图片总数。
3. 在「**导出设置**」中选择导出格式、画布比例、留白填充、短边像素、体积上限与保存目录。
4. 点击「**开始导出**」，可在下方查看实时进度与日志；如需中止可随时点击「**停止**」。
5. 导出完成后，点击「**打开目录**」即可直接查看结果。输出目录结构示例：
   ```text
   Downloads/Hpoi/
   └── RG RX-78-2 高达 Ver.2.0_95931/
       ├── 001.jpg
       ├── 002.jpg
       └── ...
   ```

---

## 项目结构

```text
hpoi-dl/
├── pyproject.toml           # 项目元数据、依赖与 hpoi-dl GUI 入口配置
├── hpoi-dl.spec             # PyInstaller 打包配置（生成单文件 Windows EXE）
├── build.ps1                # Windows 一键编译打包脚本
├── README.md                # 项目文档
├── PROMPT.md                # 项目完整复用提示词
└── src/hpoi_dl/
    ├── __init__.py          # 包版本号
    ├── __main__.py          # 程序入口（freeze_support 与延迟导入 GUI）
    ├── parser.py            # 词条 ID 解析、页面/分页 HTML 解析、大图 URL 归一化
    ├── download.py          # 异步 HTTP 客户端、重试与全量相册抓取
    ├── process.py           # 图像解码、画布缩放/留白填充、体积二分压缩与原子写入
    ├── pipeline.py          # 异步下载 + 多进程池导出调度与取消控制
    └── gui.py               # PySide6 桌面界面与本地配置持久化
```

---

## 注意事项

- 选择 `PNG` 格式时，由于 PNG 为无损压缩，「体积上限」选项会自动禁用。
- 选择 `原图比例` 时不存在画布留白，「留白填充」选项会自动禁用。
- 本工具仅供个人学习与资料整理使用，请遵守目标网站的相关规定并合理控制并发数。
