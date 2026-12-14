(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const LOCAL_STORYBOARDS_KEY = "aza_flow_storyboards_v1";
  const MAX_LOCAL_STORYBOARDS = 20;

  const PRESETS = {
    neon_monologue: {
      title: "Neon Rain Monologue",
      aspect_ratio: "9:16",
      backend: "hybrid",
      shots: 4,
      prompt:
        "In neon-drenched rain on an overpass above Midnight Station, Zoe pauses beneath a flickering cyan sign and delivers a quiet monologue about memory, Pocket Linux, and living signal.",
    },
    cyber_atelier: {
      title: "Cyber Atelier Midnight",
      aspect_ratio: "16:9",
      backend: "hybrid",
      shots: 4,
      prompt:
        "Inside a warm subterranean cyber-atelier lined with oscilloscope tubes and stitched chapbooks, Zoe tunes an analog pocket synth as amber dawn pierces the skylight.",
    },
    desert_horizon: {
      title: "Solar Desert Horizon",
      aspect_ratio: "9:16",
      backend: "open_weights",
      shots: 4,
      prompt:
        "Across a windswept obsidian salt flat at golden hour, a lone sound-scout follows a harmonic pulse toward a mirrored monolith reflecting twin suns.",
    },
  };

  const SHOT_ARCHETYPES = [
    {
      beat: "Establishing Atmosphere",
      camera: "Slow Anamorphic Push-In",
      lighting: "Volumetric Neon Cyan & Rain Mist",
      emotion: "Contemplative Wonder",
      lensMm: "28mm T1.5",
    },
    {
      beat: "Character Anchor Close-Up",
      camera: "Subtle Handheld Drift",
      lighting: "Key Rim Magenta + Warm Skin Fill",
      emotion: "Quiet Conviction",
      lensMm: "50mm T1.2",
    },
    {
      beat: "Kinetic Dialogue Turn",
      camera: "Orbital Parallax Track",
      lighting: "High-Contrast Split Sodium & Cyan",
      emotion: "Electric Focus",
      lensMm: "35mm T1.4",
    },
    {
      beat: "Tactile Detail Insert",
      camera: "Macro Dolly Glide",
      lighting: "Focused Amber Specular Glow",
      emotion: "Intimate Precision",
      lensMm: "85mm Macro",
    },
    {
      beat: "Horizon Reveal",
      camera: "Crane Rise & Tilt",
      lighting: "Atmospheric Violet Dusk Rays",
      emotion: "Expansive Resolve",
      lensMm: "24mm Anamorphic",
    },
    {
      beat: "Crystallized Finale",
      camera: "Locked Tripod Pull-Back",
      lighting: "Golden Crest + Deep AMOLED Shadow",
      emotion: "Luminous Stillness",
      lensMm: "40mm Cinema",
    },
  ];

  const state = {
    bridge: null,
    initialized: false,
    inZoeMode: false,
    activeSubtab: "chat",
    firstFlowOpenDone: false,
    isPlaying: false,
    rafId: null,
    lastTickTs: 0,
    lastDrawTs: 0,
    shotElapsedSec: 0,
    activeShotIndex: 0,
    currentStoryboard: null,
    savedStoryboards: [],
    keyframes: [],
    serverState: null,
    busyGenerating: false,
    busyExporting: false,
    exportBlobUrl: null,
  };

  // =========================================================================
  // 1. UTILITIES, ESCAPING & OFFLINE DETECTION
  // =========================================================================
  function isOffline() {
    if (!navigator.onLine) return true;
    try {
      if (state.bridge && typeof state.bridge.isOfflineApk === "function" && state.bridge.isOfflineApk()) {
        return true;
      }
    } catch (_) {}
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.isOfflineApk === "function" && window.ZoeAndroid.isOfflineApk()) {
        return true;
      }
    } catch (_) {}
    const params = new URLSearchParams(window.location.search);
    if (params.get("offline_apk") === "1") return true;
    return window.location.hostname === "zoe.local";
  }

  function escapeXml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function haptic(kind = "key") {
    try {
      if (typeof window.azaHaptic === "function") {
        window.azaHaptic(kind);
      }
    } catch (_) {}
  }

  function toast(msg, kind = "info") {
    try {
      if (typeof window.azaToast === "function") {
        window.azaToast(msg, { kind });
      }
    } catch (_) {}
  }

  async function api(url, opts = {}) {
    if (state.bridge && typeof state.bridge.apiFetch === "function") {
      return state.bridge.apiFetch(url, opts);
    }
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    if (!res.ok) {
      const txt = await res.text().catch(() => res.statusText);
      throw new Error(txt || `HTTP ${res.status}`);
    }
    return res.json();
  }

  function fnv1aHash(str) {
    let h = 0x811c9dc5;
    const s = String(str || "");
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h >>> 0;
  }

  function clampShots(val) {
    const n = parseInt(val, 10);
    if (!Number.isFinite(n)) return 4;
    return Math.max(2, Math.min(6, n));
  }

  // =========================================================================
  // 2. DETERMINISTIC INT8 CONTINUITY & KLOSTER K_phi(p) OFFLINE ENGINE
  // =========================================================================
  function buildInt8AnchorEmbedding(seedText, anchorKey, shotIdx) {
    const dim = 64;
    const vec = new Int8Array(dim);
    const baseSeed = fnv1aHash(`${anchorKey}::anchor`);
    const shotSeed = fnv1aHash(`${seedText}::shot-${shotIdx}`);
    for (let i = 0; i < dim; i++) {
      // Shared character/world identity (82% weight) + shot progression modulation (18% weight)
      const shared = Math.sin((baseSeed % 997) * 0.13 + i * 0.41) * 96;
      const local = Math.cos((shotSeed % 991) * 0.17 + i * 0.29 + shotIdx * 0.22) * 26;
      const q = Math.round(Math.max(-127, Math.min(127, shared + local)));
      vec[i] = q;
    }
    return vec;
  }

  function int8CosineSimilarity(a, b) {
    let dot = 0;
    let normA = 0;
    let normB = 0;
    const len = Math.min(a.length, b.length);
    for (let i = 0; i < len; i++) {
      dot += a[i] * b[i];
      normA += a[i] * a[i];
      normB += b[i] * b[i];
    }
    if (normA <= 0 || normB <= 0) return 0.88;
    const cos = dot / (Math.sqrt(normA) * Math.sqrt(normB));
    return Math.max(0, Math.min(1, (cos + 1) * 0.5 * 0.24 + cos * 0.76));
  }

  function computeShotKloster(continuityScores, shotCount) {
    const phi = (window.CreativeStudio && typeof window.CreativeStudio.getBreadthPhi === "function")
      ? window.CreativeStudio.getBreadthPhi()
      : "shannon";
    const tau = 0.15;
    const rawWeights = [];
    for (let i = 0; i < shotCount; i++) {
      const c = continuityScores[Math.min(i, Math.max(0, continuityScores.length - 1))] ?? 0.91;
      rawWeights.push(Math.max(0.05, c * (1.08 - i * 0.06)));
    }
    // Add two pruned speculative alternative takes so A_tau reflects viable shot survivors
    rawWeights.push(0.09, 0.05);
    const sum = rawWeights.reduce((acc, v) => acc + v, 0) || 1;
    const probs = rawWeights.map((v) => v / sum);
    const aTau = probs.filter((p) => p > tau).length;

    let klVal = 0;
    if (window.ResonanceStudio && typeof window.ResonanceStudio.computeKlosterOverProbs === "function") {
      klVal = window.ResonanceStudio.computeKlosterOverProbs(probs, phi).value;
    } else {
      for (const p of probs) {
        if (p > 0 && p < 1) klVal += -p * Math.log2(p);
      }
    }
    const decision = aTau >= 3 ? "act" : (aTau >= 2 ? "explore" : "recalibrate");
    return {
      tau,
      phi,
      a_tau: aTau,
      value: +klVal.toFixed(3),
      decision,
    };
  }

  function extractPromptTitle(prompt) {
    const clean = String(prompt || "").trim();
    if (!clean) return "Untitled Flow Sequence";
    for (const p of Object.values(PRESETS)) {
      if (p.prompt === clean) return p.title;
    }
    const words = clean.replace(/[^\w\s'-]/g, " ").trim().split(/\s+/).slice(0, 5);
    return words.join(" ") || "Flow Storyboard";
  }

  function buildDialogueBeat(prompt, idx, total, seed) {
    const lines = [
      "Every frame remembers the pulse that woke it.",
      "Hold the keyframe steady — let the rain carry the cut.",
      "Silicon breathes easiest when nothing is wasted.",
      "Listen past the static: the horizon is answering back.",
      "Four watts in the palm, an entire cinema in the dark.",
      "Cut on stillness; let the resonance finish the line.",
    ];
    const snippetWords = String(prompt || "")
      .replace(/[^\w\s,'-]/g, "")
      .trim()
      .split(/\s+/)
      .filter((w) => w.length > 3);
    const motif = snippetWords.length
      ? snippetWords[(seed + idx * 3) % snippetWords.length].toLowerCase()
      : "signal";
    const base = lines[(seed + idx) % lines.length];
    if (idx === 0) return `"Look at the ${motif} — ${base.charAt(0).toLowerCase()}${base.slice(1)}"`;
    if (idx === total - 1) return `"${base}"`;
    return `"${base.replace(/\.$/, "")} — right through the ${motif}."`;
  }

  function generateLocalStoryboard(opts = {}) {
    const prompt = String(opts.prompt || PRESETS.neon_monologue.prompt).trim() || PRESETS.neon_monologue.prompt;
    const shotCount = clampShots(opts.shots || 4);
    const backend = ["hybrid", "google_flow", "open_weights"].includes(opts.backend) ? opts.backend : "hybrid";
    const aspectRatio = ["9:16", "16:9", "1:1"].includes(opts.aspect_ratio) ? opts.aspect_ratio : "9:16";
    const keyframe = String(opts.keyframe || "").trim();
    const source = String(opts.source || (isOffline() ? "offline_local" : "local"));

    const seed = fnv1aHash(`${prompt}|${shotCount}|${backend}|${aspectRatio}|${keyframe}`);
    const id = opts.id || `flow-${seed.toString(16).padStart(8, "0")}-${Date.now().toString(36).slice(-4)}`;
    const title = opts.title || extractPromptTitle(prompt);

    const warmTheme = /desert|sun|amber|golden|warm|dawn|atelier|tube/i.test(prompt);
    const anchorKey = keyframe || title.toLowerCase();
    const embeddings = [];
    const shots = [];

    const resMap = {
      "9:16": "720x1280",
      "16:9": "1280x720",
      "1:1": "1024x1024",
    };

    for (let i = 0; i < shotCount; i++) {
      const arch = SHOT_ARCHETYPES[i % SHOT_ARCHETYPES.length];
      const shotNum = i + 1;
      const durationSec = +(2.8 + ((seed + i * 7) % 5) * 0.4).toFixed(1);
      const lighting = warmTheme && i % 2 === 0
        ? "Golden Hour Amber Rim + Deep Obsidian Fill"
        : arch.lighting;
      const dialogue = buildDialogueBeat(prompt, i, shotCount, seed);
      const motionPrompt = `${arch.camera} (${arch.lensMm}): ${prompt.slice(0, 140)} — ${arch.beat.toLowerCase()}, ${lighting.toLowerCase()}.`;
      const shotSeed = (seed + i * 104729) >>> 0;

      const veoSpec = {
        provider: backend === "open_weights" ? "veo_reference_disabled" : "google_flow_veo",
        model: "veo-2.0-generate-001",
        shot_number: shotNum,
        aspect_ratio: aspectRatio,
        duration_seconds: durationSec,
        camera_motion: arch.camera,
        lighting_rig: lighting,
        character_keyframe: keyframe || "auto_protagonist_anchor_v1",
        prompt: motionPrompt,
        dialogue_track: dialogue,
        seed: shotSeed,
      };

      const workerPayload = {
        provider: backend === "google_flow" ? "standby_open_weights" : "open_weights_worker",
        engine: "wan2.1-i2v-14b-int8",
        shot_number: shotNum,
        resolution: resMap[aspectRatio] || "720x1280",
        fps: 24,
        num_frames: Math.round(durationSec * 24),
        guidance_scale: 5.5,
        control_keyframe: keyframe || "latent_anchor_0",
        camera_lora: arch.camera.toLowerCase().replace(/[^a-z0-9]+/g, "_"),
        prompt: motionPrompt,
        seed: shotSeed,
      };

      embeddings.push(buildInt8AnchorEmbedding(prompt, anchorKey, i));
      shots.push({
        shot_number: shotNum,
        beat_title: arch.beat,
        dialogue,
        emotion: arch.emotion,
        motion_prompt: motionPrompt,
        camera_move: arch.camera,
        lighting,
        duration_sec: durationSec,
        veo_spec: veoSpec,
        worker_payload: workerPayload,
      });
    }

    const continuityScores = [];
    for (let i = 0; i < embeddings.length - 1; i++) {
      continuityScores.push(+int8CosineSimilarity(embeddings[i], embeddings[i + 1]).toFixed(4));
    }
    if (!continuityScores.length) continuityScores.push(0.95);
    const meanContinuity = +(
      continuityScores.reduce((acc, v) => acc + v, 0) / continuityScores.length
    ).toFixed(4);

    const kloster = computeShotKloster(continuityScores, shotCount);

    return {
      id,
      title,
      prompt,
      backend,
      aspect_ratio: aspectRatio,
      keyframe,
      source,
      created_at: Date.now() / 1000,
      shots,
      continuity_scores: continuityScores,
      mean_continuity: meanContinuity,
      kloster,
    };
  }

  function normalizeContinuityPct(rawVal) {
    const n = Number(rawVal);
    if (!Number.isFinite(n) || n <= 0) return null;
    return n <= 1.05 ? n * 100 : Math.min(100, n);
  }

  function normalizeStoryboard(raw) {
    if (!raw || typeof raw !== "object") {
      return generateLocalStoryboard(PRESETS.neon_monologue);
    }
    const rawShots = Array.isArray(raw.shots) && raw.shots.length ? raw.shots : null;
    if (!rawShots) {
      return generateLocalStoryboard({
        id: raw.id,
        title: raw.title,
        prompt: raw.prompt,
        shots: 4,
        backend: raw.backend,
        aspect_ratio: raw.aspect_ratio,
        keyframe: raw.keyframe,
      });
    }
    const aspect = ["9:16", "16:9", "1:1"].includes(raw.aspect_ratio) ? raw.aspect_ratio : "9:16";
    const backend = ["hybrid", "google_flow", "open_weights"].includes(raw.backend) ? raw.backend : "hybrid";
    const shots = rawShots.map((s, idx) => {
      const arch = SHOT_ARCHETYPES[idx % SHOT_ARCHETYPES.length];
      const dur = Number(s.duration_sec ?? s.duration ?? 3.2);
      return {
        shot_number: Number(s.shot_number) || idx + 1,
        beat_title: String(s.beat_title || s.title || arch.beat),
        dialogue: String(s.dialogue || ""),
        emotion: String(s.emotion || arch.emotion),
        motion_prompt: String(s.motion_prompt || s.prompt || ""),
        camera_move: String(s.camera_move || arch.camera),
        lighting: String(s.lighting || arch.lighting),
        duration_sec: Number.isFinite(dur) && dur > 0.4 ? +dur.toFixed(1) : 3.2,
        veo_spec: (s.veo_spec && typeof s.veo_spec === "object") ? s.veo_spec : {},
        worker_payload: (s.worker_payload && typeof s.worker_payload === "object") ? s.worker_payload : {},
      };
    });

    const cScores = Array.isArray(raw.continuity_scores) ? raw.continuity_scores.map(Number).filter(Number.isFinite) : [];
    let meanC = Number(raw.mean_continuity);
    if (!Number.isFinite(meanC)) {
      meanC = cScores.length ? cScores.reduce((a, b) => a + b, 0) / cScores.length : 0.93;
    }

    const kl = (raw.kloster && typeof raw.kloster === "object")
      ? raw.kloster
      : computeShotKloster(cScores.length ? cScores : [0.93], shots.length);

    return {
      id: String(raw.id || `flow-${Date.now().toString(36)}`),
      title: String(raw.title || extractPromptTitle(raw.prompt)),
      prompt: String(raw.prompt || ""),
      backend,
      aspect_ratio: aspect,
      keyframe: String(raw.keyframe || ""),
      source: String(raw.source || "hybrid"),
      created_at: Number(raw.created_at || raw.ts || Date.now() / 1000),
      shots,
      continuity_scores: cScores,
      mean_continuity: meanC,
      kloster: kl,
    };
  }

  // =========================================================================
  // 3. LOCAL STORAGE PERSISTENCE (aza_flow_storyboards_v1)
  // =========================================================================
  function loadLocalStoryboards() {
    try {
      const raw = localStorage.getItem(LOCAL_STORYBOARDS_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed.filter((it) => it && typeof it === "object" && it.id).map(normalizeStoryboard);
    } catch (_) {
      return [];
    }
  }

  function saveLocalStoryboards(list) {
    const clean = (Array.isArray(list) ? list : []).slice(0, MAX_LOCAL_STORYBOARDS);
    try {
      localStorage.setItem(LOCAL_STORYBOARDS_KEY, JSON.stringify(clean));
    } catch (_) {}
  }

  function upsertSavedStoryboard(sb) {
    const norm = normalizeStoryboard(sb);
    const merged = [norm, ...state.savedStoryboards.filter((item) => item.id !== norm.id)].slice(0, MAX_LOCAL_STORYBOARDS);
    state.savedStoryboards = merged;
    saveLocalStoryboards(merged);
    renderSavedList();
    return norm;
  }

  function removeSavedStoryboardLocal(id) {
    state.savedStoryboards = state.savedStoryboards.filter((item) => item.id !== id);
    saveLocalStoryboards(state.savedStoryboards);
    renderSavedList();
  }

  function mergeServerAndLocalStoryboards(serverList) {
    const byId = new Map();
    for (const s of (Array.isArray(serverList) ? serverList : [])) {
      if (s && typeof s === "object" && s.id) {
        const norm = normalizeStoryboard(s);
        byId.set(norm.id, norm);
      }
    }
    for (const loc of loadLocalStoryboards()) {
      if (!byId.has(loc.id)) {
        byId.set(loc.id, loc);
      }
    }
    state.savedStoryboards = Array.from(byId.values()).slice(0, MAX_LOCAL_STORYBOARDS);
    saveLocalStoryboards(state.savedStoryboards);
    renderSavedList();
  }

  // =========================================================================
  // 4. STRICT RAF & LIFECYCLE DISCIPLINE + CINEMA VIEWFINDER (Canvas2D)
  // =========================================================================
  function getCanvasFpsCap() {
    try {
      const cap = window.AzaSymbiosis?.getPlan?.()?.phone_to_app?.canvas_fps_cap;
      return typeof cap === "number" && Number.isFinite(cap) ? cap : 60;
    } catch (_) {
      return 60;
    }
  }

  function canRunViewfinderRaf() {
    const canvasFpsCap = getCanvasFpsCap();
    return Boolean(
      state.inZoeMode &&
      state.activeSubtab === "flow" &&
      state.isPlaying &&
      !document.hidden &&
      canvasFpsCap > 0
    );
  }

  function stopViewfinderRaf() {
    if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
    state.lastTickTs = 0;
  }

  function syncPlayButtonUI() {
    const btn = $("flow-btn-play");
    if (!btn) return;
    const cap = getCanvasFpsCap();
    if (state.isPlaying && cap <= 0) {
      btn.textContent = "⏸ Eco Paused (0 FPS)";
      btn.className = "pill-btn";
    } else if (state.isPlaying) {
      btn.textContent = "⏸ Pause Animatic";
      btn.className = "pill-btn green";
    } else {
      btn.textContent = "▶ Play Animatic";
      btn.className = "pill-btn primary";
    }
  }

  function syncLifecycle() {
    if (!canRunViewfinderRaf()) {
      stopViewfinderRaf();
      syncPlayButtonUI();
      if (state.inZoeMode && state.activeSubtab === "flow" && !document.hidden && state.currentStoryboard) {
        drawViewfinderFrame(state.shotElapsedSec);
      }
      return;
    }
    syncPlayButtonUI();
    if (state.rafId === null) {
      state.lastTickTs = 0;
      state.lastDrawTs = 0;
      state.rafId = requestAnimationFrame(viewfinderLoop);
    }
  }

  function viewfinderLoop(ts) {
    if (!canRunViewfinderRaf()) {
      stopViewfinderRaf();
      syncPlayButtonUI();
      return;
    }

    const cap = getCanvasFpsCap();
    if (cap <= 0) {
      stopViewfinderRaf();
      syncPlayButtonUI();
      return;
    }

    if (!state.lastTickTs) state.lastTickTs = ts;
    const dtSec = Math.min(0.12, Math.max(0, (ts - state.lastTickTs) / 1000));
    state.lastTickTs = ts;

    const sb = state.currentStoryboard;
    if (sb && sb.shots.length) {
      const curShot = sb.shots[state.activeShotIndex] || sb.shots[0];
      const dur = Math.max(1.2, Number(curShot.duration_sec) || 3.2);
      state.shotElapsedSec += dtSec;
      if (state.shotElapsedSec >= dur) {
        state.shotElapsedSec = 0;
        const nextIdx = (state.activeShotIndex + 1) % sb.shots.length;
        setActiveShot(nextIdx, { fromPlayback: true });
      }
    }

    const minFrameMs = cap < 60 ? 1000 / cap : 0;
    if (!minFrameMs || ts - state.lastDrawTs >= minFrameMs) {
      state.lastDrawTs = ts;
      drawViewfinderFrame(state.shotElapsedSec);
    }

    state.rafId = requestAnimationFrame(viewfinderLoop);
  }

  function resolveLightingPalette(lighting, emotion) {
    const text = `${lighting || ""} ${emotion || ""}`.toLowerCase();
    if (/warm|amber|golden|desert|sun|dawn|sodium|copper/.test(text)) {
      return {
        bgTop: "#140a06",
        bgMid: "#2c150b",
        bgBot: "#08060a",
        primary: "#fbbf24",
        secondary: "#f472b6",
        rim: "#fde68a",
        haze: "rgba(251, 191, 36, 0.22)",
      };
    }
    if (/violet|magenta|purple|dusk|atelier|dream/.test(text)) {
      return {
        bgTop: "#0c0718",
        bgMid: "#1e1136",
        bgBot: "#060810",
        primary: "#c084fc",
        secondary: "#22d3ee",
        rim: "#f5d0fe",
        haze: "rgba(192, 132, 252, 0.22)",
      };
    }
    return {
      bgTop: "#050b16",
      bgMid: "#0c2138",
      bgBot: "#04070d",
      primary: "#22d3ee",
      secondary: "#c084fc",
      rim: "#67e8f9",
      haze: "rgba(34, 211, 238, 0.22)",
    };
  }

  function computeCameraTransform(cameraMove, progress, tSec, vw, vh) {
    const mv = String(cameraMove || "").toLowerCase();
    let scale = 1.04;
    let tx = 0;
    let ty = 0;
    let roll = 0;

    if (/pull|back|wide|reveal/.test(mv)) {
      scale = 1.18 - 0.14 * progress;
    } else if (/push|dolly|zoom|macro|in/.test(mv)) {
      scale = 1.0 + 0.17 * progress;
    } else if (/orbit|track|pan|parallax/.test(mv)) {
      scale = 1.08;
      tx = Math.sin((progress - 0.5) * Math.PI) * (vw * 0.1);
    } else if (/crane|tilt|rise/.test(mv)) {
      scale = 1.07;
      ty = (0.5 - progress) * (vh * 0.1);
    }

    if (/handheld|drift|kinetic/.test(mv)) {
      tx += Math.sin(tSec * 2.3) * 4.2 + Math.cos(tSec * 3.7) * 1.6;
      ty += Math.cos(tSec * 1.9) * 3.2;
      roll = Math.sin(tSec * 1.6) * 0.014;
    }
    return { scale, tx, ty, roll };
  }

  function wrapCanvasLines(ctx, text, maxWidth, maxLines = 2) {
    const words = String(text || "").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const lines = [];
    let current = words[0];
    for (let i = 1; i < words.length; i++) {
      const candidate = `${current} ${words[i]}`;
      if (ctx.measureText(candidate).width <= maxWidth) {
        current = candidate;
      } else {
        lines.push(current);
        current = words[i];
        if (lines.length >= maxLines - 1) {
          for (let j = i + 1; j < words.length; j++) {
            const nextCand = `${current} ${words[j]}`;
            if (ctx.measureText(nextCand).width <= maxWidth - 12) {
              current = nextCand;
            } else {
              current += "…";
              break;
            }
          }
          break;
        }
      }
    }
    if (lines.length < maxLines && current) lines.push(current);
    return lines;
  }

  function formatTimecode(sb, shotIdx, shotSec) {
    if (!sb || !sb.shots.length) return "00:00:00:00";
    let prior = 0;
    for (let i = 0; i < shotIdx; i++) {
      prior += Number(sb.shots[i]?.duration_sec) || 3.2;
    }
    const total = Math.max(0, prior + shotSec);
    const mins = Math.floor(total / 60);
    const secs = Math.floor(total % 60);
    const frames = Math.floor((total - Math.floor(total)) * 24);
    const pad = (n) => String(n).padStart(2, "0");
    return `00:${pad(mins)}:${pad(secs)}:${pad(frames)}`;
  }

  function drawViewfinderFrame(elapsedInShot = 0) {
    const canvas = $("flow-viewfinder-canvas");
    if (!canvas || typeof canvas.getContext !== "function") return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const W = canvas.width || 360;
    const H = canvas.height || 420;

    ctx.fillStyle = "#04070c";
    ctx.fillRect(0, 0, W, H);

    const sb = state.currentStoryboard;
    if (!sb || !sb.shots || !sb.shots.length) return;

    const shotIdx = Math.max(0, Math.min(sb.shots.length - 1, state.activeShotIndex));
    const shot = sb.shots[shotIdx];
    const dur = Math.max(1.0, Number(shot.duration_sec) || 3.2);
    const progress = Math.max(0, Math.min(1, elapsedInShot / dur));
    const tGlobal = shotIdx * 3.5 + elapsedInShot;
    const pal = resolveLightingPalette(shot.lighting, shot.emotion);

    // Compute Cinema Gate inside 360x420 canvas (HUD header 0..34, footer 386..420)
    const stageTop = 36;
    const stageH = H - 72;
    const stageW = W - 20;
    let vw = stageW;
    let vh = stageH;
    if (sb.aspect_ratio === "16:9") {
      vw = stageW;
      vh = Math.round((vw * 9) / 16);
    } else if (sb.aspect_ratio === "1:1") {
      const side = Math.min(stageW, stageH) - 16;
      vw = side;
      vh = side;
    } else {
      vh = stageH;
      vw = Math.round((vh * 9) / 16);
    }
    const vx = Math.round((W - vw) * 0.5);
    const vy = Math.round(stageTop + (stageH - vh) * 0.5);

    // Top Cinema HUD Bar
    ctx.save();
    ctx.font = "bold 10.5px monospace";
    const recOn = !state.isPlaying || Math.floor(elapsedInShot * 2.5) % 2 === 0;
    ctx.fillStyle = state.isPlaying ? (recOn ? "#f87171" : "#7f1d1d") : "#34d399";
    ctx.beginPath();
    ctx.arc(16, 18, 4.2, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = "#e2e8f0";
    ctx.fillText(state.isPlaying ? "REC · FLOW" : "STBY · FLOW", 26, 22);

    ctx.fillStyle = "#8ea0b8";
    ctx.textAlign = "center";
    ctx.fillText(formatTimecode(sb, shotIdx, elapsedInShot), W * 0.52, 22);

    ctx.fillStyle = pal.primary;
    ctx.textAlign = "right";
    ctx.fillText(`${sb.aspect_ratio} · ${sb.backend.toUpperCase()}`, W - 12, 22);
    ctx.restore();

    // Clipped Cinema Gate
    ctx.save();
    ctx.beginPath();
    ctx.rect(vx, vy, vw, vh);
    ctx.clip();

    // Apply Camera Transform
    const cam = computeCameraTransform(shot.camera_move, progress, tGlobal, vw, vh);
    ctx.save();
    ctx.translate(vx + vw * 0.5 + cam.tx, vy + vh * 0.5 + cam.ty);
    if (cam.roll) ctx.rotate(cam.roll);
    ctx.scale(cam.scale, cam.scale);
    ctx.translate(-(vx + vw * 0.5), -(vy + vh * 0.5));

    // Atmospheric Lighting Gradient
    const skyGrad = ctx.createLinearGradient(vx, vy, vx, vy + vh);
    skyGrad.addColorStop(0, pal.bgTop);
    skyGrad.addColorStop(0.58, pal.bgMid);
    skyGrad.addColorStop(1, pal.bgBot);
    ctx.fillStyle = skyGrad;
    ctx.fillRect(vx - 40, vy - 40, vw + 80, vh + 80);

    // Volumetric Rim Glow
    const glowX = vx + vw * (0.32 + 0.36 * ((shotIdx % 3) * 0.5));
    const glowY = vy + vh * 0.36;
    const radGrad = ctx.createRadialGradient(glowX, glowY, 8, glowX, glowY, Math.max(vw, vh) * 0.68);
    radGrad.addColorStop(0, pal.haze);
    radGrad.addColorStop(0.55, "rgba(15, 23, 42, 0.06)");
    radGrad.addColorStop(1, "rgba(4, 7, 12, 0)");
    ctx.fillStyle = radGrad;
    ctx.fillRect(vx - 40, vy - 40, vw + 80, vh + 80);

    // Horizon Perspective Grid
    const horizonY = vy + vh * 0.66;
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(vx - 30, horizonY);
    ctx.lineTo(vx + vw + 30, horizonY);
    for (let g = -4; g <= 4; g++) {
      ctx.moveTo(vx + vw * 0.5 + g * 14, horizonY);
      ctx.lineTo(vx + vw * 0.5 + g * 58, vy + vh + 30);
    }
    ctx.stroke();

    // Atmospheric Rain / Motes
    ctx.strokeStyle = pal.primary;
    ctx.globalAlpha = 0.22;
    for (let m = 0; m < 14; m++) {
      const seedM = (m * 73 + shotIdx * 19) % 100;
      const mx = vx + ((seedM * 3.7 + tGlobal * 18) % (vw + 20)) - 10;
      const my = vy + ((seedM * 5.3 + tGlobal * 46) % (vh + 20)) - 10;
      ctx.beginPath();
      ctx.moveTo(mx, my);
      ctx.lineTo(mx - 2.5, my + 9);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // Stylized Character Focal Silhouette + Rim Highlight
    const charX = vx + vw * (shotIdx % 2 === 0 ? 0.5 : 0.46);
    const charBaseY = vy + vh * 0.78;
    const figScale = Math.min(vw, vh) / 210;
    const breath = Math.sin(tGlobal * 2.1) * 1.6;

    ctx.save();
    ctx.translate(charX, charBaseY + breath);
    ctx.scale(figScale, figScale);

    // Rim Aura
    ctx.strokeStyle = pal.rim;
    ctx.lineWidth = 2.2;
    ctx.fillStyle = "#060911";

    // Coat / Shoulders Silhouette
    ctx.beginPath();
    ctx.moveTo(-36, 42);
    ctx.quadraticCurveTo(-32, -8, -14, -20);
    ctx.lineTo(14, -20);
    ctx.quadraticCurveTo(32, -8, 36, 42);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    // Collar Accent
    ctx.strokeStyle = pal.secondary;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(-13, -19);
    ctx.lineTo(0, -4);
    ctx.lineTo(13, -19);
    ctx.stroke();

    // Head Silhouette
    ctx.fillStyle = "#070b14";
    ctx.strokeStyle = pal.rim;
    ctx.lineWidth = 2.0;
    ctx.beginPath();
    ctx.arc(0, -38, 14.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.restore();
    ctx.restore(); // end camera transform

    // Rule-of-Thirds Cinema Reticle & Corner Brackets (Screen-Locked)
    ctx.strokeStyle = "rgba(226, 232, 240, 0.11)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(vx + vw / 3, vy);
    ctx.lineTo(vx + vw / 3, vy + vh);
    ctx.moveTo(vx + (vw * 2) / 3, vy);
    ctx.lineTo(vx + (vw * 2) / 3, vy + vh);
    ctx.moveTo(vx, vy + vh / 3);
    ctx.lineTo(vx + vw, vy + vh / 3);
    ctx.moveTo(vx, vy + (vh * 2) / 3);
    ctx.lineTo(vx + vw, vy + (vh * 2) / 3);
    ctx.stroke();

    // Center Crosshair
    const cx = vx + vw * 0.5;
    const cy = vy + vh * 0.5;
    ctx.strokeStyle = "rgba(226, 232, 240, 0.34)";
    ctx.beginPath();
    ctx.moveTo(cx - 7, cy);
    ctx.lineTo(cx + 7, cy);
    ctx.moveTo(cx, cy - 7);
    ctx.lineTo(cx, cy + 7);
    ctx.stroke();

    // Corner L-Brackets
    const br = 12;
    ctx.strokeStyle = pal.primary;
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(vx + 6, vy + 6 + br); ctx.lineTo(vx + 6, vy + 6); ctx.lineTo(vx + 6 + br, vy + 6);
    ctx.moveTo(vx + vw - 6 - br, vy + 6); ctx.lineTo(vx + vw - 6, vy + 6); ctx.lineTo(vx + vw - 6, vy + 6 + br);
    ctx.moveTo(vx + 6, vy + vh - 6 - br); ctx.lineTo(vx + 6, vy + vh - 6); ctx.lineTo(vx + 6 + br, vy + vh - 6);
    ctx.moveTo(vx + vw - 6 - br, vy + vh - 6); ctx.lineTo(vx + vw - 6, vy + vh - 6); ctx.lineTo(vx + vw - 6, vy + vh - 6 - br);
    ctx.stroke();

    // Shot Badge inside Top-Left of Gate
    const shotBadge = `SHOT ${shotIdx + 1}/${sb.shots.length}`;
    ctx.font = "bold 9.5px monospace";
    const sbW = ctx.measureText(shotBadge).width + 12;
    ctx.fillStyle = "rgba(5, 8, 13, 0.76)";
    ctx.fillRect(vx + 10, vy + 10, sbW, 18);
    ctx.strokeStyle = "rgba(34, 211, 238, 0.45)";
    ctx.lineWidth = 1;
    ctx.strokeRect(vx + 10, vy + 10, sbW, 18);
    ctx.fillStyle = "#67e8f9";
    ctx.fillText(shotBadge, vx + 16, vy + 22);

    // Keyframe Anchor Tag if active
    if (sb.keyframe) {
      const kfTag = "ANCHOR LOCK";
      const kfW = ctx.measureText(kfTag).width + 10;
      ctx.fillStyle = "rgba(5, 8, 13, 0.76)";
      ctx.fillRect(vx + vw - kfW - 10, vy + 10, kfW, 18);
      ctx.fillStyle = "#34d399";
      ctx.fillText(kfTag, vx + vw - kfW - 5, vy + 22);
    }

    // Live Subtitle Overlay inside Bottom of Gate
    if (shot.dialogue) {
      ctx.font = "11px system-ui, -apple-system, sans-serif";
      const subLines = wrapCanvasLines(ctx, shot.dialogue, vw - 28, 2);
      if (subLines.length) {
        const boxH = subLines.length * 14 + 10;
        const boxY = vy + vh - boxH - 12;
        ctx.fillStyle = "rgba(4, 7, 13, 0.82)";
        ctx.fillRect(vx + 10, boxY, vw - 20, boxH);
        ctx.fillStyle = "#fef08a";
        ctx.textAlign = "center";
        subLines.forEach((ln, idx) => {
          ctx.fillText(ln, vx + vw * 0.5, boxY + 13 + idx * 14);
        });
        ctx.textAlign = "left";
      }
    }

    // Shot Progress Strip along Gate Bottom
    ctx.fillStyle = "rgba(148, 163, 184, 0.22)";
    ctx.fillRect(vx, vy + vh - 3, vw, 3);
    ctx.fillStyle = pal.primary;
    ctx.fillRect(vx, vy + vh - 3, vw * progress, 3);

    ctx.restore(); // end gate clip

    // Outer Gate Border
    ctx.strokeStyle = "rgba(148, 163, 184, 0.28)";
    ctx.lineWidth = 1;
    ctx.strokeRect(vx + 0.5, vy + 0.5, vw - 1, vh - 1);

    // Bottom HUD Footer Bar
    ctx.font = "10px monospace";
    ctx.fillStyle = "#94a3b8";
    const camShort = String(shot.camera_move || "Cinema").slice(0, 28);
    ctx.fillText(camShort, 12, H - 13);
    ctx.textAlign = "right";
    ctx.fillStyle = pal.secondary;
    ctx.fillText(`${shot.emotion.slice(0, 18)} · ${dur.toFixed(1)}s`, W - 12, H - 13);
    ctx.textAlign = "left";
  }

  // =========================================================================
  // 5. CLIENT-SIDE 540x960 DARK AMOLED SVG ANIMATIC BUILDER (Offline-Ready)
  // =========================================================================
  function buildClientAnimaticSvg(rawSb) {
    const sb = normalizeStoryboard(rawSb || state.currentStoryboard);
    const shots = sb.shots.slice(0, 6);
    const count = Math.max(1, shots.length);
    const contPct = normalizeContinuityPct(sb.mean_continuity);
    const contStr = contPct !== null ? `${contPct.toFixed(1)}%` : "94.0%";
    const kl = sb.kloster || {};
    const aTau = kl.a_tau ?? "--";
    const klVal = Number(kl.value ?? kl.kloster?.value ?? 0);

    const headerH = 128;
    const footerH = 44;
    const availH = 960 - headerH - footerH;
    const gap = 10;
    const cardH = Math.max(106, Math.floor((availH - gap * (count - 1)) / count));

    let cardsSvg = "";
    shots.forEach((shot, i) => {
      const y = headerH + i * (cardH + gap);
      const pal = resolveLightingPalette(shot.lighting, shot.emotion);
      const pairScore = normalizeContinuityPct(sb.continuity_scores[i]);
      const pairBadge = pairScore !== null ? `INT8 -> ${pairScore.toFixed(0)}%` : `${shot.duration_sec}s`;
      const beatTitle = escapeXml(`SHOT 0${shot.shot_number} · ${shot.beat_title.toUpperCase()}`);
      const camLine = escapeXml(`${shot.camera_move} · ${shot.lighting}`.slice(0, 56));
      const dlgLine = escapeXml(String(shot.dialogue || shot.motion_prompt || "").slice(0, 64));
      const emoBadge = escapeXml(`${shot.emotion} · ${shot.duration_sec}s`);

      const thumbW = 112;
      const thumbH = cardH - 20;
      const thumbX = 34;
      const thumbY = y + 10;

      cardsSvg += `
  <g>
    <rect x="22" y="${y}" width="496" height="${cardH}" rx="12" fill="#090f1c" stroke="#1e293b" stroke-width="1.4"/>
    <rect x="${thumbX}" y="${thumbY}" width="${thumbW}" height="${thumbH}" rx="8" fill="${pal.bgMid}" stroke="${pal.primary}" stroke-opacity="0.55"/>
    <circle cx="${thumbX + thumbW * 0.5}" cy="${thumbY + thumbH * 0.42}" r="11" fill="#05080d" stroke="${pal.rim}" stroke-width="1.6"/>
    <path d="M ${thumbX + 30} ${thumbY + thumbH - 8} Q ${thumbX + thumbW * 0.5} ${thumbY + thumbH * 0.52} ${thumbX + thumbW - 30} ${thumbY + thumbH - 8}" fill="#05080d" stroke="${pal.rim}" stroke-width="1.6"/>
    <text x="${thumbX + 8}" y="${thumbY + 14}" fill="${pal.primary}" font-family="monospace" font-size="8.5" font-weight="bold">${escapeXml(sb.aspect_ratio)}</text>
    <text x="160" y="${y + 26}" fill="${pal.primary}" font-family="monospace" font-size="11" font-weight="bold">${beatTitle}</text>
    <text x="504" y="${y + 26}" fill="#34d399" font-family="monospace" font-size="9.5" text-anchor="end">${escapeXml(pairBadge)}</text>
    <text x="160" y="${y + 46}" fill="#cbd5e1" font-family="monospace" font-size="10">${camLine}</text>
    <text x="160" y="${y + 68}" fill="#fef08a" font-family="Georgia,serif" font-size="11.5">${dlgLine}</text>
    <text x="160" y="${y + cardH - 12}" fill="#8ea0b8" font-family="monospace" font-size="9.5">${emoBadge}</text>
  </g>`;
    });

    const safeTitle = escapeXml(sb.title.slice(0, 42));
    const safeMeta = escapeXml(
      `${sb.shots.length} SHOTS · ${sb.aspect_ratio} · ${sb.backend.toUpperCase()} · NEON INT8 ${contStr} · A_tau=${aTau} · K=${klVal.toFixed(2)}`
    );
    const safePrompt = escapeXml(sb.prompt.slice(0, 74) + (sb.prompt.length > 74 ? "…" : ""));

    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 960" width="540" height="960" role="img" aria-label="Zoe Flow Storyboard Animatic: ${safeTitle}">
  <defs>
    <linearGradient id="flow-bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#04070d"/>
      <stop offset="100%" stop-color="#0b1322"/>
    </linearGradient>
    <linearGradient id="flow-bar" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#22d3ee"/>
      <stop offset="50%" stop-color="#c084fc"/>
      <stop offset="100%" stop-color="#fbbf24"/>
    </linearGradient>
  </defs>
  <rect width="540" height="960" rx="20" fill="url(#flow-bg)" stroke="#1e293b" stroke-width="2"/>
  <rect x="22" y="18" width="496" height="3" rx="1.5" fill="url(#flow-bar)"/>
  <text x="22" y="42" fill="#22d3ee" font-family="monospace" font-size="10.5" font-weight="bold" letter-spacing="1.8">ZOE · AZA FLOW ANIMATIC SHEET · v2.5.0</text>
  <text x="22" y="68" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="20" font-weight="bold">${safeTitle}</text>
  <text x="22" y="88" fill="#94a3b8" font-family="monospace" font-size="10">${safeMeta}</text>
  <text x="22" y="108" fill="#64748b" font-family="monospace" font-size="9.5">${safePrompt}</text>
  ${cardsSvg}
  <text x="22" y="940" fill="#64748b" font-family="monospace" font-size="9.5">CREATIVE INTELLIGENCE · ZOE FLOW STUDIO · HYBRID VEO + OPEN-WEIGHTS</text>
</svg>`;
  }

  // =========================================================================
  // 6. DOM RENDERING & INSPECTOR WIRING
  // =========================================================================
  function updateStatusBadge() {
    const badge = $("flow-status-badge");
    if (!badge) return;
    if (isOffline()) {
      badge.textContent = "Offline Animatic · Local Ready";
      badge.className = "chip warn";
      return;
    }
    const st = state.serverState;
    if (!st) {
      badge.textContent = "SIMD + Hybrid Ready";
      badge.className = "chip ok";
      return;
    }
    const simdLabel = st.simd?.dotprod
      ? "NEON DotProd"
      : (st.simd?.loaded ? "SIMD C" : "Py Vec");
    const engines = [];
    if (st.gemini_configured) engines.push("Gemini");
    if (st.worker_configured) engines.push("Worker");
    const engLabel = engines.length ? engines.join("+") : "Hybrid Ready";
    badge.textContent = `${simdLabel} · ${engLabel}`;
    badge.className = st.simd?.loaded ? "chip ok" : "chip";
  }

  function renderTelemetryAndActiveShot() {
    const sb = state.currentStoryboard;
    if (!sb || !sb.shots.length) return;

    const idx = Math.max(0, Math.min(sb.shots.length - 1, state.activeShotIndex));
    const shot = sb.shots[idx];

    if ($("flow-active-shot-pill")) {
      $("flow-active-shot-pill").textContent = `Shot ${idx + 1} / ${sb.shots.length}`;
    }

    const contPct = normalizeContinuityPct(sb.mean_continuity);
    if ($("flow-metric-continuity")) {
      const simdPrefix = state.serverState?.simd?.loaded === false ? "INT8" : "NEON INT8";
      $("flow-metric-continuity").textContent = contPct !== null
        ? `${simdPrefix} ${contPct.toFixed(1)}%`
        : `${simdPrefix} --%`;
    }

    if ($("flow-metric-kloster")) {
      const kl = sb.kloster || {};
      const aTau = kl.a_tau ?? kl.aTau ?? "--";
      const kVal = Number(kl.value ?? kl.kloster?.value ?? kl.autonomy?.kloster_value ?? NaN);
      const dec = String(kl.decision || kl.autonomy?.decision || "").toUpperCase();
      $("flow-metric-kloster").textContent = Number.isFinite(kVal)
        ? `A_τ ${aTau} · 𝒦 ${kVal.toFixed(2)}${dec ? " · " + dec : ""}`
        : `A_τ ${aTau} · 𝒦 --`;
    }

    if ($("flow-active-dialogue")) {
      $("flow-active-dialogue").textContent = shot.dialogue || shot.motion_prompt || "—";
    }
    if ($("flow-active-camera")) {
      $("flow-active-camera").textContent =
        `${shot.beat_title} · ${shot.camera_move} · ${shot.lighting} (${shot.duration_sec}s)`;
    }

    if ($("flow-spec-preview")) {
      const specBundle = {
        shot_number: shot.shot_number,
        beat_title: shot.beat_title,
        aspect_ratio: sb.aspect_ratio,
        backend: sb.backend,
        veo_spec: shot.veo_spec,
        worker_payload: shot.worker_payload,
      };
      $("flow-spec-preview").textContent = JSON.stringify(specBundle, null, 2);
    }

    const listEl = $("flow-shot-list");
    if (listEl) {
      listEl.querySelectorAll(".flow-shot-card").forEach((card, cIdx) => {
        card.classList.toggle("active", cIdx === idx);
        card.setAttribute("aria-selected", cIdx === idx ? "true" : "false");
      });
    }
  }

  function renderShotTimeline() {
    const listEl = $("flow-shot-list");
    if (!listEl) return;
    listEl.innerHTML = "";

    const sb = state.currentStoryboard;
    if (!sb || !sb.shots.length) return;

    sb.shots.forEach((shot, idx) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = `flow-shot-card${idx === state.activeShotIndex ? " active" : ""}`;
      card.dataset.shotIdx = String(idx);
      card.setAttribute("aria-selected", idx === state.activeShotIndex ? "true" : "false");

      const topRow = document.createElement("div");
      topRow.className = "flow-shot-head";

      const titleSpan = document.createElement("span");
      titleSpan.className = "flow-shot-title";
      titleSpan.textContent = `0${shot.shot_number} · ${shot.beat_title}`;

      const badgeSpan = document.createElement("span");
      badgeSpan.className = "chip";
      const pairPct = idx > 0 ? normalizeContinuityPct(sb.continuity_scores[idx - 1]) : null;
      badgeSpan.textContent = pairPct !== null
        ? `${pairPct.toFixed(0)}% lock · ${shot.duration_sec}s`
        : `${shot.duration_sec}s · Anchor`;

      topRow.appendChild(titleSpan);
      topRow.appendChild(badgeSpan);

      const camDiv = document.createElement("div");
      camDiv.className = "flow-shot-meta";
      camDiv.textContent = `${shot.camera_move} · ${shot.emotion}`;

      const dlgDiv = document.createElement("div");
      dlgDiv.className = "flow-shot-dialogue";
      dlgDiv.textContent = shot.dialogue || shot.motion_prompt;

      card.appendChild(topRow);
      card.appendChild(camDiv);
      card.appendChild(dlgDiv);

      card.addEventListener("click", () => {
        haptic("tick");
        state.shotElapsedSec = 0;
        setActiveShot(idx, { fromPlayback: false });
      });

      listEl.appendChild(card);
    });
  }

  function renderSavedList() {
    const box = $("flow-saved-list");
    if (!box) return;
    box.innerHTML = "";

    if (!state.savedStoryboards.length) {
      const empty = document.createElement("div");
      empty.className = "muted-mono";
      empty.textContent = "No saved storyboards yet — tap ◈ Direct Storyboard above.";
      box.appendChild(empty);
      return;
    }

    for (const item of state.savedStoryboards) {
      const row = document.createElement("div");
      row.className = `flow-saved-item${state.currentStoryboard?.id === item.id ? " active" : ""}`;

      const loadBtn = document.createElement("button");
      loadBtn.type = "button";
      loadBtn.className = "flow-saved-main";

      const tSpan = document.createElement("span");
      tSpan.className = "flow-saved-title";
      tSpan.textContent = item.title || "Flow Storyboard";

      const mSpan = document.createElement("span");
      mSpan.className = "muted-mono";
      const cPct = normalizeContinuityPct(item.mean_continuity);
      mSpan.textContent = `${item.shots.length} shots · ${item.aspect_ratio} · ${item.backend}${cPct !== null ? ` · ${cPct.toFixed(0)}%` : ""}`;

      loadBtn.appendChild(tSpan);
      loadBtn.appendChild(mSpan);
      loadBtn.addEventListener("click", () => {
        haptic("key");
        applyStoryboardToStage(item);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "tab-close";
      delBtn.textContent = "×";
      delBtn.title = "Delete storyboard";
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        haptic("key");
        await deleteStoryboard(item.id);
      });

      row.appendChild(loadBtn);
      row.appendChild(delBtn);
      box.appendChild(row);
    }
  }

  function renderKeyframeSelect(items) {
    const sel = $("flow-keyframe-select");
    if (!sel) return;
    const prevVal = sel.value;
    sel.innerHTML = `<option value="">Auto Character Keyframe</option>`;

    const seen = new Set();
    for (const raw of (Array.isArray(items) ? items : [])) {
      let val = "";
      let label = "";
      if (typeof raw === "string") {
        val = raw.trim();
        label = raw.split("/").pop() || raw;
      } else if (raw && typeof raw === "object") {
        val = String(raw.ref || raw.filename || raw.path || "").trim();
        label = String(raw.filename || raw.name || val.split("/").pop() || val);
      }
      if (!val || seen.has(val)) continue;
      seen.add(val);
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = `🖼 ${label}`;
      sel.appendChild(opt);
    }
    if (prevVal && [...sel.options].some((o) => o.value === prevVal)) {
      sel.value = prevVal;
    }
  }

  function applyStoryboardToStage(sb) {
    const norm = normalizeStoryboard(sb);
    state.currentStoryboard = norm;
    state.activeShotIndex = 0;
    state.shotElapsedSec = 0;

    if ($("flow-prompt") && norm.prompt) $("flow-prompt").value = norm.prompt;
    if ($("flow-shots-select")) $("flow-shots-select").value = String(clampShots(norm.shots.length));
    if ($("flow-backend-select") && ["hybrid", "google_flow", "open_weights"].includes(norm.backend)) {
      $("flow-backend-select").value = norm.backend;
    }
    if ($("flow-aspect-select") && ["9:16", "16:9", "1:1"].includes(norm.aspect_ratio)) {
      $("flow-aspect-select").value = norm.aspect_ratio;
    }

    renderShotTimeline();
    renderTelemetryAndActiveShot();
    renderSavedList();
    drawViewfinderFrame(0);
  }

  function setActiveShot(idx, opts = {}) {
    const sb = state.currentStoryboard;
    if (!sb || !sb.shots.length) return;
    const clamped = Math.max(0, Math.min(sb.shots.length - 1, idx));
    state.activeShotIndex = clamped;
    renderTelemetryAndActiveShot();
    if (!opts.fromPlayback) {
      drawViewfinderFrame(state.shotElapsedSec);
    }
  }

  // =========================================================================
  // 7. BACKEND FLOW API ACTIONS + OFFLINE FALLBACKS
  // =========================================================================
  async function refreshKeyframes() {
    if (isOffline()) return;
    try {
      const up = await api("/api/uploads");
      if (Array.isArray(up?.uploads) && up.uploads.length) {
        const merged = [...state.keyframes, ...up.uploads];
        state.keyframes = merged;
        renderKeyframeSelect(merged);
      }
    } catch (_) {}
  }

  async function refreshFlowState() {
    updateStatusBadge();
    if (isOffline()) {
      state.savedStoryboards = loadLocalStoryboards();
      renderSavedList();
      return;
    }
    try {
      const data = await api("/api/zoe/flow/state");
      state.serverState = data || null;
      updateStatusBadge();
      if (Array.isArray(data?.keyframes)) {
        state.keyframes = data.keyframes;
        renderKeyframeSelect(data.keyframes);
      }
      mergeServerAndLocalStoryboards(data?.storyboards || []);
      if (!state.keyframes.length) {
        await refreshKeyframes();
      }
    } catch (_) {
      updateStatusBadge();
      state.savedStoryboards = loadLocalStoryboards();
      renderSavedList();
    }
  }

  async function directStoryboard() {
    if (state.busyGenerating) return;
    haptic("key");

    const presetKey = $("flow-preset-select")?.value || "neon_monologue";
    const fallbackPrompt = PRESETS[presetKey]?.prompt || PRESETS.neon_monologue.prompt;
    const promptEl = $("flow-prompt");
    const prompt = (promptEl?.value || "").trim() || fallbackPrompt;
    if (promptEl && !promptEl.value.trim()) promptEl.value = prompt;

    const shots = clampShots($("flow-shots-select")?.value || 4);
    const backend = $("flow-backend-select")?.value || "hybrid";
    const aspectRatio = $("flow-aspect-select")?.value || "9:16";
    const keyframe = $("flow-keyframe-select")?.value || "";
    const mode = $("flow-mode-select")?.value || "auto";

    if (isOffline()) {
      const offlineSb = generateLocalStoryboard({
        prompt,
        shots,
        backend,
        aspect_ratio: aspectRatio,
        keyframe,
        source: "offline_local",
      });
      const saved = upsertSavedStoryboard(offlineSb);
      applyStoryboardToStage(saved);
      toast("Directed 100% offline storyboard animatic", "ok");
      return;
    }

    state.busyGenerating = true;
    const btn = $("flow-btn-generate");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "◈ Directing…";
    }

    try {
      const res = await api("/api/zoe/flow/storyboard", {
        method: "POST",
        body: JSON.stringify({
          prompt,
          shots,
          backend,
          aspect_ratio: aspectRatio,
          keyframe,
          mode,
        }),
      });
      const sb = upsertSavedStoryboard(res?.storyboard || res);
      applyStoryboardToStage(sb);
      haptic("beat");
      toast(`Directed ${sb.shots.length}-shot storyboard (${sb.source || backend})`, "ok");
    } catch (_) {
      const fallbackSb = upsertSavedStoryboard(
        generateLocalStoryboard({
          prompt,
          shots,
          backend,
          aspect_ratio: aspectRatio,
          keyframe,
          source: "local_fallback",
        })
      );
      applyStoryboardToStage(fallbackSb);
      toast("Used local deterministic director fallback", "info");
    } finally {
      state.busyGenerating = false;
      if (btn) {
        btn.disabled = false;
        btn.textContent = "◈ Direct Storyboard";
      }
    }
  }

  function showExportModal(svg, filename, metaText) {
    const modal = $("flow-export-modal");
    const preview = $("flow-export-preview");
    const meta = $("flow-export-meta");
    const dl = $("flow-export-download");

    if (preview) preview.innerHTML = svg;
    if (meta) meta.textContent = metaText || "540×960 Dark AMOLED Animatic SVG";
    if (dl) {
      if (state.exportBlobUrl) {
        try { URL.revokeObjectURL(state.exportBlobUrl); } catch (_) {}
        state.exportBlobUrl = null;
      }
      dl.setAttribute("download", filename || "flow-animatic.svg");
      try {
        const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
        state.exportBlobUrl = URL.createObjectURL(blob);
        dl.href = state.exportBlobUrl;
      } catch (_) {
        dl.href = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
      }
    }
    if (modal) modal.classList.add("open");
  }

  async function exportAnimaticAndSpecs() {
    if (state.busyExporting) return;
    haptic("key");

    if (!state.currentStoryboard) {
      applyStoryboardToStage(generateLocalStoryboard(PRESETS.neon_monologue));
    }
    const sb = state.currentStoryboard;
    const slug = (sb.title || "flow-animatic")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 36) || "flow-animatic";
    const fallbackName = `${slug}-animatic.svg`;

    if (isOffline()) {
      const svg = buildClientAnimaticSvg(sb);
      showExportModal(svg, fallbackName, "Offline Animatic (540×960 SVG) · Ready to download");
      return;
    }

    state.busyExporting = true;
    const btn = $("flow-btn-export");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "✦ Rendering…";
    }

    try {
      const res = await api("/api/zoe/flow/render", {
        method: "POST",
        body: JSON.stringify({
          storyboard_id: sb.id,
          storyboard: sb,
          save_to_pictures: true,
        }),
      });
      const svg = res?.svg || buildClientAnimaticSvg(sb);
      const fname = res?.filename || fallbackName;
      const metaParts = [];
      if (res?.saved_pictures_path) {
        metaParts.push(`Pictures: ${res.saved_pictures_path}`);
      } else if (res?.saved_path) {
        metaParts.push(`VM: ${res.saved_path}`);
      } else {
        metaParts.push("540×960 Dark AMOLED SVG");
      }
      if (res?.dispatch_status) {
        if (typeof res.dispatch_status === "string") {
          metaParts.push(res.dispatch_status);
        } else if (typeof res.dispatch_status === "object") {
          const modeLabel = res.dispatch_status.mode || res.dispatch_status.status || "specs ready";
          metaParts.push(`dispatch=${modeLabel}`);
        }
      }
      haptic("chill");
      if (res?.saved_pictures_path || res?.saved_path) {
        toast(`Animatic saved to ${res.saved_pictures_path || res.saved_path}`, "ok");
      }
      showExportModal(svg, fname, metaParts.join(" · "));
    } catch (_) {
      const svg = buildClientAnimaticSvg(sb);
      showExportModal(svg, fallbackName, "Local 540×960 SVG fallback · Ready to download");
    } finally {
      state.busyExporting = false;
      if (btn) {
        btn.disabled = false;
        btn.textContent = "✦ Render Animatic & Specs";
      }
    }
  }

  async function deleteStoryboard(id) {
    if (!id) return;
    removeSavedStoryboardLocal(id);
    if (!isOffline()) {
      try {
        await api(`/api/zoe/flow/storyboards/${encodeURIComponent(id)}`, { method: "DELETE" });
      } catch (_) {}
    }
    if (state.currentStoryboard && state.currentStoryboard.id === id) {
      if (state.savedStoryboards.length > 0) {
        applyStoryboardToStage(state.savedStoryboards[0]);
      } else {
        loadPreset("neon_monologue");
      }
    }
  }

  function loadPreset(presetKey) {
    const p = PRESETS[presetKey] || PRESETS.neon_monologue;
    if ($("flow-preset-select") && PRESETS[presetKey]) {
      $("flow-preset-select").value = presetKey;
    }
    if ($("flow-prompt")) $("flow-prompt").value = p.prompt;
    if ($("flow-aspect-select")) $("flow-aspect-select").value = p.aspect_ratio;
    if ($("flow-backend-select")) $("flow-backend-select").value = p.backend;
    if ($("flow-shots-select")) $("flow-shots-select").value = String(p.shots);

    const sb = generateLocalStoryboard({
      title: p.title,
      prompt: p.prompt,
      shots: p.shots,
      backend: p.backend,
      aspect_ratio: p.aspect_ratio,
      keyframe: $("flow-keyframe-select")?.value || "",
      source: isOffline() ? "offline_preset" : "preset",
    });
    applyStoryboardToStage(sb);
  }

  // =========================================================================
  // 8. EVENT BINDINGS & LIFECYCLE HOOKS
  // =========================================================================
  function bindEvents() {
    $("flow-preset-select")?.addEventListener("change", (e) => {
      haptic("tick");
      loadPreset(e.target.value);
    });

    $("flow-aspect-select")?.addEventListener("change", (e) => {
      if (state.currentStoryboard) {
        state.currentStoryboard.aspect_ratio = e.target.value;
        renderTelemetryAndActiveShot();
        drawViewfinderFrame(state.shotElapsedSec);
      }
    });

    $("flow-backend-select")?.addEventListener("change", (e) => {
      if (state.currentStoryboard) {
        state.currentStoryboard.backend = e.target.value;
        renderTelemetryAndActiveShot();
        drawViewfinderFrame(state.shotElapsedSec);
      }
    });

    $("flow-btn-generate")?.addEventListener("click", directStoryboard);

    $("flow-prompt")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        directStoryboard();
      }
    });

    $("flow-btn-play")?.addEventListener("click", () => {
      haptic("key");
      state.isPlaying = !state.isPlaying;
      if (state.isPlaying && getCanvasFpsCap() <= 0) {
        toast("Symbiosis Eco Cap is 0 FPS — viewfinder paused to save power", "info");
      }
      syncLifecycle();
    });

    $("flow-btn-export")?.addEventListener("click", exportAnimaticAndSpecs);

    $("flow-btn-copy-spec")?.addEventListener("click", async () => {
      const text = $("flow-spec-preview")?.textContent || "";
      if (!text) return;
      haptic("key");
      try {
        await navigator.clipboard.writeText(text);
        const btn = $("flow-btn-copy-spec");
        if (btn) {
          btn.textContent = "Copied ✓";
          setTimeout(() => { btn.textContent = "📋 Copy JSON"; }, 1300);
        }
        toast("Copied Veo + Open-Weights JSON spec", "ok");
      } catch (_) {
        toast("Clipboard unavailable", "error");
      }
    });

    const modal = $("flow-export-modal");
    $("flow-export-close")?.addEventListener("click", () => {
      modal?.classList.remove("open");
    });
    modal?.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.remove("open");
    });

    window.addEventListener("aza-symbiosis-update", () => {
      syncLifecycle();
    });
    window.addEventListener("online", () => {
      updateStatusBadge();
      if (state.inZoeMode && state.activeSubtab === "flow") {
        refreshFlowState();
      }
    });
    window.addEventListener("offline", () => {
      updateStatusBadge();
    });
  }

  function init(bridge) {
    if (state.initialized) return;
    state.initialized = true;
    state.bridge = bridge || {};
    state.savedStoryboards = loadLocalStoryboards();
    bindEvents();
    // Pre-populate default 4-shot storyboard so stage & DOM readouts are immediately alive
    loadPreset("neon_monologue");
    updateStatusBadge();
    syncLifecycle();
  }

  function onSubtabChange(tab) {
    state.activeSubtab = tab;
    if (tab === "flow") {
      if (!state.firstFlowOpenDone) {
        state.firstFlowOpenDone = true;
        if (!state.currentStoryboard) {
          loadPreset("neon_monologue");
        }
        refreshFlowState();
      } else {
        refreshKeyframes();
      }
    }
    syncLifecycle();
  }

  function onModeChange(mode) {
    state.inZoeMode = mode === "zoe";
    if (state.inZoeMode && state.activeSubtab === "flow") {
      if (!state.firstFlowOpenDone) {
        state.firstFlowOpenDone = true;
        refreshFlowState();
      } else {
        refreshKeyframes();
      }
    }
    syncLifecycle();
  }

  function onVisibilityChange() {
    syncLifecycle();
  }

  window.FlowStudio = {
    init,
    onSubtabChange,
    onModeChange,
    onVisibilityChange,
    loadPreset,
    refreshKeyframes,
    generateLocalStoryboard,
    buildClientAnimaticSvg,
  };
})();
