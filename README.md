# hpoi-dl — 模玩识图、1:1 官图导出与拼多多商家发品工作台

一款基于 **PySide6 + httpx + OpenCV + Playwright** 的高性能 Windows 桌面客户端，面向模玩商家（重点覆盖**万代拼装模型**与**暗源 JOYTOY 可动手办**），打通从**实拍图识别 → Hpoi 官图检索与 1:1 JPG 详情图导出 → 可复用发布模板填充 → 拼多多商家平台（`mms.pinduoduo.com`）扫码发品**的完整工作流，并完整保留原有的 Hpoi 批量官图导出器能力。

---

## 核心功能

1. **实拍商品图多模态识别（万代 / 暗源专精）**
   - 支持拖拽或选择 1–4 张实拍图（包装盒正面/侧面/条码或拆盒实物），自动提取品牌、品类、系列、等级/比例（`HG / RG / MG / PG / 1/18` 等）、型号/货号（`RX-78-2` / `JTxxxx`）、中文全称与 Hpoi 搜索词。
   - **双引擎识图（仅需 DeepSeek API Key 即可开箱即用）**：默认内置 **DeepSeek + 本地离线 RapidOCR**（仅约 30MB、纯 CPU 秒出盒面文字，由 DeepSeek 精准推理万代/暗源型号与 Hpoi 搜索词）；同时也内置 **智谱 GLM-4V-Flash（官方免费视觉 API）**、硅基流动、阿里百炼 Qwen-VL、火山豆包、OpenAI GPT-4o 等云端多模态预设；API Key 在 Windows 上通过系统 **DPAPI** 加密保存。
1.1 **商品链接直读（准确率优先）**
   - 在工作台粘贴 `https://www.joytoy.com/products/...` 商品链接，直接调用暗源官网接口读取官方英文名、SKU/货号、比例、售价，以及 `imgcn.joytoy.com` 全套高清主图与详情图。
   - 也可以粘贴 Hpoi 词条页，支持 `hpoi.net`、`hpoi.net.cn` 和 `hpoi.com` 的 `/hobby/编号` 链接。程序按词条编号读取 `www.hpoi.net` 的中文名、属性和官图。
   - 已配置 DeepSeek（或其他文本模型）时，会把官网英文名规范成中文商品名和 Hpoi 搜索词；未配置时使用内置战团/兵种词典兜底。官网原图默认作为详情图来源，Hpoi 近似词条列在下方可一键切换。
2. **Hpoi 官图检索与 4 张 1:1 JPG 详情图导出**
   - 自动检索 Hpoi 词条并按品牌/型号/比例智能排序，选中词条后同步拉取结构化属性（比例、尺寸、材质、厂商、发售日）与高清官图缩略图。
   - 默认自动勾选前 **4 张**官图（可自由调整勾选），复用异步下载 + OpenCV 多进程池（`ProcessPoolExecutor`）一键导出 **1:1 比例 JPG（1080px、纯白背景、自动体积控制）**。
3. **可复用商品发布模板管理**
   - 内置「万代拼装模型标准模板」与「暗源 JOYTOY 可动手办标准模板」，一次配置即可长期复用，支持新建、复制、删除与 JSON 导入导出。
   - 支持 `{brand}`、`{grade_or_scale}`、`{cn_name}`、`{model_code}`、`{series}`、`{scale}`、`{size}`、`{material}` 等占位符自动填充，自动统计并按拼多多 **60 字符（30 汉字）** 标题上限处理。
