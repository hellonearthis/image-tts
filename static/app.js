/**
 * Image TTS Video Studio frontend.
 * Strictly adheres to Pure Functional Architecture:
 * - Pure transformation, formatting, grouping, validation, and state reduction functions
 * - Zero classes, zero `this`, zero module-scoped mutable state, zero in-place mutations
 */

const ACCENT_GROUP_LABELS = Object.freeze({
  af: "US English — Female",
  am: "US English — Male",
  bf: "British English — Female",
  bm: "British English — Male",
  ef: "Spanish — Female",
  em: "Spanish — Male",
  ff: "French — Female",
  hf: "Hindi — Female",
  hm: "Hindi — Male",
  if: "Italian — Female",
  im: "Italian — Male",
  jf: "Japanese — Female",
  jm: "Japanese — Male",
  pf: "Portuguese — Female",
  pm: "Portuguese — Male",
  zf: "Mandarin — Female",
  zm: "Mandarin — Male",
});

const SHORT_ACCENT_LABELS = Object.freeze({
  af: "US Female",
  am: "US Male",
  bf: "UK Female",
  bm: "UK Male",
  ef: "ES Female",
  em: "ES Male",
  ff: "FR Female",
  hf: "HI Female",
  hm: "HI Male",
  if: "IT Female",
  im: "IT Male",
  jf: "JA Female",
  jm: "JA Male",
  pf: "PT Female",
  pm: "PT Male",
  zf: "ZH Female",
  zm: "ZH Male",
});

const INITIAL_APP_STATE = Object.freeze({
  health: null,
  voices: Object.freeze([]),
  image: null,
  text: "",
  voice: "af_heart",
  speed: 1.2,
  resolution: "twitter_auto",
  padStart: 0.25,
  padEnd: 0.5,
  outputName: "",
  isPreviewing: false,
  isRendering: false,
  audioPreview: null,
  renderedVideo: null,
  outputs: Object.freeze([]),
  banner: null,
});

export function formatVoiceLabel(voiceId) {
  const parts = String(voiceId || "").split("_");
  const prefix = parts[0] || "";
  const rawName = parts.slice(1).join(" ") || voiceId;
  const displayName = rawName
    .split(" ")
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
  const region = SHORT_ACCENT_LABELS[prefix];
  return region ? `${displayName} (${region})` : displayName;
}

export function groupVoicesByAccent(voices) {
  const grouped = (voices || []).reduce((acc, voiceId) => {
    const prefix = String(voiceId).slice(0, 2).toLowerCase();
    const groupLabel = ACCENT_GROUP_LABELS[prefix] || "Other Voices";
    const existing = acc[groupLabel] || [];
    return {
      ...acc,
      [groupLabel]: [...existing, { id: voiceId, label: formatVoiceLabel(voiceId) }],
    };
  }, {});

  return Object.entries(grouped).map(([groupLabel, items]) => ({
    groupLabel,
    items: items.toSorted((a, b) => a.label.localeCompare(b.label)),
  }));
}

