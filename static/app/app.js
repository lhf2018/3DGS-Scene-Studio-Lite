const state = {
  files: [],
  taskId: null,
  pollTimer: null,
  viewerCleanup: null,
  gaussianPostFilter: "",
  rendererMode: null,
};

const uploadView = document.getElementById("uploadView");
const progressView = document.getElementById("progressView");
const viewerView = document.getElementById("viewerView");
const dropZone = document.getElementById("dropZone");
const fileInput = document.getElementById("fileInput");
const startBtn = document.getElementById("startBtn");
const fileCount = document.getElementById("fileCount");
const selectedSummary = document.getElementById("selectedSummary");
const selectedPreview = document.getElementById("selectedPreview");
const taskIdLabel = document.getElementById("taskIdLabel");
const uploadLabel = document.getElementById("uploadLabel");
const statusLabel = document.getElementById("statusLabel");
const detailLabel = document.getElementById("detailLabel");
const filterSelect = document.getElementById("filterSelect");
const copyLinkBtn = document.getElementById("copyLinkBtn");
const downloadBtn = document.getElementById("downloadBtn");
const viewerWrap = document.getElementById("viewerWrap");
const renderStatus = document.getElementById("renderStatus");
const viewerError = document.getElementById("viewerError");

const GSPLAT_MODULE_URLS = [
  "/app/vendor/gaussian-splats-3d.module.js",
  "https://esm.sh/@mkkellogg/gaussian-splats-3d@0.4.7?bundle",
  "https://cdn.jsdelivr.net/npm/@mkkellogg/gaussian-splats-3d@0.4.7/+esm",
  "https://unpkg.com/@mkkellogg/gaussian-splats-3d@0.4.7/build/gaussian-splats-3d.module.js",
];

let gaussianSplatsModulePromise = null;
const PLY_OPACITY_MIN = 0.04;
const PLY_MAX_DISPLAY_POINTS = 400000;
let viewerLoadSeq = 0;

function setFiles(files) {
  const picked = Array.from(files || []);
  const jsonSidecar = picked.filter((f) => f.name.toLowerCase() === "transforms.json");
  const images = picked.filter((f) => f.name.toLowerCase() !== "transforms.json");
  state.files = [...images, ...jsonSidecar];
  const count = state.files.length;
  fileCount.textContent = `Selected ${count}`;
  if (!count) {
    selectedSummary.textContent = "No files selected";
  } else if (count < 8) {
    selectedSummary.textContent =
      `Will upload ${count} images (minimum 3, recommended 12+ for reliable reconstruction)`;
  } else {
    selectedSummary.textContent = `Will upload ${count} images (limit 3-200)`;
  }

  if (count) {
    const names = state.files.slice(0, 12).map((f) => f.name);
    if (count > 12) names.push(`... and ${count - 12} more`);
    selectedPreview.textContent = names.join("\n");
    selectedPreview.classList.remove("hidden");
  } else {
    selectedPreview.classList.add("hidden");
    selectedPreview.textContent = "";
  }

  startBtn.disabled = count < 3 || count > 200;
}

function show(view) {
  uploadView.classList.toggle("hidden", view !== "upload");
  progressView.classList.toggle("hidden", view !== "progress");
  viewerView.classList.toggle("hidden", view !== "viewer");
}

function showViewerError(message) {
  viewerError.textContent = message;
  viewerError.classList.remove("hidden");
}

function clearViewerError() {
  viewerError.classList.add("hidden");
  viewerError.textContent = "";
}

function setRenderStatus(message) {
  if (!message) {
    renderStatus.classList.add("hidden");
    renderStatus.textContent = "";
    return;
  }
  renderStatus.textContent = message;
  renderStatus.classList.remove("hidden");
}

function waitForViewerLayout() {
  return new Promise((resolve) => {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (viewerWrap.clientWidth >= 10 && viewerWrap.clientHeight >= 10) {
          resolve();
          return;
        }
        setTimeout(resolve, 60);
      });
    });
  });
}

function showViewerLoading(message) {
  viewerWrap.innerHTML = `<div class="viewer-loading">${message}</div>`;
}

function updateViewerLoading(message) {
  const el = viewerWrap.querySelector(".viewer-loading");
  if (el) el.textContent = message;
}

function clearViewerMount() {
  if (state.viewerCleanup) state.viewerCleanup();
  viewerWrap.innerHTML = "";
}

async function probePlyVerticalAxis(modelUrl) {
  try {
    const res = await fetch(modelUrl, {
      headers: { Range: "bytes=0-2048" },
      cache: "no-store",
    });
    if (!res.ok) return "y";
    const text = await res.text();
    if (/Vertical Axis:\s*z/i.test(text)) return "z";
    if (/Vertical Axis:\s*y/i.test(text)) return "y";
  } catch {
    // ignore probe errors
  }
  return "y";
}

function getViewerDimensions() {
  const w = Math.max(1, viewerWrap.clientWidth || viewerWrap.offsetWidth || 1200);
  const h = Math.max(1, viewerWrap.clientHeight || viewerWrap.offsetHeight || 700);
  return { w, h };
}

dropZone.addEventListener("dragover", (e) => e.preventDefault());
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.dataTransfer?.files?.length) setFiles(e.dataTransfer.files);
});
dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => setFiles(fileInput.files));

