# Hpoi 官图·情报图片导出器（`hpoi-dl`）复用提示词

> 将下方「完整提示词」直接复制给 AI 编程助手，即可完整复现或二次开发本项目。

---

## 完整提示词

请为我生成并实现一个名为 `hpoi-dl`（Hpoi 官图·情报图片导出器）的 Windows 桌面图片下载与格式导出工具，支持从类似 `https://www.hpoi.net/hobby/95931` 的 Hpoi 词条页面批量下载并导出全部官图与情报图片。

### 一、核心需求

1. **批量抓取词条详情页**：支持输入一个或多个 Hpoi 词条链接（如 `https://www.hpoi.net/hobby/95931`、`hpoi.net.cn/hobby/95931`）或纯数字词条编号，支持换行、空格、逗号、分号分隔，自动去重保序并提示无法识别的输入。
2. **导出全部官图与情报图片**：不仅抓取页面首屏嵌入的图片，还必须自动翻页抓取该词条「官图·情报」相册的全部后续批次大图。
3. **灵活的导出格式与画布控制**：
   - 支持导出格式：`JPG (.jpg)`、`PNG (.png)`、`WebP (.webp)`
   - 支持画布比例：`原图比例`、`1:1（正方形）`、`3:4`、`4:3`、`4:5`、`9:16`、`16:9`
   - 支持留白填充：`纯白背景` / `模糊背景`（仅在指定固定画布比例时生效）
   - 支持短边像素：`保持原图`、`720 px`、`1080 px`、`1440 px`、`2160 px`、`自定义`（64–8192 px）
   - 支持单图体积上限：以 MB 为单位设置（0 为不限制；PNG 无损格式自动禁用体积压缩）
4. **默认导出参数**：
   - 导出格式：`JPG (.jpg)`
   - 画布比例：`1:1（正方形）`
   - 留白填充：`纯白背景`
   - 输出像素（短边）：`1080 px`（1080P）
   - 单图体积上限：`3.0 MB`（`3072 KB`）
   - 并发下载数：`6`
   - 跳过已存在文件：默认关闭
   - 默认保存目录：`~/Downloads/Hpoi`（按 `<安全词条名>_<词条ID>` 自动创建子目录）

---

### 二、技术栈与项目结构

- **语言与打包**：Python >= 3.11，`pyproject.toml`（`hatchling` 构建后端），通过 `[project.gui-scripts]` 暴露无控制台窗口的入口命令 `hpoi-dl = "hpoi_dl.__main__:main"`。
- **核心依赖**：
  - `httpx>=0.27`（异步请求、连接池、重定向与指数退避重试）
  - `beautifulsoup4>=4.12` + `lxml>=5.2`（HTML 解析）
  - `opencv-python-headless>=4.10` + `numpy>=1.26`（图像解码、缩放、模糊背景与多格式编码）
  - `PySide6-Essentials>=6.7`（桌面图形界面）
- **目录结构**：
  ```text
  pyproject.toml
  src/hpoi_dl/
    __init__.py    # 版本号 __version__
    __main__.py    # multiprocessing.freeze_support() 并延迟导入 gui.run()
    parser.py      # 链接解析、HTML/分页片段解析、大图 URL 归一化、安全目录名
    download.py    # httpx.AsyncClient 封装、重试、词条全量官图抓取、单图下载
    process.py     # ExportOptions / ExportResult、解码、画布排版、体积上限二分压缩、原子写入
    pipeline.py    # 异步下载 + ProcessPoolExecutor 多进程处理的完整流水线与取消控制
    gui.py         # PySide6 桌面界面、QThread 后台任务与 QSettings 持久化
  ```
- **关键工程约束**：`__main__.py` 必须延迟导入 `hpoi_dl.gui`，且 `process.py` / `pipeline.py` 不得导入 `PySide6`，确保 Windows 下 `ProcessPoolExecutor`（`spawn` 模式）拉起的工作进程不会重复加载 GUI 框架；工作进程初始化时调用 `cv2.setNumThreads(1)`。

---

### 三、Hpoi 网站解析规范

1. **大图 URL 归一化**：匹配 `https?://<host>/gk/pic/(s|n|raw)/<path>`，去除查询参数与锚点，统一转换为 `https://<host>/gk/pic/n/<path>`。
2. **首屏提取**：解析 `https://www.hpoi.net/hobby/{hobby_id}`，优先从 `#intelligenceModal a[href]` 提取图片链接；若为空则回退到 `.swiper-gallery img[src]`。
3. **全部分页加载**：从页面 HTML 中正则匹配 `fn.init(fn, <node_id>, <item_id>)` 提取 `node_id`，然后携带请求头 `X-Requested-With: XMLHttpRequest` 循环请求：
   ```text
   https://www.hpoi.net/hobby/gallery/{node_id}?ndoeId={node_id}&itemId={hobby_id}&items=12&action=official&offset={offset}
   ```
   > 注意：Hpoi 接口的查询参数拼写为 `ndoeId`。
   对响应文本按 `{av-masonry-loaded}` 取后半段解析 `a[href]` 并去重，按每批数量递增 `offset`，直到不再出现新图片（设置安全上限如 500 批）。