export function formatBytes(bytes) {
  const value = Number(bytes);
  if (!Number.isFinite(value) || value < 0) {
    return "0 B";
  }
  if (value < 1024) {
    return `${value} B`;
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatDuration(seconds) {
  const total = Number(seconds);
  if (!Number.isFinite(total) || total < 0) {
    return "0.0s";
  }
  if (total < 60) {
    return `${total.toFixed(1)}s`;
  }
  const mins = Math.floor(total / 60);
  const rem = Math.round(total % 60);
  return `${mins}m ${String(rem).padStart(2, "0")}s`;
}

export function estimateReadingSeconds(text, speed = 1.2) {
  const trimmed = String(text || "").trim();
  if (!trimmed) {
    return { chars: 0, words: 0, seconds: 0 };
  }
  const words = trimmed.split(/\s+/).filter(Boolean).length;
  const safeSpeed = Math.max(0.5, Number(speed) || 1.0);
  const wordsPerSecond = 2.6 * safeSpeed;
  return {
    chars: trimmed.length,
    words,
    seconds: Math.max(1, Math.round(words / wordsPerSecond)),
  };
}

export function validateRenderRequest(state) {
  if (!state.image || !state.image.dataUrl) {
    return { valid: false, error: "Please add an image first." };
  }
  if (!String(state.text || "").trim()) {
    return { valid: false, error: "Please enter narration text to speak." };
  }
  return { valid: true, error: null };
}

export function reduceAppState(state, action) {
  switch (action.type) {
    case "SET_HEALTH":
      return { ...state, health: action.health };
    case "SET_VOICES":
      return {
        ...state,
        voices: action.voices,
        voice: action.voices.includes(state.voice)
          ? state.voice
          : action.defaultVoice || action.voices[0] || "af_heart",
      };
    case "SET_IMAGE":
      return { ...state, image: action.image, banner: null };
    case "SET_IMAGE_DIMENSIONS":
      return state.image
        ? { ...state, image: { ...state.image, width: action.width, height: action.height } }
        : state;
    case "CLEAR_IMAGE":
      return { ...state, image: null };
    case "SET_FIELD":
      return { ...state, [action.field]: action.value };
    case "PREVIEW_START":
      return { ...state, isPreviewing: true, banner: { kind: "info", text: "Synthesizing audio preview..." } };
    case "PREVIEW_SUCCESS":
      return {
        ...state,
        isPreviewing: false,
        audioPreview: action.audioPreview,
        banner: { kind: "success", text: `Audio preview ready (${formatDuration(action.audioPreview.duration_seconds)}).` },
      };
    case "PREVIEW_ERROR":
      return { ...state, isPreviewing: false, banner: { kind: "error", text: action.error } };
    case "RENDER_START":
      return { ...state, isRendering: true, banner: { kind: "info", text: "Generating TTS audio and rendering MP4 video..." } };
    case "RENDER_SUCCESS":
      return {
        ...state,
        isRendering: false,
        renderedVideo: action.video,
        banner: { kind: "success", text: `Saved ${action.video.filename} to output folder.` },
      };
    case "RENDER_ERROR":
      return { ...state, isRendering: false, banner: { kind: "error", text: action.error } };
    case "SET_OUTPUTS":
      return { ...state, outputs: action.outputs };
    case "SELECT_OUTPUT_VIDEO":
      return {
        ...state,
        renderedVideo: {
          video_url: action.item.url,
          download_url: action.item.download_url,
          filename: action.item.filename,
          saved_path: action.item.saved_path,
          file_size_bytes: action.item.size_bytes,
          duration_seconds: null,
          width: null,
          height: null,
        },
      };
    case "SET_BANNER":
      return { ...state, banner: action.banner };
    default:
      return state;
  }
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("Could not read image file."));
    reader.readAsDataURL(file);
  });
}

function renderVoiceOptions(selectEl, voices, selectedVoice) {
  const groups = groupVoicesByAccent(voices);
  selectEl.replaceChildren();
  groups.forEach((group) => {
    const optgroup = document.createElement("optgroup");
    optgroup.label = group.groupLabel;
    group.items.forEach((item) => {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.label;
      if (item.id === selectedVoice) {
        option.selected = true;
      }
      optgroup.appendChild(option);
    });
    selectEl.appendChild(optgroup);
  });
}

function renderOutputsList(containerEl, outputs, onPlayItem) {
  containerEl.replaceChildren();
  if (!outputs || outputs.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted-meta";
    empty.textContent = "No MP4 videos saved yet.";
    containerEl.appendChild(empty);
    return;
  }

  outputs.forEach((item) => {
    const row = document.createElement("div");
    row.className = "output-row";

    const info = document.createElement("div");
    info.className = "output-info";

    const title = document.createElement("span");
    title.className = "output-name";
    title.textContent = item.filename;

    const meta = document.createElement("span");
    meta.className = "muted-meta";
    const dateText = item.modified_at ? new Date(item.modified_at).toLocaleString() : "";
    meta.textContent = `${formatBytes(item.size_bytes)} · ${dateText}`;

    info.append(title, meta);

    const actions = document.createElement("div");
    actions.className = "output-actions";

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn btn-secondary";
    playBtn.textContent = "Play";
    playBtn.addEventListener("click", () => onPlayItem(item));

    const dlLink = document.createElement("a");
    dlLink.className = "btn btn-secondary";
    dlLink.href = item.download_url;
    dlLink.download = item.filename;
    dlLink.textContent = "Download";

    actions.append(playBtn, dlLink);
    row.append(info, actions);
    containerEl.appendChild(row);
  });
}