function uploadWithProgress(formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/upload");
    xhr.responseType = "json";
    xhr.upload.onprogress = (evt) => {
      if (!evt.lengthComputable) return;
      const percent = Math.max(0, Math.min(100, Math.round((evt.loaded / evt.total) * 100)));
      onProgress(percent);
    };
    xhr.onerror = () => reject(new Error("Network error during upload."));
    xhr.onload = () => {
      const body = xhr.response || {};
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body);
        return;
      }
      reject(new Error(body.detail || `Upload failed (HTTP ${xhr.status})`));
    };
    xhr.send(formData);
  });
}

startBtn.addEventListener("click", async () => {
  if (startBtn.disabled) return;
  const form = new FormData();
  for (const file of state.files) form.append("files", file);

  startBtn.disabled = true;
  show("progress");
  uploadLabel.textContent = `Upload: 0% (${state.files.length} files)`;
  statusLabel.textContent = "Status: uploading";
  detailLabel.textContent = "Uploading images...";

  try {
    const data = await uploadWithProgress(form, (percent) => {
      uploadLabel.textContent = `Upload: ${percent}% (${state.files.length} files)`;
    });
    state.taskId = data.task_id;
    taskIdLabel.textContent = `Task ID: ${state.taskId}`;
    uploadLabel.textContent = `Upload done: ${state.files.length} files`;
    statusLabel.textContent = `Status: ${data.status}`;
    if (data.sample_profile) {
      detailLabel.textContent = `已自动匹配样例「${data.sample_profile}」，无需上传 transforms.json`;
    }
    beginPolling();
  } catch (err) {
    alert(err.message);
    show("upload");
    startBtn.disabled = false;
    uploadLabel.textContent = "Upload: 0%";
  }
});

function beginPolling() {
  if (state.pollTimer) window.clearInterval(state.pollTimer);
  let viewerStarted = false;

  const poll = async () => {
    const res = await fetch(`/status/${state.taskId}`);
    if (!res.ok) {
      if (res.status === 404) {
        const recoveredPlyUrl = `/models/${state.taskId}.ply`;
        const probe = await fetch(recoveredPlyUrl, { method: "HEAD", cache: "no-store" });
        if (probe.ok) {
          statusLabel.textContent = "Status: done (recovered)";
          detailLabel.textContent = "Recovered from existing model file after service restart.";
          downloadBtn.href = recoveredPlyUrl;
          window.clearInterval(state.pollTimer);
          if (!viewerStarted) {
            viewerStarted = true;
            await loadViewer(recoveredPlyUrl);
          }
          return;
        }
        detailLabel.textContent = "Task not found on server (possibly service restart).";
      } else {
        detailLabel.textContent = `Status API error: HTTP ${res.status}`;
      }
      window.clearInterval(state.pollTimer);
      return;
    }
    const data = await res.json();
    statusLabel.textContent = `Status: ${data.status}`;

    if (data.status === "pending") {
      detailLabel.textContent = `Queued. Position: ${data.queue_position ?? "-"}`;
      return;
    }
    if (data.status === "running") {
      detailLabel.textContent = "Training in progress...";
      return;
    }
    if (data.status === "failed") {
      detailLabel.textContent = `Failed: ${data.error_msg || "unknown error"}`;
      window.clearInterval(state.pollTimer);
      return;
    }
    if (data.status === "done") {
      window.clearInterval(state.pollTimer);
      downloadBtn.href = data.ply_url;
      if (!viewerStarted) {
        viewerStarted = true;
        await loadViewer(data.ply_url);
      }
    }
  };

  poll().catch(console.error);
  state.pollTimer = window.setInterval(() => poll().catch(console.error), 2000);
}

function applyFilter() {
  const map = {
    none: "none",
    apocalypse: "contrast(1.15) saturate(0.72) hue-rotate(194deg)",
    warm: "sepia(0.23) saturate(1.35) brightness(1.08)",
    bw: "grayscale(1) contrast(1.28)",
  };
  const base = map[filterSelect.value] || "none";
  // CSS filters on the viewer container cause drag trails with canvas point clouds.
  if (state.rendererMode === "point") {
    viewerWrap.style.filter = "none";
    if (state.pointViewerRender) state.pointViewerRender();
    return;
  }
  const boost = state.gaussianPostFilter || "";
  if (!boost || boost.trim() === "") {
    viewerWrap.style.filter = base;
    return;
  }
  viewerWrap.style.filter = base === "none" ? boost : `${base} ${boost}`;
}

filterSelect.addEventListener("change", applyFilter);

copyLinkBtn.addEventListener("click", async () => {
  if (!state.taskId) return;
  const shareUrl = `${window.location.origin}/scene/${state.taskId}`;
  try {
    await navigator.clipboard.writeText(shareUrl);
    copyLinkBtn.textContent = "Copied";
    setTimeout(() => {
      copyLinkBtn.textContent = "Copy share link";
    }, 1400);
  } catch {
    alert(`Copy failed. URL: ${shareUrl}`);
  }
});

