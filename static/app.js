"use strict";

const $ = (selector) => document.querySelector(selector);
const form = $("#generator-form");
const urlInput = $("#video-url");
const intervalInput = $("#interval");
const qualityInput = $("#quality");
const generateButton = $("#generate-button");
const progressCard = $("#progress-card");
const results = $("#results");
const errorCard = $("#error-card");
const canvas = $("#sheet-canvas");
const titleInput = $("#sheet-title");
const columnsSelect = $("#columns");
const scaleSelect = $("#export-scale");

const state = {
  taskId: null,
  task: null,
  images: [],
  pollTimer: null,
  renderVersion: 0,
  rendered: false,
  toastTimer: null,
};

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => toast.classList.add("hidden"), 2600);
}

function paintRange(input) {
  const percent = ((Number(input.value) - Number(input.min)) / (Number(input.max) - Number(input.min))) * 100;
  input.style.setProperty("--range-progress", `${percent}%`);
}

function estimateFrames(interval) {
  const value = Number(interval);
  return Math.floor(100 / value) + 1 + (100 % value === 0 ? 0 : 1);
}

function updateSettings() {
  const interval = Number(intervalInput.value);
  const quality = Number(qualityInput.value);
  $("#interval-output").textContent = `${interval}%`;
  $("#frame-estimate").textContent = `预计 ${estimateFrames(interval)} 张 · 含首尾`;
  const qualityLabel = quality < 60 ? "节省" : quality < 80 ? "标准" : quality < 95 ? "清晰" : "极佳";
  $("#quality-output").textContent = `${quality} · ${qualityLabel}`;
  paintRange(intervalInput);
  paintRange(qualityInput);
}

function setBusy(busy) {
  generateButton.disabled = busy;
  generateButton.querySelector("span").textContent = busy ? "正在处理…" : "生成内容速览";
  urlInput.disabled = busy;
  intervalInput.disabled = busy;
  qualityInput.disabled = busy;
}

function updateProgress(task) {
  $("#progress-message").textContent = task.message || "正在处理…";
  $("#progress-number").textContent = `${Math.round(task.progress || 0)}%`;
  $("#progress-bar").style.width = `${Math.max(0, Math.min(100, task.progress || 0))}%`;
}

function showError(message) {
  setBusy(false);
  progressCard.classList.add("hidden");
  errorCard.classList.remove("hidden");
  $("#error-message").textContent = message || "发生未知错误，请稍后重试。";
}

async function requestJSON(url, options) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`本地服务返回异常（${response.status}）`);
  }
  if (!response.ok) throw new Error(data.error || `请求失败（${response.status}）`);
  return data;
}