function renderStateToDom(dom, state, onPlayOutput) {
  if (state.health) {
    if (state.health.ffmpeg_available) {
      dom.healthPill.textContent = `Ready · ${state.health.voices_count} voices · FFmpeg OK`;
      dom.healthPill.className = "status-pill status-ok";
    } else {
      dom.healthPill.textContent = "FFmpeg Missing";
      dom.healthPill.className = "status-pill status-warn";
    }
  }

  if (state.voices.length > 0 && dom.voiceSelect.options.length === 0) {
    renderVoiceOptions(dom.voiceSelect, state.voices, state.voice);
  } else if (dom.voiceSelect.value !== state.voice && state.voices.includes(state.voice)) {
    dom.voiceSelect.value = state.voice;
  }

  if (state.image) {
    dom.dropzoneEmpty.hidden = true;
    dom.imagePreviewWrap.hidden = false;
    dom.clearImageBtn.hidden = false;
    if (dom.imagePreview.getAttribute("src") !== state.image.dataUrl) {
      dom.imagePreview.src = state.image.dataUrl;
    }
    const dims = state.image.width && state.image.height
      ? `${state.image.width}×${state.image.height}`
      : "loading dimensions...";
    dom.imageMeta.textContent = `${state.image.filename} · ${dims} · ${formatBytes(state.image.sizeBytes)}`;
  } else {
    dom.dropzoneEmpty.hidden = false;
    dom.imagePreviewWrap.hidden = true;
    dom.clearImageBtn.hidden = true;
    dom.imagePreview.removeAttribute("src");
    dom.imageMeta.textContent = "";
  }

  const stats = estimateReadingSeconds(state.text, state.speed);
  dom.textStats.textContent = `${stats.chars} chars · ${stats.words} words · ~${formatDuration(stats.seconds)}`;
  dom.speedValue.textContent = `${Number(state.speed).toFixed(2)}x`;

  const busy = state.isPreviewing || state.isRendering;
  dom.previewTtsBtn.disabled = busy;
  dom.generateVideoBtn.disabled = busy;
  dom.previewTtsBtn.textContent = state.isPreviewing ? "Synthesizing..." : "Preview Audio";
  dom.generateVideoBtn.textContent = state.isRendering ? "Rendering MP4..." : "Generate Video";

  if (state.banner) {
    dom.statusBanner.hidden = false;
    dom.statusBanner.textContent = state.banner.text;
    dom.statusBanner.className = "status-banner" + (
      state.banner.kind === "error"
        ? " is-error"
        : state.banner.kind === "success"
          ? " is-success"
          : ""
    );
  } else {
    dom.statusBanner.hidden = true;
  }

  if (state.audioPreview) {
    dom.audioPreviewWrap.hidden = false;
    dom.audioPreviewMeta.textContent = `${formatDuration(state.audioPreview.duration_seconds)} · ${state.audioPreview.chunks} chunk(s)`;
    if (dom.audioPlayer.getAttribute("src") !== state.audioPreview.audio_url) {
      dom.audioPlayer.src = state.audioPreview.audio_url;
    }
  } else {
    dom.audioPreviewWrap.hidden = true;
  }

  if (state.renderedVideo) {
    dom.videoEmpty.hidden = true;
    dom.videoResultWrap.hidden = false;
    dom.downloadVideoBtn.hidden = false;
    dom.downloadVideoBtn.href = state.renderedVideo.download_url;
    dom.downloadVideoBtn.download = state.renderedVideo.filename;

    if (dom.videoPlayer.getAttribute("src") !== state.renderedVideo.video_url) {
      dom.videoPlayer.src = state.renderedVideo.video_url;
    }

    const badges = [
      state.renderedVideo.width && state.renderedVideo.height
        ? `${state.renderedVideo.width}×${state.renderedVideo.height}`
        : null,
      state.renderedVideo.duration_seconds !== null && state.renderedVideo.duration_seconds !== undefined
        ? formatDuration(state.renderedVideo.duration_seconds)
        : null,
      state.renderedVideo.file_size_bytes !== null && state.renderedVideo.file_size_bytes !== undefined
        ? formatBytes(state.renderedVideo.file_size_bytes)
        : null,
    ].filter(Boolean);

    dom.videoBadges.replaceChildren(
      ...badges.map((text) => {
        const span = document.createElement("span");
        span.className = "badge";
        span.textContent = text;
        return span;
      }),
    );
    dom.videoSavedPath.textContent = `Saved to: ${state.renderedVideo.saved_path}`;
  } else {
    dom.videoEmpty.hidden = false;
    dom.videoResultWrap.hidden = true;
    dom.downloadVideoBtn.hidden = true;
  }

  renderOutputsList(dom.outputsList, state.outputs, onPlayOutput);
}