async function loadPointCloudViewer(modelUrl, isStale, note = "") {
  updateViewerLoading("Downloading point cloud...");
  const plyBuffer = await downloadPlyBuffer(modelUrl, (pct) => {
    if (!isStale()) updateViewerLoading(`Downloading point cloud... ${pct}%`);
  });
  if (isStale()) return;
  updateViewerLoading("Parsing point cloud...");
  const cloud = parsePly(plyBuffer);
  if (isStale()) return;
  clearViewerMount();
  await mountCanvasPointViewer(cloud);
  state.rendererMode = "point";
  const suffix = note ? ` (${note})` : "";
  setRenderStatus(`Renderer: Point cloud (WebGL) | points: ${cloud.count}${suffix}`);
  applyFilter();
}

async function loadViewer(modelUrl) {
  const loadId = ++viewerLoadSeq;
  const isStale = () => loadId !== viewerLoadSeq;

  clearViewerError();
  setRenderStatus("");
  clearViewerMount();
  state.gaussianPostFilter = "";
  state.rendererMode = null;
  state.pointViewerRender = null;
  show("viewer");
  showViewerLoading("Loading 3D model...");
  await waitForViewerLayout();
  if (isStale()) return;

  const params = new URLSearchParams(window.location.search);
  const forcePoints = params.get("renderer") === "points";

  if (!forcePoints) {
    try {
      updateViewerLoading("Loading Gaussian splat renderer (best quality)...");
      const verticalAxis = await probePlyVerticalAxis(modelUrl);
      if (isStale()) return;
      clearViewerMount();
      const gaussianOk = await mountGaussianSplatViewer(modelUrl, verticalAxis);
      if (isStale()) return;
      if (!gaussianOk) {
        throw new Error("Gaussian renderer produced an empty frame.");
      }
      applyFilter();
      return;
    } catch (primaryErr) {
      console.warn("Gaussian splat viewer failed, fallback to point viewer:", primaryErr);
      if (isStale()) return;
      const reason = primaryErr?.message ? primaryErr.message.slice(0, 80) : "unknown";
      await loadPointCloudViewer(modelUrl, isStale, `Gaussian fallback: ${reason}`);
      return;
    }
    return;
  }

  try {
    await loadPointCloudViewer(modelUrl, isStale, "points mode");
  } catch (fallbackErr) {
    console.error(fallbackErr);
    setRenderStatus("");
    showViewerError(`Render failed: ${fallbackErr.message || "invalid PLY file"}`);
  }
}

async function loadGaussianSplatsModule() {
  if (gaussianSplatsModulePromise) return gaussianSplatsModulePromise;

  gaussianSplatsModulePromise = (async () => {
    let lastError = null;
    for (const url of GSPLAT_MODULE_URLS) {
      try {
        return await import(url);
      } catch (err) {
        lastError = err;
      }
    }
    throw new Error(`Cannot load gaussian-splats-3d module: ${lastError?.message || "unknown error"}`);
  })();

  return gaussianSplatsModulePromise;
}

async function mountGaussianSplatViewer(modelUrl, verticalAxis = "y") {
  const GaussianSplats3D = await loadGaussianSplatsModule();
  const THREE = await import("/app/vendor/three.module.js");
  const url = modelUrl;
  const isZUp = verticalAxis === "z";
  const cameraUp = isZUp ? [0, 0, 1] : [0, 1, 0];
  const initialCameraPosition = isZUp ? [2.2, 1.2, 2.0] : [0, 10, 15];
  const { w, h } = getViewerDimensions();
  const camera = new THREE.PerspectiveCamera(50, w / h, 0.01, 1e7);
  camera.position.set(...initialCameraPosition);
  camera.up.set(...cameraUp);
  camera.lookAt(0, 0, 0);

  viewerWrap.innerHTML = "";
  const viewer = new GaussianSplats3D.Viewer({
    rootElement: viewerWrap,
    camera,
    cameraUp,
    initialCameraPosition,
    initialCameraLookAt: [0, 0, 0],
    sharedMemoryForWorkers: false,
    gpuAcceleratedSort: false,
    sceneRevealMode: GaussianSplats3D.SceneRevealMode.Instant,
  });

  try {
    setRenderStatus("Renderer: Gaussian loading...");
    await withTimeout(
      viewer.addSplatScene(url, {
        splatAlphaRemovalThreshold: 0,
        opacity: 2.4,
        showLoadingUI: true,
        progressiveLoad: false,
      }),
      120000,
      "Gaussian renderer load timeout."
    );

    const splatCount = viewer?.splatMesh?.getSplatCount?.() ?? 0;
    if (!Number.isFinite(splatCount) || splatCount <= 0) {
      throw new Error("Gaussian scene loaded but contains no visible splats.");
    }

    viewer.start();
    viewer.setActiveSphericalHarmonicsDegrees?.(2);
    await waitForSceneBounds(viewer, 2500);
    fitViewerCameraToScene(viewer);
    fitViewerCameraRobust(viewer, THREE);
    viewer.forceRenderNextFrame?.();
    const frameVisible = await ensureGaussianFrameVisible(viewer, 8000);
    const tunedScale = await tuneGaussianVisibility(viewer, viewerWrap);
    if (!frameVisible) {
      throw new Error("Gaussian scene loaded but nothing was rendered.");
    }
    const mostlyDark = await isViewerMostlyDark(viewerWrap);
    if (mostlyDark) {
      state.gaussianPostFilter = "brightness(2.2) contrast(1.25) saturate(1.15)";
      applyFilter();
    }
    state.rendererMode = "gaussian";
    const axisNote = isZUp ? " | axis: z-up" : "";
    setRenderStatus(
      `Renderer: Gaussian Splat (WebGL) | splats: ${splatCount} | scale: ${tunedScale.toFixed(2)}${axisNote}`
    );
    state.viewerCleanup = () => {
      try {
        viewer.stop?.();
        viewer.dispose?.();
      } finally {
        viewerWrap.innerHTML = "";
      }
    };
    return true;
  } catch (err) {
    viewer.stop?.();
    viewer.dispose?.();
    throw err;
  }
}