4. **拼多多商家平台（`mms.pinduoduo.com`）持久化浏览器会话与内嵌扫码**
   - **优于单独存 Cookie 的会话方案**：按店铺分配独立的 Chromium/Edge 持久化 `user_data_dir` 目录（`%LOCALAPPDATA%\hpoi-dl\pdd_profiles\<shop_id>\`），保留完整 Cookie、LocalStorage、IndexedDB 与设备指纹；默认优先复用 Windows 系统内置的 **Microsoft Edge**（其次 Chrome / Playwright Chromium），无需额外申请开放平台 OAuth API。
   - **内嵌二维码扫码登录**：点击「获取扫码登录二维码」即可在客户端内直接扫码登录（二维码过期自动刷新，遇风控验证可一键勾选「显示浏览器窗口」人工处理），扫码成功后会话本地持久化复用。
   - **容错发品流水线**：默认采用安全模式——自动打开持久化浏览器完成类目、标题、1:1 JPG 主图/详情图上传、属性、价格、库存与描述填充并保存草稿，保持窗口供人工核对；也支持勾选「全自动直接提交上架」。页面选择器支持通过 `%LOCALAPPDATA%\hpoi-dl\pdd_selectors.json` 热更新，无需重新编译 `.exe`。
5. **Hpoi 批量官图·情报导出器（原有功能完整保留）**
   - 独立标签页完整保留批量粘贴多个词条链接/ID、全量分页抓取、JPG/PNG/WebP 多格式与多画布比例导出功能。

---

## 安装与运行

### 环境要求

- Python **3.11** 及以上
- Windows 10 / 11（推荐直接复用系统自带 Microsoft Edge，无需额外下载浏览器）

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

> 如本机既未安装 Edge 也未安装 Chrome，可执行 `.\.venv\Scripts\playwright.exe install chromium` 安装 Playwright 内置浏览器。

### 打包为独立 `.exe`（Windows）

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

---

## 推荐使用流程

1. 打开「**AI 识别与导出设置**」配置多模态视觉 API（如通义千问 Qwen-VL 或本地 Ollama）并点击「测试接口连通性」。
2. 打开「**拼多多店铺会话**」点击「获取扫码登录二维码」，使用拼多多商家版 App 或微信扫码完成一次登录（后续自动复用本地持久化会话）。
3. 打开「**发布模板管理**」按自己的店铺习惯微调万代/暗源模板的运费模板、类目、默认价格和属性后保存（后续无需再填）。
4. 切回「**识图发品工作台**」：拖入实拍图 → 「AI 识别并检索官图」 → 勾选 4 张官图点击「下载并导出所选 1:1 JPG」 → 核对模板填充字段 → 点击「发布新商品到拼多多」。

---

## 项目结构

```text
hpoi-dl/
├── pyproject.toml               # 项目元数据、依赖与 hpoi-dl GUI 入口
├── hpoi-dl.spec                 # PyInstaller Windows 单文件打包配置
├── build.ps1                    # Windows 一键编译打包脚本
├── tests/                       # 单元测试与端到端验证套件
└── src/hpoi_dl/
    ├── __init__.py              # 版本号
    ├── __main__.py              # 入口（freeze_support 与延迟导入 GUI）
    ├── parser.py                # Hpoi 词条详情/属性解析、搜索页解析与匹配打分
    ├── download.py              # httpx 异步客户端、重试、多词检索与官图抓取
    ├── process.py               # OpenCV 1:1 JPG 排版压缩、缩略图与视觉图预处理
    ├── pipeline.py              # 异步下载 + ProcessPoolExecutor 多进程导出流水线
    ├── secrets.py               # Windows DPAPI 凭据加密与本地数据目录管理
    ├── vision.py                # OpenAI 兼容多模态实拍图识别（万代/暗源专精）
    ├── joytoy.py                # 暗源官网 joytoy.com 商品链接解析与中文名规范化
    ├── templates.py             # 可复用发布模板存储、占位符渲染与 60 字符标题控制
    ├── pdd_browser.py           # 拼多多 MMS 持久化 Profile 会话、内嵌扫码与自动发品
    ├── gui.py                   # PySide6 多标签主窗口
    └── ui/
        ├── publish_tab.py       # 识图发品工作台
        ├── template_tab.py      # 发布模板管理
        ├── pdd_tab.py           # 拼多多店铺会话与扫码
        ├── batch_tab.py         # Hpoi 批量官图导出（原功能）
        └── settings_tab.py      # AI 识别与导出参数设置
```