function bootstrapApp() {
  const dom = {
    healthPill: document.getElementById("health-pill"),
    openOutputBtn: document.getElementById("open-output-btn"),
    clearImageBtn: document.getElementById("clear-image-btn"),
    imageDropzone: document.getElementById("image-dropzone"),
    imageInput: document.getElementById("image-input"),
    dropzoneEmpty: document.getElementById("dropzone-empty"),
    imagePreviewWrap: document.getElementById("image-preview-wrap"),
    imagePreview: document.getElementById("image-preview"),
    imageMeta: document.getElementById("image-meta"),
    videoEmpty: document.getElementById("video-empty"),
    videoResultWrap: document.getElementById("video-result-wrap"),
    videoPlayer: document.getElementById("video-player"),
    videoBadges: document.getElementById("video-badges"),
    videoSavedPath: document.getElementById("video-saved-path"),
    downloadVideoBtn: document.getElementById("download-video-btn"),
    textStats: document.getElementById("text-stats"),
    scriptInput: document.getElementById("script-input"),
    voiceSelect: document.getElementById("voice-select"),
    speedRange: document.getElementById("speed-range"),
    speedValue: document.getElementById("speed-value"),
    resolutionSelect: document.getElementById("resolution-select"),
    outputNameInput: document.getElementById("output-name-input"),
    padStartInput: document.getElementById("pad-start-input"),
    padEndInput: document.getElementById("pad-end-input"),
    previewTtsBtn: document.getElementById("preview-tts-btn"),
    generateVideoBtn: document.getElementById("generate-video-btn"),
    statusBanner: document.getElementById("status-banner"),
    audioPreviewWrap: document.getElementById("audio-preview-wrap"),
    audioPreviewMeta: document.getElementById("audio-preview-meta"),
    audioPlayer: document.getElementById("audio-player"),
    refreshOutputsBtn: document.getElementById("refresh-outputs-btn"),
    outputsList: document.getElementById("outputs-list"),
  };

  // State store strictly encapsulated inside the imperative shell boundary.
  const store = { current: INITIAL_APP_STATE };
  const onPlayOutput = (item) => {
    dispatch({ type: "SELECT_OUTPUT_VIDEO", item });
  };
  const dispatch = (action) => {
    store.current = reduceAppState(store.current, action);
    renderStateToDom(dom, store.current, onPlayOutput);
  };

  const loadImageFile = async (file) => {
    if (!file || !String(file.type || "").startsWith("image/")) {
      dispatch({
        type: "SET_BANNER",
        banner: { kind: "error", text: "Selected file is not a supported image." },
      });
      return;
    }
    try {
      const dataUrl = await readFileAsDataUrl(file);
      dispatch({
        type: "SET_IMAGE",
        image: {
          filename: file.name || "pasted_image.png",
          sizeBytes: file.size,
          dataUrl,
          width: null,
          height: null,
        },
      });
    } catch (err) {
      dispatch({
        type: "SET_BANNER",
        banner: { kind: "error", text: err.message },
      });
    }
  };

  const refreshOutputs = async () => {
    try {
      const data = await fetchJson("/api/outputs");
      dispatch({ type: "SET_OUTPUTS", outputs: data.outputs || [] });
    } catch {
      // Keep UI usable even if outputs refresh fails transiently.
    }
  };

  dom.imagePreview.addEventListener("load", () => {
    dispatch({
      type: "SET_IMAGE_DIMENSIONS",
      width: dom.imagePreview.naturalWidth,
      height: dom.imagePreview.naturalHeight,
    });
  });

  dom.imageDropzone.addEventListener("click", () => dom.imageInput.click());
  dom.imageDropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      dom.imageInput.click();
    }
  });
  dom.imageInput.addEventListener("change", () => {
    const file = dom.imageInput.files && dom.imageInput.files[0];
    if (file) {
      loadImageFile(file);
    }
  });

  dom.imageDropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    dom.imageDropzone.classList.add("is-dragover");
  });
  dom.imageDropzone.addEventListener("dragleave", () => {
    dom.imageDropzone.classList.remove("is-dragover");
  });
  dom.imageDropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    dom.imageDropzone.classList.remove("is-dragover");
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) {
      loadImageFile(file);
    }
  });

  document.addEventListener("paste", (event) => {
    const items = event.clipboardData && event.clipboardData.items;
    if (!items) {
      return;
    }
    const imageItem = Array.from(items).find((item) => item.type.startsWith("image/"));
    if (imageItem) {
      const file = imageItem.getAsFile();
      if (file) {
        loadImageFile(file);
      }
    }
  });

  dom.clearImageBtn.addEventListener("click", () => {
    dom.imageInput.value = "";
    dispatch({ type: "CLEAR_IMAGE" });
  });

  dom.scriptInput.addEventListener("input", () => {
    dispatch({ type: "SET_FIELD", field: "text", value: dom.scriptInput.value });
  });
  dom.voiceSelect.addEventListener("change", () => {
    dispatch({ type: "SET_FIELD", field: "voice", value: dom.voiceSelect.value });
  });
  dom.speedRange.addEventListener("input", () => {
    dispatch({ type: "SET_FIELD", field: "speed", value: Number(dom.speedRange.value) });
  });
  dom.resolutionSelect.addEventListener("change", () => {
    dispatch({ type: "SET_FIELD", field: "resolution", value: dom.resolutionSelect.value });
  });
  dom.outputNameInput.addEventListener("input", () => {
    dispatch({ type: "SET_FIELD", field: "outputName", value: dom.outputNameInput.value });
  });
  dom.padStartInput.addEventListener("input", () => {
    dispatch({ type: "SET_FIELD", field: "padStart", value: Number(dom.padStartInput.value) || 0 });
  });
  dom.padEndInput.addEventListener("input", () => {
    dispatch({ type: "SET_FIELD", field: "padEnd", value: Number(dom.padEndInput.value) || 0 });
  });

  dom.previewTtsBtn.addEventListener("click", async () => {
    const current = store.current;
    if (!String(current.text || "").trim()) {
      dispatch({ type: "PREVIEW_ERROR", error: "Please enter narration text to preview." });
      return;
    }
    dispatch({ type: "PREVIEW_START" });
    try {
      const data = await fetchJson("/api/preview-tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: current.text,
          voice: current.voice,
          speed: current.speed,
          pad_start: current.padStart,
          pad_end: current.padEnd,
        }),
      });
      dispatch({ type: "PREVIEW_SUCCESS", audioPreview: data });
      dom.audioPlayer.play().catch(() => {});
    } catch (err) {
      dispatch({ type: "PREVIEW_ERROR", error: err.message });
    }
  });

  dom.generateVideoBtn.addEventListener("click", async () => {
    const current = store.current;
    const validation = validateRenderRequest(current);
    if (!validation.valid) {
      dispatch({ type: "RENDER_ERROR", error: validation.error });
      return;
    }
    dispatch({ type: "RENDER_START" });
    try {
      const data = await fetchJson("/api/render-video", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          image_data_url: current.image.dataUrl,
          image_filename: current.image.filename,
          text: current.text,
          voice: current.voice,
          speed: current.speed,
          resolution: current.resolution,
          pad_start: current.padStart,
          pad_end: current.padEnd,
          output_name: current.outputName,
        }),
      });
      dispatch({ type: "RENDER_SUCCESS", video: data });
      await refreshOutputs();
    } catch (err) {
      dispatch({ type: "RENDER_ERROR", error: err.message });
    }
  });

  dom.openOutputBtn.addEventListener("click", async () => {
    try {
      await fetchJson("/api/open-output-folder", { method: "POST" });
    } catch (err) {
      dispatch({ type: "SET_BANNER", banner: { kind: "error", text: err.message } });
    }
  });

  dom.refreshOutputsBtn.addEventListener("click", refreshOutputs);

  renderStateToDom(dom, store.current, onPlayOutput);

  Promise.all([
    fetchJson("/api/health").then((health) => dispatch({ type: "SET_HEALTH", health })),
    fetchJson("/api/voices").then((data) =>
      dispatch({
        type: "SET_VOICES",
        voices: data.voices || [],
        defaultVoice: data.default_voice || "af_heart",
      }),
    ),
    refreshOutputs(),
  ]).catch((err) => {
    dom.healthPill.textContent = "Server Error";
    dom.healthPill.className = "status-pill status-error";
    dispatch({ type: "SET_BANNER", banner: { kind: "error", text: err.message } });
  });
}

if (typeof document !== "undefined") {
  bootstrapApp();
}