async function tuneGaussianVisibility(viewer, container) {
  const candidates = [1.0, 2.5, 5.0, 10.0, 16.0];
  for (const s of candidates) {
    viewer.splatMesh?.setSplatScale?.(s);
    viewer.forceRenderNextFrame?.();
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const dark = await isViewerMostlyDark(container);
    if (!dark) return s;
  }
  return candidates[candidates.length - 1];
}

function withTimeout(promise, timeoutMs, message) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(message)), timeoutMs);
    promise
      .then((v) => {
        clearTimeout(timer);
        resolve(v);
      })
      .catch((e) => {
        clearTimeout(timer);
        reject(e);
      });
  });
}

function fitViewerCameraToScene(viewer) {
  const center = viewer?.splatMesh?.calculatedSceneCenter;
  const radiusRaw = viewer?.splatMesh?.maxSplatDistanceFromSceneCenter;
  if (!center || !Number.isFinite(radiusRaw)) return;

  const radius = Math.max(0.5, radiusRaw);
  const d = radius * 2.4;
  viewer.camera.position.set(center.x + d * 0.35, center.y + d * 0.25, center.z + d);
  if (viewer.controls?.target) {
    viewer.controls.target.copy(center);
  }
  viewer.camera.lookAt(center);
  viewer.controls?.update?.();
}

function fitViewerCameraRobust(viewer, THREE) {
  const splatCount = viewer?.splatMesh?.getSplatCount?.() ?? 0;
  if (!Number.isFinite(splatCount) || splatCount < 10) return;
  const sampleCount = Math.max(128, Math.min(3200, splatCount));
  const step = Math.max(1, Math.floor(splatCount / sampleCount));
  const temp = new THREE.Vector3();
  let minX = Infinity;
  let minY = Infinity;
  let minZ = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let maxZ = -Infinity;

  for (let i = 0; i < splatCount; i += step) {
    viewer.splatMesh.getSplatCenter(i, temp, true);
    if (!Number.isFinite(temp.x) || !Number.isFinite(temp.y) || !Number.isFinite(temp.z)) continue;
    if (temp.x < minX) minX = temp.x;
    if (temp.y < minY) minY = temp.y;
    if (temp.z < minZ) minZ = temp.z;
    if (temp.x > maxX) maxX = temp.x;
    if (temp.y > maxY) maxY = temp.y;
    if (temp.z > maxZ) maxZ = temp.z;
  }
  if (!Number.isFinite(minX) || !Number.isFinite(maxX)) return;

  const cx = (minX + maxX) * 0.5;
  const cy = (minY + maxY) * 0.5;
  const cz = (minZ + maxZ) * 0.5;
  const sx = maxX - minX;
  const sy = maxY - minY;
  const sz = maxZ - minZ;
  const span = Math.max(sx, sy, sz, 1e-3);
  const d = Math.max(0.35, Math.min(span * 1.8, 220));

  viewer.camera.position.set(cx + d * 0.22, cy + d * 0.16, cz + d);
  if (viewer.controls?.target) viewer.controls.target.set(cx, cy, cz);
  viewer.camera.lookAt(cx, cy, cz);
  viewer.controls?.update?.();
}

function waitForSceneBounds(viewer, timeoutMs) {
  return new Promise((resolve) => {
    const t0 = performance.now();
    const tick = () => {
      viewer.update?.();
      const r = viewer?.splatMesh?.maxSplatDistanceFromSceneCenter ?? 0;
      if (Number.isFinite(r) && r > 1e-6) {
        resolve();
        return;
      }
      if (performance.now() - t0 >= timeoutMs) {
        resolve();
        return;
      }
      requestAnimationFrame(tick);
    };
    tick();
  });
}

function ensureGaussianFrameVisible(viewer, timeoutMs) {
  return new Promise((resolve) => {
    const t0 = performance.now();
    const check = () => {
      const rendered = viewer?.splatRenderCount ?? 0;
      if (rendered > 0) {
        resolve(true);
        return;
      }
      if (performance.now() - t0 >= timeoutMs) {
        resolve(false);
        return;
      }
      requestAnimationFrame(check);
    };
    check();
  });
}

