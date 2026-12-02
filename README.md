# FrameGlance

把 B 站长视频变成一张带时间进度的内容速览大图。粘贴链接后，应用会从 0% 到 100% 按指定间隔截取画面，在网页中预览，并在本地导出 PNG / JPG。

**作者：zouhao2004

## 功能

- 支持 `bilibili.com` BV 视频链接、`b23.tv` 短链。
- 截图间隔可在 1%–50% 之间调整，始终包含首尾画面。
- JPEG 图片质量可在 40–100 之间调整。
- 显示每张截图的准确时间点和视频进度。
- 自定义大图标题、每行列数及 1× / 2× 导出清晰度。
- 下载 PNG 无损大图或 JPG 分享图。
- 本地处理，视频和截图不会上传到第三方服务器。

## 快速开始（Windows）

1. 安装 [Python 3.10+](https://www.python.org/downloads/)，安装时勾选 **Add Python to PATH**。
2. 双击 `start.bat`。
3. 首次启动会创建 `.venv` 并安装依赖，随后自动打开 `http://127.0.0.1:8765`。
4. 粘贴公开 B 站视频链接，设置参数，点击“生成内容速览”。
5. 处理完成后修改标题与布局，下载大图。

> 不需要单独安装 FFmpeg。项目通过 `imageio-ffmpeg` 使用随依赖提供的 FFmpeg；如果你已安装系统 FFmpeg，也会优先使用。

### 手动启动

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux 使用：source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

macOS / Linux 也可运行：

```bash
chmod +x start.sh
./start.sh
```

启动参数：

```bash
python app.py --port 8765          # 指定端口
python app.py --no-browser         # 不自动打开浏览器
```

## 使用示例

间隔设为 `10%` 时，生成 `0、10、20 … 100%` 共 11 张图；间隔设为 `30%` 时，生成 `0、30、60、90、100%` 共 5 张图。

标题和布局的修改只会重绘大图，不会重新下载视频或抽帧。PNG 适合存档，JPG 文件更小，适合聊天和社交媒体分享。

## 项目结构

```text
frameglance/
├── app.py               # 本地 HTTP 服务、视频下载、抽帧与任务管理
├── static/
│   ├── index.html       # 页面结构
│   ├── styles.css       # 响应式界面
│   ├── app.js           # 状态轮询与大图画布导出
│   └── favicon.svg
├── tests/test_app.py    # 单元与本地视频抽帧测试
├── requirements.txt
├── start.bat            # Windows 一键启动
├── start.sh             # macOS / Linux 启动
└── LICENSE
```

## 测试

```bash
python -m unittest discover -s tests -v
```

## 数据与隐私

- 服务默认仅监听 `127.0.0.1`，不会主动暴露到局域网或公网。
- 下载的视频流与缩略图保存在 `data/tasks/`；该目录已被 `.gitignore` 排除。
- 停止服务后，可以删除 `data/tasks/` 中不再需要的任务目录以释放空间。
- 本项目不收集分析数据，不读取浏览器 Cookie，也不需要 B 站账号。

## 限制与说明

- 仅处理无需登录即可公开访问的视频。会员、付费、私密、已下架或受地区/版权限制的内容可能无法解析。
- 首次处理需要获取视频流，耗时取决于视频长度、所选清晰度与网络情况；应用只下载视频流，不下载音频。
- B 站页面或接口变化后，如解析失败，请先执行 `python -m pip install -U yt-dlp` 更新解析器。
- 请遵守视频来源网站规则及著作权要求，仅处理你有权使用的内容。

## 上传到 GitHub

建议仓库名：`frameglance`，仓库所有者：`zouhao2004`。

```bash
git init
git add .
git commit -m "Initial release: FrameGlance"
git branch -M main
git remote add origin https://github.com/zouhao2004/frameglance.git
git push -u origin main
```

在 GitHub 新建空仓库时不要同时生成 README、LICENSE 或 `.gitignore`，以免首次推送产生冲突。`data/`、`.venv/` 等本地内容不会被提交。

## 许可

[MIT License](LICENSE) © 2026 zouhao2004
