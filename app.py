#!/usr/bin/env python3
"""FrameGlance：本地 B 站视频进度截图与大图生成服务。"""

from __future__ import annotations

import argparse
import copy
import json
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None

APP_NAME = "FrameGlance"
VERSION = "1.0.0"
AUTHOR = "zouhao2004"
ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
DATA_DIR = ROOT / "data"
TASKS_DIR = DATA_DIR / "tasks"
MAX_BODY_SIZE = 16 * 1024
FRAME_NAME_RE = re.compile(r"^frame_\d{4}\.jpg$")
TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def format_time(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def build_percentages(interval: float) -> list[float]:
    """生成包含首尾进度的截图点。"""
    if not isinstance(interval, (int, float)) or isinstance(interval, bool):
        raise ValueError("截图间隔必须是数字")
    if not math.isfinite(interval) or not 1 <= interval <= 50:
        raise ValueError("截图间隔需在 1%–50% 之间")
    steps = int(math.floor(100 / interval))
    values = [round(index * interval, 4) for index in range(steps + 1)]
    if not values or values[-1] != 100:
        values.append(100)
    return values


def is_supported_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        allowed = (
            host == "bilibili.com"
            or host.endswith(".bilibili.com")
            or host in {"b23.tv", "www.b23.tv", "bili2233.cn", "www.bili2233.cn"}
        )
        return parsed.scheme in {"http", "https"} and allowed
    except (TypeError, ValueError):
        return False


def clean_error(error: BaseException) -> str:
    message = ANSI_RE.sub("", str(error)).strip()
    message = re.sub(r"\s+", " ", message)
    return message[:700] or error.__class__.__name__


class TaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def create(self, url: str, interval: float, quality: int) -> dict[str, Any]:
        task_id = uuid.uuid4().hex
        task = {
            "id": task_id,
            "url": url,
            "interval": interval,
            "quality": quality,
            "status": "queued",
            "progress": 0,
            "message": "任务已创建，等待解析…",
            "created_at": utc_now(),
            "video_title": "",
            "duration": 0,
            "frames": [],
            "error": None,
        }
        with self._lock:
            self._tasks[task_id] = task
        return copy.deepcopy(task)

    def update(self, task_id: str, **changes: Any) -> None:
        with self._lock:
            self._tasks[task_id].update(changes)

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return copy.deepcopy(task) if task else None


STORE = TaskStore()


def get_ffmpeg_path() -> str:
    configured = os.environ.get("FFMPEG_PATH", "").strip()
    if configured and Path(configured).is_file():
        return configured
    installed = shutil.which("ffmpeg")
    if installed:
        return installed
    if imageio_ffmpeg is not None:
        return imageio_ffmpeg.get_ffmpeg_exe()
    raise RuntimeError("未找到 FFmpeg，请先运行 start.bat 安装依赖")


def run_process(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, Any] = {
        "args": args,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(**kwargs)


def find_downloaded_file(info: dict[str, Any], folder: Path) -> Path:
    candidates: list[str] = []
    for download in info.get("requested_downloads") or []:
        if download.get("filepath"):
            candidates.append(download["filepath"])
    if info.get("filepath"):
        candidates.append(info["filepath"])
    if info.get("_filename"):
        candidates.append(info["_filename"])
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file() and path.suffix.lower() not in {".part", ".ytdl"}:
            return path
    files = [
        path
        for path in folder.glob("source.*")
        if path.is_file() and path.suffix.lower() not in {".part", ".ytdl"}
    ]
    if not files:
        raise RuntimeError("视频流已处理，但没有找到可读取的视频文件")
    return max(files, key=lambda path: path.stat().st_size)


def probe_duration(ffmpeg: str, source: Path) -> float:
    result = run_process([ffmpeg, "-hide_banner", "-i", str(source)], timeout=30)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not match:
        raise RuntimeError("无法读取视频时长")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def capture_frames(
    task_id: str,
    source: Path,
    duration: float,
    interval: float,
    quality: int,
) -> list[dict[str, Any]]:
    ffmpeg = get_ffmpeg_path()
    task_dir = TASKS_DIR / task_id
    frames_dir = task_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    percentages = build_percentages(interval)
    jpeg_q = max(2, min(31, round(2 + (100 - quality) * 29 / 99)))
    frames: list[dict[str, Any]] = []

    STORE.update(
        task_id,
        status="capturing",
        progress=70,
        message=f"准备截取 {len(percentages)} 张画面…",
        duration=duration,
    )

    for index, percent in enumerate(percentages):
        timestamp = duration * percent / 100
        if percent == 100:
            # 某些编码在极靠近 EOF 的位置没有可解码帧，最多向前取 0.5 秒。
            end_offset = min(0.5, max(0.05, duration * 0.1))
            timestamp = max(0, duration - end_offset)
        filename = f"frame_{index:04d}.jpg"
        target = frames_dir / filename
        args = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{timestamp:.3f}",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-strict",
            "unofficial",
            "-frames:v",
            "1",
            "-vf",
            "scale=min(1280\\,iw):-2",
            "-q:v",
            str(jpeg_q),
            "-update",
            "1",
            "-y",
            str(target),
        ]
        result = run_process(args, timeout=90)
        if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            detail = clean_error(RuntimeError(result.stderr.strip() or "FFmpeg 未生成图片"))
            raise RuntimeError(f"截取 {percent:g}% 画面失败：{detail}")
        frames.append(
            {
                "index": index,
                "percent": percent,
                "timestamp": round(timestamp, 3),
                "time_label": format_time(timestamp),
                "filename": filename,
                "url": f"/api/tasks/{task_id}/frames/{filename}",
            }
        )
        progress = 70 + round(29 * (index + 1) / len(percentages))
        STORE.update(
            task_id,
            progress=progress,
            message=f"正在截图 {index + 1}/{len(percentages)}",
            frames=frames,
        )
    return frames


def process_task(task_id: str, url: str, interval: float, quality: int) -> None:
    task_dir = TASKS_DIR / task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    try:
        if yt_dlp is None:
            raise RuntimeError("缺少 yt-dlp，请先运行 start.bat 安装依赖")

        def progress_hook(data: dict[str, Any]) -> None:
            if data.get("status") == "downloading":
                downloaded = data.get("downloaded_bytes") or 0
                total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                fraction = min(1, downloaded / total) if total else 0
                progress = 10 + round(57 * fraction)
                STORE.update(
                    task_id,
                    status="downloading",
                    progress=progress,
                    message=f"正在获取视频流… {round(fraction * 100)}%" if total else "正在获取视频流…",
                )
            elif data.get("status") == "finished":
                STORE.update(task_id, progress=68, message="视频流已就绪，准备截图…")

        options = {
            "format": "bestvideo[height<=1080]/best[height<=1080]/bestvideo/best",
            "outtmpl": str(task_dir / "source.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "overwrites": True,
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "concurrent_fragment_downloads": 4,
            "progress_hooks": [progress_hook],
        }
        STORE.update(task_id, status="resolving", progress=4, message="正在解析视频信息…")
        with yt_dlp.YoutubeDL(options) as downloader:
            info = downloader.extract_info(url, download=True)
        if not isinstance(info, dict):
            raise RuntimeError("没有获取到有效的视频信息")

        title = info.get("title") or "B站视频内容速览"
        STORE.update(task_id, video_title=title)
        source = find_downloaded_file(info, task_dir)
        duration = float(info.get("duration") or 0)
        if duration <= 0:
            duration = probe_duration(get_ffmpeg_path(), source)
        frames = capture_frames(task_id, source, duration, interval, quality)
        STORE.update(
            task_id,
            status="done",
            progress=100,
            message=f"完成，共生成 {len(frames)} 张缩略图",
            frames=frames,
            video_title=title,
            duration=duration,
            uploader=(info.get("uploader") or info.get("channel") or ""),
            source_url=info.get("webpage_url") or url,
            completed_at=utc_now(),
        )
    except Exception as error:  # 后台任务需要把错误反馈到界面
        message = clean_error(error)
        if yt_dlp is not None and isinstance(error, yt_dlp.utils.DownloadError):
            message = message.replace("ERROR:", "").strip()
        STORE.update(
            task_id,
            status="error",
            progress=0,
            message="处理失败",
            error=message,
        )
        print(f"[{task_id}] {message}", file=sys.stderr)


class AppHandler(BaseHTTPRequestHandler):
    server_version = f"{APP_NAME}/{VERSION}"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stdout.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'",
        )
        super().end_headers()

    def send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, cache: bool = False) -> None:
        if not path.is_file():
            self.send_json({"error": "文件不存在"}, HTTPStatus.NOT_FOUND)
            return
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("请求长度无效") from error
        if length <= 0 or length > MAX_BODY_SIZE:
            raise ValueError("请求内容为空或过大")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求格式无效")
        return data

    def do_GET(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if path == "/api/health":
            self.send_json(
                {
                    "name": APP_NAME,
                    "version": VERSION,
                    "author": AUTHOR,
                    "yt_dlp": yt_dlp is not None,
                    "ffmpeg": bool(shutil.which("ffmpeg") or imageio_ffmpeg is not None),
                }
            )
            return
        task_match = re.fullmatch(r"/api/tasks/([0-9a-f]{32})", path)
        if task_match:
            task = STORE.get(task_match.group(1))
            if task is None:
                self.send_json({"error": "任务不存在或已重启清理"}, HTTPStatus.NOT_FOUND)
            else:
                self.send_json(task)
            return
        frame_match = re.fullmatch(r"/api/tasks/([0-9a-f]{32})/frames/([^/]+)", path)
        if frame_match:
            task_id, filename = frame_match.groups()
            if not TASK_ID_RE.fullmatch(task_id) or not FRAME_NAME_RE.fullmatch(filename):
                self.send_json({"error": "文件路径无效"}, HTTPStatus.BAD_REQUEST)
                return
            self.send_file(TASKS_DIR / task_id / "frames" / filename, cache=True)
            return
        static_files = {
            "/": STATIC_DIR / "index.html",
            "/index.html": STATIC_DIR / "index.html",
            "/styles.css": STATIC_DIR / "styles.css",
            "/app.js": STATIC_DIR / "app.js",
            "/favicon.svg": STATIC_DIR / "favicon.svg",
        }
        if path in static_files:
            self.send_file(static_files[path])
            return
        self.send_json({"error": "页面不存在"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if path != "/api/tasks":
            self.send_json({"error": "接口不存在"}, HTTPStatus.NOT_FOUND)
            return
        try:
            data = self.read_json()
            url = str(data.get("url") or "").strip()
            if len(url) > 2000 or not is_supported_url(url):
                raise ValueError("请输入有效的 B 站视频链接（bilibili.com、b23.tv）")
            interval = float(data.get("interval", 10))
            build_percentages(interval)
            quality = int(data.get("quality", 85))
            if isinstance(data.get("quality"), bool) or not 40 <= quality <= 100:
                raise ValueError("图片质量需在 40–100 之间")
            task = STORE.create(url, interval, quality)
            thread = threading.Thread(
                target=process_task,
                args=(task["id"], url, interval, quality),
                daemon=True,
            )
            thread.start()
            self.send_json(task, HTTPStatus.ACCEPTED)
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as error:
            self.send_json({"error": clean_error(error)}, HTTPStatus.BAD_REQUEST)
        except Exception as error:
            self.send_json({"error": clean_error(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} 本地服务")
    parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口需在 1–65535 之间")
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), AppHandler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"\n{APP_NAME} v{VERSION} · by {AUTHOR}")
    print(f"请在浏览器访问：{url}")
    print("按 Ctrl+C 停止服务。\n")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止…")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