async function isViewerMostlyDark(container) {
  const canvas = container.querySelector("canvas");
  if (!canvas) return true;
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const sample = document.createElement("canvas");
  sample.width = 64;
  sample.height = 64;
  const ctx = sample.getContext("2d", { willReadFrequently: true });
  if (!ctx) return false;
  ctx.drawImage(canvas, 0, 0, sample.width, sample.height);
  const { data } = ctx.getImageData(0, 0, sample.width, sample.height);
  let sum = 0;
  let count = 0;
  for (let i = 0; i < data.length; i += 4) {
    const a = data[i + 3] / 255;
    const l = (0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]) / 255;
    sum += l * a;
    count += 1;
  }
  const avg = count > 0 ? sum / count : 0;
  return avg < 0.015;
}

async function downloadPlyBuffer(modelUrl, onProgress) {
  const res = await fetch(modelUrl, { cache: "no-store" });
  if (!res.ok) throw new Error(`Cannot fetch model: HTTP ${res.status}`);

  const total = Number(res.headers.get("content-length")) || 0;
  if (!res.body || !total) {
    return await res.arrayBuffer();
  }

  const reader = res.body.getReader();
  const chunks = [];
  let received = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    if (onProgress && total > 0) {
      onProgress(Math.min(100, Math.round((received / total) * 100)));
    }
  }
  const buf = new Uint8Array(received);
  let offset = 0;
  for (const chunk of chunks) {
    buf.set(chunk, offset);
    offset += chunk.length;
  }
  return buf.buffer;
}

async function loadPlyPoints(modelUrl, onProgress) {
  const buf = await downloadPlyBuffer(modelUrl, onProgress);
  return parsePly(buf);
}

function parsePly(buffer) {
  const bytes = new Uint8Array(buffer);
  const headerEnd = findHeaderEnd(bytes);
  if (headerEnd < 0) throw new Error("PLY header not found");

  const headerText = new TextDecoder("ascii").decode(bytes.slice(0, headerEnd));
  const headerLines = headerText.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  if (headerLines[0] !== "ply") throw new Error("Not a PLY file");

  const formatLine = headerLines.find((l) => l.startsWith("format "));
  if (!formatLine) throw new Error("Missing format line");
  const isAscii = formatLine.includes("ascii");
  const isBinaryLE = formatLine.includes("binary_little_endian");
  if (!isAscii && !isBinaryLE) throw new Error("Only ascii or binary_little_endian supported");

  const vertexCount = readVertexCount(headerLines);
  if (!Number.isFinite(vertexCount) || vertexCount <= 0) throw new Error("Invalid vertex count");
  const properties = readVertexProperties(headerLines);
  if (properties.length === 0) throw new Error("No vertex properties found");

  if (isAscii) {
    return parseAsciiPly(bytes, headerEnd, vertexCount, properties);
  }
  return parseBinaryLEPly(bytes, headerEnd, vertexCount, properties);
}

function findHeaderEnd(bytes) {
  const markerA = [101, 110, 100, 95, 104, 101, 97, 100, 101, 114, 10]; // end_header\n
  const markerB = [101, 110, 100, 95, 104, 101, 97, 100, 101, 114, 13, 10]; // end_header\r\n

  for (let i = 0; i < bytes.length - markerA.length; i++) {
    let okA = true;
    for (let j = 0; j < markerA.length; j++) {
      if (bytes[i + j] !== markerA[j]) {
        okA = false;
        break;
      }
    }
    if (okA) return i + markerA.length;

    let okB = true;
    if (i + markerB.length <= bytes.length) {
      for (let j = 0; j < markerB.length; j++) {
        if (bytes[i + j] !== markerB[j]) {
          okB = false;
          break;
        }
      }
      if (okB) return i + markerB.length;
    }
  }
  return -1;
}

function readVertexCount(lines) {
  const line = lines.find((l) => l.startsWith("element vertex "));
  if (!line) return 0;
  const n = Number.parseInt(line.split(/\s+/)[2], 10);
  return Number.isFinite(n) ? n : 0;
}

function readVertexProperties(lines) {
  const props = [];
  let inVertex = false;
  for (const line of lines) {
    if (line.startsWith("element vertex ")) {
      inVertex = true;
      continue;
    }
    if (line.startsWith("element ") && inVertex) {
      break;
    }
    if (inVertex && line.startsWith("property ")) {
      const p = line.split(/\s+/);
      if (p.length >= 3) props.push({ type: p[1], name: p[2] });
    }
  }
  return props;
}

function parseAsciiPly(bytes, dataOffset, vertexCount, properties) {
  const txt = new TextDecoder("utf-8").decode(bytes.slice(dataOffset));
  const lines = txt.split(/\r?\n/);
  return parseVertexLines(lines, vertexCount, properties);
}