async function pollTask(taskId) {
  if (state.taskId !== taskId) return;
  try {
    const task = await requestJSON(`/api/tasks/${taskId}`);
    if (state.taskId !== taskId) return;
    updateProgress(task);
    if (task.status === "done") {
      await finishTask(task);
      return;
    }
    if (task.status === "error") {
      showError(task.error || task.message);
      return;
    }
    state.pollTimer = setTimeout(() => pollTask(taskId), 850);
  } catch (error) {
    showError(error.message || "无法连接本地服务。");
  }
}

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return hours
    ? `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function buildThumbnailGrid(task) {
  const grid = $("#thumbnail-grid");
  grid.replaceChildren();
  const fragment = document.createDocumentFragment();
  task.frames.forEach((frame) => {
    const figure = document.createElement("figure");
    figure.className = "thumbnail-card";
    const imageWrap = document.createElement("div");
    imageWrap.className = "thumbnail-image";
    const image = document.createElement("img");
    image.src = frame.url;
    image.alt = `视频 ${frame.percent}% 进度，${frame.time_label}`;
    image.loading = "lazy";
    const percent = document.createElement("span");
    percent.textContent = `${frame.percent}%`;
    imageWrap.append(image, percent);
    const caption = document.createElement("figcaption");
    const time = document.createElement("strong");
    time.textContent = frame.time_label;
    const index = document.createElement("span");
    index.textContent = `FRAME ${String(frame.index + 1).padStart(2, "0")}`;
    caption.append(time, index);
    figure.append(imageWrap, caption);
    fragment.append(figure);
  });
  grid.append(fragment);
}

function loadImage(frame) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve({ frame, image });
    image.onerror = () => reject(new Error(`第 ${frame.index + 1} 张缩略图加载失败`));
    image.src = frame.url;
  });
}

async function finishTask(task) {
  clearTimeout(state.pollTimer);
  state.task = task;
  state.rendered = false;
  setBusy(false);
  progressCard.classList.add("hidden");
  errorCard.classList.add("hidden");
  $("#video-title").textContent = task.video_title;
  $("#video-duration").textContent = formatDuration(task.duration);
  $("#frame-count").textContent = `${task.frames.length} 张`;
  $("#saved-quality").textContent = `${task.quality} / 100`;
  titleInput.value = task.video_title;
  $("#title-count").textContent = `${Array.from(titleInput.value).length} / 100`;
  buildThumbnailGrid(task);
  results.classList.remove("hidden");
  await renderSheet();
  results.scrollIntoView({ behavior: "smooth", block: "start" });
}

function roundedRect(ctx, x, y, width, height, radii) {
  const [topLeft, topRight, bottomRight, bottomLeft] = Array.isArray(radii)
    ? radii
    : [radii, radii, radii, radii];
  ctx.beginPath();
  ctx.moveTo(x + topLeft, y);
  ctx.lineTo(x + width - topRight, y);
  ctx.quadraticCurveTo(x + width, y, x + width, y + topRight);
  ctx.lineTo(x + width, y + height - bottomRight);
  ctx.quadraticCurveTo(x + width, y + height, x + width - bottomRight, y + height);
  ctx.lineTo(x + bottomLeft, y + height);
  ctx.quadraticCurveTo(x, y + height, x, y + height - bottomLeft);
  ctx.lineTo(x, y + topLeft);
  ctx.quadraticCurveTo(x, y, x + topLeft, y);
  ctx.closePath();
}

function wrapText(ctx, text, maxWidth, maxLines) {
  const characters = Array.from(text.trim() || "B站视频内容速览");
  const lines = [];
  let line = "";
  for (const character of characters) {
    const test = line + character;
    if (line && ctx.measureText(test).width > maxWidth) {
      if (lines.length === maxLines - 1) {
        while (line && ctx.measureText(`${line}…`).width > maxWidth) {
          line = Array.from(line).slice(0, -1).join("");
        }
        lines.push(`${line}…`);
        return lines;
      }
      lines.push(line);
      line = character;
    } else {
      line = test;
    }
  }
  if (line || lines.length === 0) lines.push(line);
  return lines;
}

function drawCover(ctx, image, x, y, width, height) {
  const sourceRatio = image.naturalWidth / image.naturalHeight;
  const targetRatio = width / height;
  let sx = 0;
  let sy = 0;
  let sw = image.naturalWidth;
  let sh = image.naturalHeight;
  if (sourceRatio > targetRatio) {
    sw = image.naturalHeight * targetRatio;
    sx = (image.naturalWidth - sw) / 2;
  } else {
    sh = image.naturalWidth / targetRatio;
    sy = (image.naturalHeight - sh) / 2;
  }
  ctx.drawImage(image, sx, sy, sw, sh, x, y, width, height);
}

function resolvedColumns(count) {
  if (columnsSelect.value !== "auto") return Number(columnsSelect.value);
  if (count <= 4) return 2;
  if (count <= 12) return 3;
  if (count <= 30) return 4;
  return 5;
}

async function renderSheet() {
  if (!state.task) return;
  const version = ++state.renderVersion;
  state.rendered = false;
  $("#canvas-loading").classList.remove("hidden");
  try {
    if (state.images.length !== state.task.frames.length) {
      state.images = await Promise.all(state.task.frames.map(loadImage));
    }
    if (version !== state.renderVersion) return;
    drawSheet();
    state.rendered = true;
  } catch (error) {
    showToast(error.message || "大图生成失败");
  } finally {
    if (version === state.renderVersion) $("#canvas-loading").classList.add("hidden");
  }
}

function drawSheet() {
  const task = state.task;
  const columns = resolvedColumns(task.frames.length);
  const rows = Math.ceil(task.frames.length / columns);
  const scale = Number(scaleSelect.value);
  const padding = 64;
  const gap = 24;
  const cellWidth = 400;
  const imageHeight = 225;
  const cellHeight = 287;
  const width = padding * 2 + columns * cellWidth + (columns - 1) * gap;
  const title = titleInput.value.trim() || task.video_title || "B站视频内容速览";

  const measureCanvas = document.createElement("canvas");
  const measure = measureCanvas.getContext("2d");
  measure.font = '700 46px "PingFang SC", "Microsoft YaHei", sans-serif';
  const titleLines = wrapText(measure, title, width - padding * 2, 2);
  const titleTop = 137;
  const titleLineHeight = 59;
  const metaY = titleTop + (titleLines.length - 1) * titleLineHeight + 57;
  const gridTop = metaY + 55;
  const height = gridTop + rows * cellHeight + (rows - 1) * gap + 92;

  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  canvas.style.aspectRatio = `${width} / ${height}`;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  ctx.fillStyle = "#f7f6f1";
  ctx.fillRect(0, 0, width, height);

  ctx.fillStyle = "#f15a38";
  roundedRect(ctx, padding, 51, 34, 7, 3.5);
  ctx.fill();
  ctx.fillStyle = "#26322b";
  ctx.font = '800 18px Inter, "PingFang SC", sans-serif';
  ctx.textBaseline = "middle";
  ctx.fillText("FRAMEGLANCE", padding + 48, 55);
  ctx.fillStyle = "#92988f";
  ctx.font = '600 13px Inter, "PingFang SC", sans-serif';
  ctx.textAlign = "right";
  ctx.fillText("VIDEO CONTENT MAP", width - padding, 55);
  ctx.textAlign = "left";

  ctx.fillStyle = "#17201c";
  ctx.font = '700 46px "PingFang SC", "Microsoft YaHei", sans-serif';
  ctx.textBaseline = "alphabetic";
  titleLines.forEach((line, index) => ctx.fillText(line, padding, titleTop + index * titleLineHeight));

  ctx.fillStyle = "#7b837d";
  ctx.font = '500 17px Inter, "PingFang SC", sans-serif';
  const intervalText = `每 ${task.interval}% 进度截取`;
  ctx.fillText(`BILIBILI  ·  ${formatDuration(task.duration)}  ·  ${task.frames.length} FRAMES  ·  ${intervalText}`, padding, metaY);
  ctx.strokeStyle = "#dcded7";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padding, gridTop - 27);
  ctx.lineTo(width - padding, gridTop - 27);
  ctx.stroke();

  state.images.forEach(({ frame, image }, index) => {
    const column = index % columns;
    const row = Math.floor(index / columns);
    const x = padding + column * (cellWidth + gap);
    const y = gridTop + row * (cellHeight + gap);

    ctx.save();
    ctx.shadowColor = "rgba(30, 38, 32, .06)";
    ctx.shadowBlur = 12;
    ctx.shadowOffsetY = 4;
    ctx.fillStyle = "#ffffff";
    roundedRect(ctx, x, y, cellWidth, cellHeight, 13);
    ctx.fill();
    ctx.restore();

    ctx.save();
    roundedRect(ctx, x, y, cellWidth, imageHeight, [13, 13, 0, 0]);
    ctx.clip();
    ctx.fillStyle = "#202521";
    ctx.fillRect(x, y, cellWidth, imageHeight);
    drawCover(ctx, image, x, y, cellWidth, imageHeight);
    ctx.restore();

    ctx.fillStyle = "rgba(17, 24, 20, .78)";
    roundedRect(ctx, x + cellWidth - 65, y + 13, 51, 25, 6);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.font = '700 12px Inter, sans-serif';
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(`${frame.percent}%`, x + cellWidth - 39.5, y + 26);
    ctx.textAlign = "left";

    ctx.fillStyle = "#202923";
    ctx.font = '700 18px Inter, sans-serif';
    ctx.fillText(frame.time_label, x + 16, y + 251);
    ctx.fillStyle = "#9a9f99";
    ctx.font = '600 11px Inter, sans-serif';
    ctx.textAlign = "right";
    ctx.fillText(`FRAME ${String(index + 1).padStart(2, "0")}`, x + cellWidth - 16, y + 251);
    ctx.textAlign = "left";
  });

  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = "#999e97";
  ctx.font = '500 12px Inter, "PingFang SC", sans-serif';
  ctx.fillText("Generated locally with FrameGlance", padding, height - 39);
  ctx.textAlign = "right";
  ctx.fillText("0 — 100%  /  VIDEO TIMELINE", width - padding, height - 39);
  ctx.textAlign = "left";
}

function safeFilename(value) {
  return (value.trim() || "B站视频内容速览")
    .replace(/[<>:"/\\|?*\u0000-\u001F]/g, "_")
    .replace(/\s+/g, " ")
    .slice(0, 70);
}

function downloadSheet(format) {
  if (!state.task || !state.rendered) {
    showToast("大图仍在生成，请稍候");
    return;
  }
  const mime = format === "png" ? "image/png" : "image/jpeg";
  canvas.toBlob((blob) => {
    if (!blob) {
      showToast("图片导出失败，请尝试标准清晰度");
      return;
    }
    const link = document.createElement("a");
    const objectURL = URL.createObjectURL(blob);
    link.href = objectURL;
    link.download = `${safeFilename(titleInput.value || state.task.video_title)}_内容速览.${format}`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectURL), 1500);
    showToast(`${format.toUpperCase()} 大图已开始下载`);
  }, mime, 0.93);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearTimeout(state.pollTimer);
  state.taskId = null;
  state.task = null;
  state.images = [];
  results.classList.add("hidden");
  errorCard.classList.add("hidden");
  progressCard.classList.remove("hidden");
  setBusy(true);
  updateProgress({ progress: 0, message: "正在创建任务…" });
  try {
    const task = await requestJSON("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: urlInput.value.trim(),
        interval: Number(intervalInput.value),
        quality: Number(qualityInput.value),
      }),
    });
    state.taskId = task.id;
    updateProgress(task);
    state.pollTimer = setTimeout(() => pollTask(task.id), 500);
  } catch (error) {
    showError(error.message);
  }
});

intervalInput.addEventListener("input", updateSettings);
qualityInput.addEventListener("input", updateSettings);

$("#paste-button").addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (!text) throw new Error();
    urlInput.value = text.trim();
    urlInput.focus();
  } catch {
    showToast("无法读取剪贴板，请在输入框中按 Ctrl+V");
    urlInput.focus();
  }
});

$("#error-close").addEventListener("click", () => errorCard.classList.add("hidden"));
$("#new-task-button").addEventListener("click", () => {
  state.taskId = null;
  state.task = null;
  state.images = [];
  results.classList.add("hidden");
  urlInput.value = "";
  $(".generator-card").scrollIntoView({ behavior: "smooth", block: "center" });
  urlInput.focus();
});

let titleFrame = null;
titleInput.addEventListener("input", () => {
  $("#title-count").textContent = `${Array.from(titleInput.value).length} / 100`;
  cancelAnimationFrame(titleFrame);
  titleFrame = requestAnimationFrame(drawSheet);
});
columnsSelect.addEventListener("change", renderSheet);
scaleSelect.addEventListener("change", renderSheet);
$("#download-png").addEventListener("click", () => downloadSheet("png"));
$("#download-jpg").addEventListener("click", () => downloadSheet("jpg"));

updateSettings();