4. **词条标题与目录名**：优先取 `中文名称` 字段，其次 `meta[property="og:title"]` 或 `<title>`，回退 `hobby_{hobby_id}`；替换 Windows 非法路径字符并截断长度，最终目录名为 `{安全名称}_{hobby_id}`。
5. **网络健壮性**：携带常见桌面浏览器 `User-Agent`、`Referer: https://www.hpoi.net/`、`Accept-Language: zh-CN,zh;q=0.9`；对网络传输异常与 `429 / 500 / 502 / 503 / 504` 自动指数退避重试 3 次。

---

### 四、图像处理与导出规范（`process.py`）

1. **图像解码**：
   - JPEG 使用 `cv2.IMREAD_COLOR`（自动应用 EXIF 旋转）；其他格式使用 `cv2.IMREAD_UNCHANGED`。
   - 自动将 16-bit / 浮点 / 灰度图转换为 8-bit 3 通道 BGR；带 Alpha 透明通道的图片在纯白背景上做 Alpha 合成。
2. **画布尺寸与排版**：
   - 指定 `ratio` 与 `short_side` 时，按短边等于 `short_side` 计算目标画布宽高；仅指定 `ratio` 且 `short_side=None` 时，取能容纳原图的最小目标比例画布；`ratio=None` 时保持原图比例。
   - 限制最大边长不超过目标格式上限（JPG/PNG 65500，WebP 16383）。
   - 等比缩放图片至画布内（缩小用 `INTER_AREA`，放大用 `INTER_CUBIC`），居中贴合；若留白 <= 2 px 则直接拉伸填满以避免舍入白边。
   - 留白填充：`white` 为纯白画布；`blur` 将原图先缩放到小尺寸（最长边约 256 px）做高斯模糊后再放大至目标画布尺寸以保证处理速度。
3. **体积上限控制**：
   - PNG 使用压缩等级 6 无损编码，不做质量搜索。
   - JPG（开启 `IMWRITE_JPEG_OPTIMIZE`）与 WebP 先以默认质量 90 编码；若超过 `max_kb * 1024`，则在 `[20, 89]` 内二分搜索满足上限的最高质量；若质量 20 仍超限，则按面积比逐步缩小分辨率后重算（保底最小边长 64 px），并记录 `shrunk` 与 `within_limit` 状态。
4. **原子写入**：先写入 `<out_path>.part`，写完后 `os.replace` 替换目标文件，避免中途取消或异常留下残缺文件。

---

### 五、调度流水线与界面规范（`pipeline.py` & `gui.py`）

1. **流水线（`pipeline.py`）**：
   - 提供 `preview_hobbies(...)`（仅解析标题与图片总数）与 `run_job(...)`（完整导出）两个异步入口。
   - 先完成全部词条解析以便准确统计总图片数并动态决定进程池大小（`min(cpu_count, 6, total_images)`）。
   - 使用 `asyncio.Semaphore(concurrency)` 同时限制并发请求数与内存中待处理的原始图片数量；图片按至少 3 位补零命名（`001.jpg`、`002.jpg`...）。
   - 支持 `threading.Event` 实时取消，能立即中断解析请求、取消排队任务并安全回收进程池；通过结构化事件回调上报进度与异常。
2. **桌面界面（`gui.py`）**：
   - 使用 PySide6 `Fusion` 风格与干净的浅色卡片布局（Microsoft YaHei UI 字体），包含四个区域：
     1. **词条链接或编号卡片**：多行输入框、实时识别数量/无效项提示、「粘贴」「清空」快捷按钮。
     2. **导出设置卡片**：导出格式、画布比例、留白填充、短边像素（含自定义像素输入框）、体积上限（`QDoubleSpinBox`，单位 `MB`，0 显示「不限制」）、并发下载数、`跳过已存在文件` 复选框、保存目录及「浏览...」「打开目录」按钮。
     3. **操作栏**：「开始导出」（主按钮）、「解析预览」、「停止」（危险按钮）以及右侧状态摘要。
     4. **导出进度与日志卡片**：进度条（解析阶段不确定进度，下载阶段精确 `已完成/总数`）、带时间戳的只读日志框与「清空日志」。
   - 使用 `QSettings` 自动保存与恢复用户设置；运行期间禁用参数输入防止并发修改；窗口关闭时若任务仍在运行则触发取消并等待后台线程安全退出。

---

### 六、完成后请执行验收测试

1. 使用虚拟环境安装可编辑包，确认 `hpoi-dl` 入口可用。
2. 对真实词条 `https://www.hpoi.net/hobby/95931` 执行端到端验证：确认能抓取全部官图/情报分页图片并无报错导出。
3. 验证 `JPG / PNG / WebP`、`1:1` + `1080 px` + `3.0 MB` 默认参数、`纯白/模糊背景`、`跳过已存在文件` 以及中途取消功能。
4. 验证 GUI 启动、控件联动与默认参数展示无异常。