function parseVertexLines(lines, vertexCount, properties) {
  const SH_C0 = 0.28209479177387814;
  const xIdx = properties.findIndex((p) => p.name === "x");
  const yIdx = properties.findIndex((p) => p.name === "y");
  const zIdx = properties.findIndex((p) => p.name === "z");
  if (xIdx < 0 || yIdx < 0 || zIdx < 0) throw new Error("PLY missing x/y/z properties");

  const rIdx = properties.findIndex((p) => p.name === "red" || p.name === "r");
  const gIdx = properties.findIndex((p) => p.name === "green" || p.name === "g");
  const bIdx = properties.findIndex((p) => p.name === "blue" || p.name === "b");
  const fdc0Idx = properties.findIndex((p) => p.name === "f_dc_0");
  const fdc1Idx = properties.findIndex((p) => p.name === "f_dc_1");
  const fdc2Idx = properties.findIndex((p) => p.name === "f_dc_2");
  const opacityIdx = properties.findIndex((p) => p.name === "opacity");
  const hasColor = rIdx >= 0 && gIdx >= 0 && bIdx >= 0;
  const hasFdcColor = fdc0Idx >= 0 && fdc1Idx >= 0 && fdc2Idx >= 0;

  const positions = new Float32Array(vertexCount * 3);
  const colors = new Uint8Array(vertexCount * 3);

  let written = 0;
  for (const line of lines) {
    if (!line || written >= vertexCount) continue;
    const cells = line.trim().split(/\s+/);
    if (cells.length < properties.length) continue;

    const x = Number.parseFloat(cells[xIdx]);
    const y = Number.parseFloat(cells[yIdx]);
    const z = Number.parseFloat(cells[zIdx]);
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) continue;
    if (opacityIdx >= 0) {
      const opacityLogit = Number.parseFloat(cells[opacityIdx]);
      const alpha = 1 / (1 + Math.exp(-opacityLogit));
      if (!Number.isFinite(alpha) || alpha < PLY_OPACITY_MIN) continue;
    }

    positions[written * 3 + 0] = x;
    positions[written * 3 + 1] = y;
    positions[written * 3 + 2] = z;
    if (hasColor) {
      colors[written * 3 + 0] = clampByte(Number.parseFloat(cells[rIdx]));
      colors[written * 3 + 1] = clampByte(Number.parseFloat(cells[gIdx]));
      colors[written * 3 + 2] = clampByte(Number.parseFloat(cells[bIdx]));
    } else if (hasFdcColor) {
      const rf = Number.parseFloat(cells[fdc0Idx]);
      const gf = Number.parseFloat(cells[fdc1Idx]);
      const bf = Number.parseFloat(cells[fdc2Idx]);
      colors[written * 3 + 0] = clampByte((rf * SH_C0 + 0.5) * 255);
      colors[written * 3 + 1] = clampByte((gf * SH_C0 + 0.5) * 255);
      colors[written * 3 + 2] = clampByte((bf * SH_C0 + 0.5) * 255);
    } else {
      colors[written * 3 + 0] = 150;
      colors[written * 3 + 1] = 205;
      colors[written * 3 + 2] = 255;
    }
    written += 1;
  }
  if (written <= 0) throw new Error("No valid vertices parsed");
  return normalizeCloud(positions, colors, written);
}

function parseBinaryLEPly(bytes, dataOffset, vertexCount, properties) {
  const SH_C0 = 0.28209479177387814;
  const typeMap = {
    char: { size: 1, getter: "getInt8" },
    uchar: { size: 1, getter: "getUint8" },
    int8: { size: 1, getter: "getInt8" },
    uint8: { size: 1, getter: "getUint8" },
    short: { size: 2, getter: "getInt16" },
    ushort: { size: 2, getter: "getUint16" },
    int16: { size: 2, getter: "getInt16" },
    uint16: { size: 2, getter: "getUint16" },
    int: { size: 4, getter: "getInt32" },
    uint: { size: 4, getter: "getUint32" },
    int32: { size: 4, getter: "getInt32" },
    uint32: { size: 4, getter: "getUint32" },
    float: { size: 4, getter: "getFloat32" },
    float32: { size: 4, getter: "getFloat32" },
    double: { size: 8, getter: "getFloat64" },
    float64: { size: 8, getter: "getFloat64" },
  };

  const parsedProps = properties.map((p) => {
    const t = typeMap[p.type];
    if (!t) throw new Error(`Unsupported property type: ${p.type}`);
    return { ...p, ...t };
  });

  let stride = 0;
  const offsets = [];
  for (const p of parsedProps) {
    offsets.push(stride);
    stride += p.size;
  }

  const xIdx = parsedProps.findIndex((p) => p.name === "x");
  const yIdx = parsedProps.findIndex((p) => p.name === "y");
  const zIdx = parsedProps.findIndex((p) => p.name === "z");
  if (xIdx < 0 || yIdx < 0 || zIdx < 0) throw new Error("PLY missing x/y/z properties");

  const rIdx = parsedProps.findIndex((p) => p.name === "red" || p.name === "r");
  const gIdx = parsedProps.findIndex((p) => p.name === "green" || p.name === "g");
  const bIdx = parsedProps.findIndex((p) => p.name === "blue" || p.name === "b");
  const fdc0Idx = parsedProps.findIndex((p) => p.name === "f_dc_0");
  const fdc1Idx = parsedProps.findIndex((p) => p.name === "f_dc_1");
  const fdc2Idx = parsedProps.findIndex((p) => p.name === "f_dc_2");
  const opacityIdx = parsedProps.findIndex((p) => p.name === "opacity");
  const hasColor = rIdx >= 0 && gIdx >= 0 && bIdx >= 0;
  const hasFdcColor = fdc0Idx >= 0 && fdc1Idx >= 0 && fdc2Idx >= 0;

  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const positions = new Float32Array(vertexCount * 3);
  const colors = new Uint8Array(vertexCount * 3);
  let written = 0;

  for (let i = 0; i < vertexCount; i++) {
    const base = dataOffset + i * stride;
    if (base + stride > bytes.byteLength) break;

    const x = readScalar(dv, base + offsets[xIdx], parsedProps[xIdx]);
    const y = readScalar(dv, base + offsets[yIdx], parsedProps[yIdx]);
    const z = readScalar(dv, base + offsets[zIdx], parsedProps[zIdx]);

    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) continue;
    if (opacityIdx >= 0) {
      const opacityLogit = readScalar(dv, base + offsets[opacityIdx], parsedProps[opacityIdx]);
      const alpha = 1 / (1 + Math.exp(-opacityLogit));
      if (!Number.isFinite(alpha) || alpha < PLY_OPACITY_MIN) continue;
    }
    positions[written * 3 + 0] = x;
    positions[written * 3 + 1] = y;
    positions[written * 3 + 2] = z;

    if (hasColor) {
      colors[written * 3 + 0] = clampByte(readScalar(dv, base + offsets[rIdx], parsedProps[rIdx]));
      colors[written * 3 + 1] = clampByte(readScalar(dv, base + offsets[gIdx], parsedProps[gIdx]));
      colors[written * 3 + 2] = clampByte(readScalar(dv, base + offsets[bIdx], parsedProps[bIdx]));
    } else if (hasFdcColor) {
      const rf = readScalar(dv, base + offsets[fdc0Idx], parsedProps[fdc0Idx]);
      const gf = readScalar(dv, base + offsets[fdc1Idx], parsedProps[fdc1Idx]);
      const bf = readScalar(dv, base + offsets[fdc2Idx], parsedProps[fdc2Idx]);
      colors[written * 3 + 0] = clampByte((rf * SH_C0 + 0.5) * 255);
      colors[written * 3 + 1] = clampByte((gf * SH_C0 + 0.5) * 255);
      colors[written * 3 + 2] = clampByte((bf * SH_C0 + 0.5) * 255);
    } else {
      colors[written * 3 + 0] = 150;
      colors[written * 3 + 1] = 205;
      colors[written * 3 + 2] = 255;
    }
    written += 1;
  }

  if (written <= 0) throw new Error("No valid binary vertices parsed");
  return normalizeCloud(positions, colors, written);
}

function readScalar(dv, offset, prop) {
  if (prop.size === 1) return dv[prop.getter](offset);
  return dv[prop.getter](offset, true);
}

function clampByte(v) {
  if (!Number.isFinite(v)) return 0;
  return Math.max(0, Math.min(255, Math.round(v)));
}

function normalizeCloud(positions, colors, count) {
  let minX = Infinity;
  let minY = Infinity;
  let minZ = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let maxZ = -Infinity;

  for (let i = 0; i < count; i++) {
    const x = positions[i * 3 + 0];
    const y = positions[i * 3 + 1];
    const z = positions[i * 3 + 2];
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (z < minZ) minZ = z;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
    if (z > maxZ) maxZ = z;
  }

  const cx = (minX + maxX) * 0.5;
  const cy = (minY + maxY) * 0.5;
  const cz = (minZ + maxZ) * 0.5;
  const sx = maxX - minX;
  const sy = maxY - minY;
  const sz = maxZ - minZ;
  const scale = Math.max(sx, sy, sz) || 1.0;

  for (let i = 0; i < count; i++) {
    positions[i * 3 + 0] = (positions[i * 3 + 0] - cx) / scale;
    positions[i * 3 + 1] = (positions[i * 3 + 1] - cy) / scale;
    positions[i * 3 + 2] = (positions[i * 3 + 2] - cz) / scale;
  }

  return downsampleCloud({ positions, colors, count }, PLY_MAX_DISPLAY_POINTS);
}

function downsampleCloud(cloud, maxCount) {
  if (cloud.count <= maxCount) return cloud;
  const step = Math.ceil(cloud.count / maxCount);
  const newCount = Math.ceil(cloud.count / step);
  const p = new Float32Array(newCount * 3);
  const c = new Uint8Array(newCount * 3);
  let w = 0;
  for (let i = 0; i < cloud.count; i += step) {
    p[w * 3 + 0] = cloud.positions[i * 3 + 0];
    p[w * 3 + 1] = cloud.positions[i * 3 + 1];
    p[w * 3 + 2] = cloud.positions[i * 3 + 2];
    c[w * 3 + 0] = cloud.colors[i * 3 + 0];
    c[w * 3 + 1] = cloud.colors[i * 3 + 1];
    c[w * 3 + 2] = cloud.colors[i * 3 + 2];
    w += 1;
  }
  return { positions: p, colors: c, count: w };
}

function applyToneFilter(r, g, b) {
  const mode = filterSelect.value;
  if (mode === "bw") {
    const gray = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    const c = Math.max(0, Math.min(255, gray * 1.28));
    return [c, c, c];
  }
  if (mode === "warm") {
    return [
      Math.min(255, r * 1.08 + 20),
      Math.min(255, g * 1.02 + 8),
      Math.max(0, b * 0.92 - 6),
    ];
  }
  if (mode === "apocalypse") {
    return [
      Math.max(0, r * 0.85 - 8),
      Math.min(255, g * 0.9 + 4),
      Math.min(255, b * 1.15 + 18),
    ];
  }
  return [r, g, b];
}

async function mountCanvasPointViewer(cloud) {
  const THREE = await import("/app/vendor/three.module.js");
  viewerWrap.innerHTML = "";
  viewerWrap.style.filter = "none";

  const { w, h } = getViewerDimensions();
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(w, h);
  renderer.setClearColor(0x0b121b, 1);
  viewerWrap.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const baseColors = new Float32Array(cloud.count * 3);
  for (let i = 0; i < cloud.count * 3; i++) {
    baseColors[i] = cloud.colors[i] / 255;
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute(
    "position",
    new THREE.BufferAttribute(cloud.positions.subarray(0, cloud.count * 3), 3)
  );
  const colorAttr = new THREE.BufferAttribute(new Float32Array(cloud.count * 3), 3);
  geometry.setAttribute("color", colorAttr);

  function defaultPointSize(count) {
    const scale = Math.pow(60000 / Math.max(count, 8000), 0.28);
    return Math.max(0.004, Math.min(0.012, 0.009 * scale));
  }

  const material = new THREE.PointsMaterial({
    size: defaultPointSize(cloud.count),
    sizeAttenuation: true,
    vertexColors: true,
    transparent: false,
  });
  const points = new THREE.Points(geometry, material);
  scene.add(points);

  const camera = new THREE.PerspectiveCamera(42, w / h, 0.001, 50);
  const orbit = { yaw: 2.4, pitch: -0.35, dist: 2.1 };
  let dragging = false;
  let lastX = 0;
  let lastY = 0;

  function updateCamera() {
    const cy = Math.cos(orbit.yaw);
    const sy = Math.sin(orbit.yaw);
    const cp = Math.cos(orbit.pitch);
    const sp = Math.sin(orbit.pitch);
    camera.position.set(orbit.dist * sy * cp, orbit.dist * sp, orbit.dist * cy * cp);
    camera.up.set(0, 1, 0);
    camera.lookAt(0, 0, 0);
  }

  function syncColors() {
    const colors = colorAttr.array;
    for (let i = 0; i < cloud.count; i++) {
      const [cr, cg, cb] = applyToneFilter(
        baseColors[i * 3] * 255,
        baseColors[i * 3 + 1] * 255,
        baseColors[i * 3 + 2] * 255
      );
      colors[i * 3] = cr / 255;
      colors[i * 3 + 1] = cg / 255;
      colors[i * 3 + 2] = cb / 255;
    }
    colorAttr.needsUpdate = true;
  }

  function renderFrame() {
    renderer.render(scene, camera);
  }

  updateCamera();
  syncColors();
  renderFrame();

  state.pointViewerRender = () => {
    syncColors();
    renderFrame();
  };

  const canvas = renderer.domElement;

  function onDown(e) {
    dragging = true;
    lastX = e.clientX;
    lastY = e.clientY;
  }
  function onMove(e) {
    if (!dragging) return;
    const dx = e.clientX - lastX;
    const dy = e.clientY - lastY;
    lastX = e.clientX;
    lastY = e.clientY;
    orbit.yaw += dx * 0.01;
    orbit.pitch += dy * 0.01;
    orbit.pitch = Math.max(-1.45, Math.min(1.45, orbit.pitch));
    updateCamera();
    renderFrame();
  }
  function onUp() {
    dragging = false;
  }
  function onWheel(e) {
    e.preventDefault();
    if (e.shiftKey) {
      material.size += e.deltaY * 0.00004;
      material.size = Math.max(0.003, Math.min(0.03, material.size));
      material.needsUpdate = true;
    } else {
      orbit.dist += e.deltaY * 0.002;
      orbit.dist = Math.max(0.6, Math.min(6.0, orbit.dist));
      updateCamera();
    }
    renderFrame();
  }
  function onResize() {
    const { w: nw, h: nh } = getViewerDimensions();
    renderer.setSize(nw, nh);
    camera.aspect = nw / nh;
    camera.updateProjectionMatrix();
    renderFrame();
  }

  canvas.addEventListener("mousedown", onDown);
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
  canvas.addEventListener("wheel", onWheel, { passive: false });
  window.addEventListener("resize", onResize);

  state.viewerCleanup = () => {
    state.pointViewerRender = null;
    canvas.removeEventListener("mousedown", onDown);
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    canvas.removeEventListener("wheel", onWheel);
    window.removeEventListener("resize", onResize);
    geometry.dispose();
    material.dispose();
    renderer.dispose();
    viewerWrap.innerHTML = "";
  };
}

function initFromQuery() {
  const params = new URLSearchParams(window.location.search);
  const taskId = params.get("task_id");
  if (!taskId) return;
  state.taskId = taskId;
  taskIdLabel.textContent = `Task ID: ${state.taskId}`;
  uploadLabel.textContent = "Upload done: --";
  downloadBtn.href = `/models/${taskId}.ply`;
  show("progress");
  statusLabel.textContent = "Status: loading";
  detailLabel.textContent = "Checking task status...";
  beginPolling();
}

initFromQuery();
