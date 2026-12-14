(() => {
  "use strict";

  const STORAGE_KEY_LAST = "aza_last_selftest_v1";
  const STORAGE_KEY_PROBE = "aza_selftest_probe_v1";
  const APP_VERSION = "2.5.0";

  const CHECK_IDS = [
    "bridge_telemetry",
    "haptics",
    "webaudio",
    "mic_rms",
    "canvas_fps",
    "webgpu_probe",
    "math_parity",
    "storage_and_vm",
  ];

  const CHECK_META = {
    bridge_telemetry: { name: "Bridge & Telemetry", desc: "Android bridge or PWA host sensors" },
    haptics: { name: "Haptics Cadence", desc: "tick -> key -> beat -> chill pulses" },
    webaudio: { name: "WebAudio Triad", desc: "AudioContext & verification triad" },
    mic_rms: { name: "Microphone RMS", desc: "300ms live AnalyserNode RMS dBFS floor" },
    canvas_fps: { name: "Canvas2D FPS", desc: "16-frame 64x64 RAF timing" },
    webgpu_probe: { name: "WebGPU Probe", desc: "Adapter & shader-f16 capability" },
    math_parity: { name: "Math Parity", desc: "A_tau(p*), Bandpass KKT & Kloster K_phi" },
    storage_and_vm: { name: "Storage & VM", desc: "Persistence & VM round-trip latency" },
  };

  const VALID_THERMAL = new Set(["none", "light", "moderate", "severe", "critical", "emergency", "shutdown", "unknown"]);
  const VALID_TRANSPORT = new Set(["wifi", "cellular", "ethernet", "vpn", "none", "unknown"]);
  const VALID_BAT_STATUS = new Set(["charging", "discharging", "full", "not_charging", "unknown"]);
  const VALID_PLUGGED = new Set(["ac", "usb", "wireless", "dock", "none", "unknown"]);

  const state = {
    bridge: {},
    initialized: false,
    isRunning: false,
    activeRunPromise: null,
    syncInFlight: false,
    rows: {},
  };

  const $ = (id) => document.getElementById(id);

  function nowMs() {
    return (typeof performance !== "undefined" && typeof performance.now === "function")
      ? performance.now()
      : Date.now();
  }

  function sleepMs(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function checkOffline() {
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

  async function apiFetch(url, opts = {}) {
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

  function sanitizePhoneTelemetry(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    const cleanStr = (v) => (v == null ? null : (String(v).replace(/\x00/g, "").trim().slice(0, 80) || null));
    const cleanEnum = (v, allowed, fallback) => {
      const s = String(v || "").replace(/\x00/g, "").trim().toLowerCase();
      return allowed.has(s) ? s : fallback;
    };
    const cleanNum = (v, min, max) => {
      if (v === null || v === undefined || typeof v === "boolean") return null;
      const n = Number(v);
      if (!Number.isFinite(n)) return null;
      if (min !== undefined && n < min) return null;
      if (max !== undefined && n > max) return null;
      return n;
    };
    const cleanBool = (v) => (typeof v === "boolean" ? v : null);

    return {
      source: cleanStr(raw.source) || "browser_unknown",
      sdk_int: cleanNum(raw.sdk_int, 0, 100),
      model: cleanStr(raw.model),
      device: cleanStr(raw.device),
      hardware: cleanStr(raw.hardware),
      soc_manufacturer: cleanStr(raw.soc_manufacturer),
      soc_model: cleanStr(raw.soc_model),
      abi: cleanStr(raw.abi),
      battery_pct: cleanNum(raw.battery_pct, 0, 100),
      is_charging: cleanBool(raw.is_charging),
      battery_status: cleanEnum(raw.battery_status, VALID_BAT_STATUS, "unknown"),
      plugged: cleanEnum(raw.plugged, VALID_PLUGGED, "unknown"),
      battery_temp_c: cleanNum(raw.battery_temp_c, -20, 90),
      current_ua: cleanNum(raw.current_ua, -20000000, 20000000),
      voltage_mv: cleanNum(raw.voltage_mv, 0, 25000),
      power_mw: cleanNum(raw.power_mw, 0, 250000),
      thermal_status: cleanEnum(raw.thermal_status, VALID_THERMAL, "unknown"),
      thermal_code: cleanNum(raw.thermal_code, 0, 6),
      thermal_headroom: cleanNum(raw.thermal_headroom, 0, 10),
      power_save_mode: cleanBool(raw.power_save_mode),
      display_hz: cleanNum(raw.display_hz, 1, 360),
      ram_avail_mb: cleanNum(raw.ram_avail_mb, 0),
      ram_total_mb: cleanNum(raw.ram_total_mb, 0),
      ram_used_pct: cleanNum(raw.ram_used_pct, 0, 100),
      low_memory: cleanBool(raw.low_memory),
      threshold_mb: cleanNum(raw.threshold_mb, 0),
      storage_free_gb: cleanNum(raw.storage_free_gb, 0),
      storage_total_gb: cleanNum(raw.storage_total_gb, 0),
      metered: cleanBool(raw.metered),
      validated: cleanBool(raw.validated),
      transport: cleanEnum(raw.transport, VALID_TRANSPORT, "unknown"),
      offline_apk: Boolean(raw.offline_apk),
      webgpu_supported: cleanBool(raw.webgpu_supported),
      webgpu_f16: cleanBool(raw.webgpu_f16),
      webgpu_vendor: cleanStr(raw.webgpu_vendor),
      webgpu_arch: cleanStr(raw.webgpu_arch),
      webgpu_device: cleanStr(raw.webgpu_device),
      webgpu_description: cleanStr(raw.webgpu_description),
      webgpu_max_buffer_mb: cleanNum(raw.webgpu_max_buffer_mb, 0),
      ts: cleanNum(raw.ts, 0),
    };
  }

  // ── Cross-Origin Persistence & Merge (localStorage + ZoeAndroid SharedPreferences) ──
  function parseStoredRecord(raw) {
    if (!raw) return null;
    try {
      const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
      if (!parsed.report || typeof parsed.report !== "object") return null;
      const savedAt = Number(parsed.saved_at);
      return {
        report: parsed.report,
        pending_upload: Boolean(parsed.pending_upload),
        saved_at: Number.isFinite(savedAt) && savedAt >= 0 ? savedAt : 0,
      };
    } catch (_) {
      return null;
    }
  }

  function readMergedRecord() {
    let localRec = null;
    let bridgeRec = null;
    try {
      localRec = parseStoredRecord(localStorage.getItem(STORAGE_KEY_LAST));
    } catch (_) {}
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.getOfflineSyncStore === "function") {
        bridgeRec = parseStoredRecord(window.ZoeAndroid.getOfflineSyncStore(STORAGE_KEY_LAST));
      }
    } catch (_) {}

    if (!localRec && !bridgeRec) return null;
    if (!localRec) return bridgeRec;
    if (!bridgeRec) return localRec;

    if (bridgeRec.saved_at > localRec.saved_at) return bridgeRec;
    if (localRec.saved_at > bridgeRec.saved_at) return localRec;
    if (bridgeRec.pending_upload && !localRec.pending_upload) return bridgeRec;
    return localRec;
  }

  function writeRecordToAllStores(record) {
    const json = JSON.stringify(record);
    try {
      localStorage.setItem(STORAGE_KEY_LAST, json);
    } catch (_) {}
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.setOfflineSyncStore === "function") {
        window.ZoeAndroid.setOfflineSyncStore(STORAGE_KEY_LAST, json);
      }
    } catch (_) {}
  }

  function getLastReport() {
    return readMergedRecord();
  }

  // ── Live Scoreboard Rendering ──
  function setSummaryBadge(text, cls = "") {
    const badge = $("selftest-summary-badge");
    if (!badge) return;
    badge.textContent = text;
    badge.className = cls ? `chip ${cls}` : "chip";
  }

  function setSyncBadge(text, cls = "") {
    const badge = $("selftest-sync-badge");
    if (!badge) return;
    badge.textContent = text;
    badge.className = cls ? `chip ${cls}` : "chip";
  }

  function syncBadgeFromRecord(record) {
    if (!record) {
      setSyncBadge("Local", "");
      return;
    }
    if (record.pending_upload) {
      setSyncBadge("Pending Sync", "warn");
    } else {
      setSyncBadge("Synced to VM", "pass");
    }
  }

  function updateRowElement(id, status, detail, ms) {
    const list = $("selftest-results");
    if (!list) return;
    let row = state.rows[id];
    if (!row) {
      row = document.createElement("div");
      row.dataset.checkId = id;
      const statusEl = document.createElement("span");
      const mainEl = document.createElement("div");
      mainEl.className = "selftest-row-main";
      const titleEl = document.createElement("div");
      titleEl.className = "selftest-row-title";
      const nameSpan = document.createElement("span");
      nameSpan.textContent = CHECK_META[id]?.name || id;
      const idSpan = document.createElement("span");
      idSpan.className = "selftest-row-id";
      idSpan.textContent = id;
      titleEl.appendChild(nameSpan);
      titleEl.appendChild(idSpan);

      const detailEl = document.createElement("div");
      detailEl.className = "selftest-row-detail";
      mainEl.appendChild(titleEl);
      mainEl.appendChild(detailEl);

      const msEl = document.createElement("span");
      msEl.className = "selftest-row-ms";

      row.appendChild(statusEl);
      row.appendChild(mainEl);
      row.appendChild(msEl);
      list.appendChild(row);
      state.rows[id] = { row, statusEl, detailEl, msEl };
      row = state.rows[id];
    }

    const st = String(status || "idle").toLowerCase();
    row.row.className = `selftest-row ${st}`;
    row.statusEl.className = `selftest-status ${st}`;
    row.statusEl.textContent = st.toUpperCase();
    row.detailEl.textContent = detail || CHECK_META[id]?.desc || "";
    row.msEl.textContent = (ms !== null && ms !== undefined) ? `${Number(ms).toFixed(1)} ms` : "--";
  }

  function renderResultsList(items = []) {
    const list = $("selftest-results");
    if (!list) return;
    list.innerHTML = "";
    state.rows = {};
    const byId = new Map((Array.isArray(items) ? items : []).map((it) => [it.id, it]));
    for (const id of CHECK_IDS) {
      const it = byId.get(id);
      if (it) {
        updateRowElement(id, it.status, it.detail, it.ms);
      } else {
        updateRowElement(id, "idle", CHECK_META[id]?.desc || "Pending", null);
      }
    }
  }

  function summarizeCounts(results) {
    const summary = { pass: 0, warn: 0, fail: 0, skip: 0 };
    for (const r of results) {
      if (r && Object.prototype.hasOwnProperty.call(summary, r.status)) {
        summary[r.status] += 1;
      }
    }
    return summary;
  }

  function summaryBadgeText(summary) {
    if (summary.fail > 0) return { text: `FAIL ${summary.fail} · PASS ${summary.pass}`, cls: "fail" };
    if (summary.warn > 0) return { text: `PASS ${summary.pass} · WARN ${summary.warn}`, cls: "warn" };
    return { text: `PASS ${summary.pass}`, cls: "pass" };
  }

  // ── Individual Hardware Checks ──
  async function checkBridgeTelemetry() {
    let rawAndroid = null;
    let hasNativeBridge = false;
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.getDeviceTelemetry === "function") {
        hasNativeBridge = true;
        const val = window.ZoeAndroid.getDeviceTelemetry();
        rawAndroid = typeof val === "string" ? JSON.parse(val) : val;
      }
    } catch (_) {}

    let phone = null;
    try {
      if (state.bridge && typeof state.bridge.collectPhoneTelemetry === "function") {
        let bridgeTimer = null;
        phone = await Promise.race([
          Promise.resolve(state.bridge.collectPhoneTelemetry()).catch(() => null),
          new Promise((resolve) => {
            bridgeTimer = setTimeout(() => resolve(null), 1500);
          }),
        ]).finally(() => {
          if (bridgeTimer) clearTimeout(bridgeTimer);
        });
      } else if (window.AzaSymbiosis && typeof window.AzaSymbiosis.getPhoneTelemetry === "function") {
        phone = window.AzaSymbiosis.getPhoneTelemetry();
      }
    } catch (_) {}

    if (!phone && rawAndroid && typeof rawAndroid === "object") {
      phone = rawAndroid;
    }

    if (!phone) {
      let batPct = null;
      let isCharging = null;
      try {
        if (navigator && typeof navigator.getBattery === "function") {
          const bm = await Promise.race([
            navigator.getBattery().catch(() => null),
            sleepMs(250).then(() => null),
          ]);
          if (bm && typeof bm.level === "number" && Number.isFinite(bm.level)) {
            batPct = Math.round(bm.level * 100);
            isCharging = Boolean(bm.charging);
          }
        }
      } catch (_) {}
      const conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection || null;
      phone = {
        source: hasNativeBridge ? "android_webview" : "browser_pwa",
        battery_pct: batPct,
        is_charging: isCharging,
        transport: conn && conn.type ? conn.type : (navigator.onLine ? "unknown" : "none"),
        offline_apk: checkOffline(),
        ts: Date.now(),
      };
    }

    const sanitized = sanitizePhoneTelemetry(phone);
    const parts = [
      hasNativeBridge ? "ZoeAndroid APK" : `PWA (${sanitized?.source || "browser"})`,
    ];
    if (sanitized?.model) parts.push(sanitized.model);
    if (sanitized?.soc_model) parts.push(sanitized.soc_model);
    if (sanitized?.battery_pct !== null && sanitized?.battery_pct !== undefined) {
      parts.push(`bat ${Math.round(sanitized.battery_pct)}%${sanitized.is_charging ? "⚡" : ""}`);
    }
    if (sanitized?.power_mw !== null && sanitized?.power_mw !== undefined) {
      parts.push(`${(sanitized.power_mw / 1000).toFixed(2)}W`);
    }
    if (sanitized?.battery_temp_c !== null && sanitized?.battery_temp_c !== undefined) {
      parts.push(`${sanitized.battery_temp_c.toFixed(1)}°C`);
    }
    if (sanitized?.thermal_status && sanitized.thermal_status !== "unknown") {
      parts.push(`thermal=${sanitized.thermal_status}`);
    }
    if (sanitized?.display_hz !== null && sanitized?.display_hz !== undefined) {
      parts.push(`${sanitized.display_hz}Hz`);
    }
    if (sanitized?.ram_avail_mb !== null && sanitized?.ram_avail_mb !== undefined) {
      parts.push(`${Math.round(sanitized.ram_avail_mb)}M free`);
    }
    if (sanitized?.transport) {
      parts.push(`net=${sanitized.transport}${sanitized.metered ? "(metered)" : ""}`);
    }

    return {
      status: "pass",
      detail: parts.join(" · "),
      phoneTelemetry: sanitized,
    };
  }

  async function checkHaptics() {
    const hasNative = Boolean(window.ZoeAndroid && typeof window.ZoeAndroid.haptic === "function");
    const hasVibrate = Boolean(navigator && typeof navigator.vibrate === "function");
    let enabled = true;
    try {
      enabled = localStorage.getItem("aza_haptics_enabled") !== "0";
    } catch (_) {}

    const hapticFn = (state.bridge && typeof state.bridge.azaHaptic === "function")
      ? state.bridge.azaHaptic
      : (typeof window.azaHaptic === "function" ? window.azaHaptic : null);

    const sequence = ["tick", "key", "beat", "chill"];
    if (hapticFn && enabled && (hasNative || hasVibrate)) {
      for (let i = 0; i < sequence.length; i++) {
        try { hapticFn(sequence[i]); } catch (_) {}
        if (i < sequence.length - 1) await sleepMs(45);
      }
      return {
        status: "pass",
        detail: `Fired ${sequence.join(" -> ")} via ${hasNative ? "ZoeAndroid.haptic" : "navigator.vibrate"}`,
      };
    }

    if (!enabled) {
      return {
        status: "warn",
        detail: "Haptics muted in topbar toggle (enable 📳 to test tactile pulses)",
      };
    }

    return {
      status: "warn",
      detail: "No native ZoeAndroid.haptic or navigator.vibrate (desktop/unsupported browser)",
    };
  }

  async function checkWebAudio() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      return { status: "warn", detail: "AudioContext unavailable in this environment" };
    }

    let ctx = null;
    let timer = null;
    try {
      ctx = new AudioCtx();
      if (ctx.state === "suspended") {
        await Promise.race([
          ctx.resume().catch(() => {}),
          new Promise((resolve) => {
            timer = setTimeout(resolve, 250);
          }),
        ]);
      }
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }

      if (ctx.state !== "running") {
        return {
          status: "warn",
          detail: `AudioContext ${ctx.state || "suspended"} (autoplay blocked or headless)`,
        };
      }

      const freqs = [523.25, 659.25, 783.99];
      const base = ctx.currentTime;
      for (let i = 0; i < freqs.length; i++) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        const t0 = base + i * 0.055;
        osc.type = "sine";
        osc.frequency.setValueAtTime(freqs[i], t0);
        gain.gain.setValueAtTime(0.0008, t0);
        gain.gain.linearRampToValueAtTime(0.03, t0 + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0005, t0 + 0.09);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.095);
      }

      await sleepMs(190);
      return {
        status: "pass",
        detail: `Triad 523/659/784 Hz OK @ ${ctx.sampleRate || 48000} Hz`,
      };
    } catch (err) {
      return {
        status: "warn",
        detail: `WebAudio probe skipped: ${String(err?.message || err || "error").slice(0, 120)}`,
      };
    } finally {
      if (timer) clearTimeout(timer);
      if (ctx) {
        try { await ctx.close(); } catch (_) {}
      }
    }
  }

  async function checkMicRms(includeMic) {
    if (!includeMic) {
      return { status: "skip", detail: "Skipped (Mic Probe disabled)" };
    }
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
      return { status: "warn", detail: "navigator.mediaDevices.getUserMedia unavailable" };
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      return { status: "warn", detail: "AudioContext unavailable for AnalyserNode" };
    }

    let stream = null;
    let ctx = null;
    let source = null;
    let analyser = null;
    let gumTimer = null;
    let timedOut = false;

    try {
      const gumPromise = navigator.mediaDevices.getUserMedia({ audio: true });
      gumPromise.then((s) => {
        if (timedOut && s && typeof s.getTracks === "function") {
          s.getTracks().forEach((t) => { try { t.stop(); } catch (_) {} });
        }
      }).catch(() => {});
      stream = await Promise.race([
        gumPromise,
        new Promise((_, reject) => {
          gumTimer = setTimeout(() => {
            timedOut = true;
            reject(new Error("Microphone permission timed out"));
          }, 3500);
        }),
      ]);
      if (gumTimer) {
        clearTimeout(gumTimer);
        gumTimer = null;
      }
      if (timedOut || !stream) {
        return { status: "warn", detail: "Microphone permission timed out" };
      }

      ctx = new AudioCtx();
      if (ctx.state === "suspended") {
        await Promise.race([ctx.resume().catch(() => {}), sleepMs(250)]);
      }
      source = ctx.createMediaStreamSource(stream);
      analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);

      const buf = new Float32Array(analyser.fftSize);
      let peakRms = 0;
      let sumRms = 0;
      const samples = 6;
      for (let i = 0; i < samples; i++) {
        await sleepMs(50);
        if (typeof analyser.getFloatTimeDomainData === "function") {
          analyser.getFloatTimeDomainData(buf);
          let sq = 0;
          for (let j = 0; j < buf.length; j++) sq += buf[j] * buf[j];
          const rms = Math.sqrt(sq / buf.length);
          sumRms += rms;
          if (rms > peakRms) peakRms = rms;
        } else {
          const byteBuf = new Uint8Array(analyser.fftSize);
          analyser.getByteTimeDomainData(byteBuf);
          let sq = 0;
          for (let j = 0; j < byteBuf.length; j++) {
            const v = (byteBuf[j] - 128) / 128;
            sq += v * v;
          }
          const rms = Math.sqrt(sq / byteBuf.length);
          sumRms += rms;
          if (rms > peakRms) peakRms = rms;
        }
      }

      const meanRms = sumRms / samples;
      const dbfs = 20 * Math.log10(Math.max(meanRms, 1e-6));
      const trackCount = stream.getAudioTracks ? stream.getAudioTracks().length : stream.getTracks().length;
      return {
        status: "pass",
        detail: `RMS=${meanRms.toFixed(4)} (${dbfs.toFixed(1)} dBFS, peak=${peakRms.toFixed(4)}, ${trackCount} track stopped)`,
      };
    } catch (err) {
      const msg = String(err?.name || err?.message || err || "denied");
      return {
        status: "warn",
        detail: `Mic probe blocked/unavailable: ${msg.slice(0, 120)}`,
      };
    } finally {
      if (gumTimer) clearTimeout(gumTimer);
      try { if (source) source.disconnect(); } catch (_) {}
      try { if (analyser) analyser.disconnect(); } catch (_) {}
      if (stream && typeof stream.getTracks === "function") {
        stream.getTracks().forEach((track) => {
          try { track.stop(); } catch (_) {}
        });
      }
      if (ctx) {
        try { await ctx.close(); } catch (_) {}
      }
    }
  }

  async function checkCanvasFps() {
    if (typeof requestAnimationFrame !== "function") {
      return { status: "warn", detail: "requestAnimationFrame unavailable" };
    }

    const canvas = document.createElement("canvas");
    canvas.width = 64;
    canvas.height = 64;
    const ctx2d = canvas.getContext ? canvas.getContext("2d") : null;
    if (!ctx2d) {
      return { status: "warn", detail: "Canvas2D context unavailable" };
    }

    const targetFrames = 16;
    return new Promise((resolve) => {
      let rafId = 0;
      let timerId = 0;
      let frames = 0;
      let settled = false;
      const tStart = nowMs();

      const finish = (timedOut) => {
        if (settled) return;
        settled = true;
        if (timerId) clearTimeout(timerId);
        if (rafId && typeof cancelAnimationFrame === "function") {
          try { cancelAnimationFrame(rafId); } catch (_) {}
        }
        const elapsed = Math.max(1, nowMs() - tStart);
        if (timedOut || frames < targetFrames) {
          resolve({
            status: "warn",
            detail: `RAF throttled/timed out (${frames}/${targetFrames} frames in ${elapsed.toFixed(0)} ms)`,
          });
          return;
        }
        const meanMs = elapsed / frames;
        const estFps = Math.min(240, Math.round(1000 / Math.max(1, meanMs)));
        resolve({
          status: "pass",
          detail: `${frames} frames · ${meanMs.toFixed(2)} ms/frame (~${estFps} FPS)`,
        });
      };

      timerId = setTimeout(() => finish(true), 2000);

      const step = (ts) => {
        if (settled) return;
        ctx2d.fillStyle = "#070a0f";
        ctx2d.fillRect(0, 0, 64, 64);
        ctx2d.strokeStyle = "#22d3ee";
        ctx2d.beginPath();
        ctx2d.arc(32, 32, 10 + (frames % 14), 0, Math.PI * 2);
        ctx2d.stroke();
        ctx2d.fillStyle = "#34d399";
        ctx2d.fillRect((ts * 0.05) % 52, 28, 10, 8);

        frames += 1;
        if (frames >= targetFrames) {
          finish(false);
        } else {
          rafId = requestAnimationFrame(step);
        }
      };

      rafId = requestAnimationFrame(step);
    });
  }

  async function checkWebGpuProbe() {
    if (!navigator || !("gpu" in navigator) || !navigator.gpu || typeof navigator.gpu.requestAdapter !== "function") {
      return {
        status: "warn",
        detail: "navigator.gpu unsupported (WASM / Heuristic fallback active)",
      };
    }

    let timer = null;
    try {
      const adapter = await Promise.race([
        navigator.gpu.requestAdapter().catch(() => null),
        new Promise((resolve) => {
          timer = setTimeout(() => resolve(null), 1500);
        }),
      ]);
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (!adapter) {
        return {
          status: "warn",
          detail: "WebGPU API present but requestAdapter() returned null",
        };
      }

      const hasF16 = Boolean(adapter.features && adapter.features.has("shader-f16"));
      let info = adapter.info || null;
      if ((!info || (!info.vendor && !info.architecture && !info.device && !info.description)) && typeof adapter.requestAdapterInfo === "function") {
        info = await Promise.race([
          adapter.requestAdapterInfo().catch(() => null),
          sleepMs(400).then(() => null),
        ]);
      }
      const maxBuf = adapter.limits && typeof adapter.limits.maxBufferSize === "number"
        ? `${Math.round(adapter.limits.maxBufferSize / (1024 * 1024))} MiB buf`
        : "";
      const label = [info?.vendor, info?.architecture, info?.device || info?.description].filter(Boolean).join(" / ") || "Adapter ready";
      return {
        status: "pass",
        detail: `${label} · shader-f16=${hasF16}${maxBuf ? ` · ${maxBuf}` : ""}`,
      };
    } catch (err) {
      return {
        status: "warn",
        detail: `WebGPU probe error: ${String(err?.message || err).slice(0, 120)}`,
      };
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function klosterPrimitive(u, phi) {
    if (u <= 0) return 0;
    if (phi === "shannon") return u >= 1 ? 0 : -u * Math.log2(u);
    if (phi === "gini") return u * (1 - u);
    if (phi === "sqrt") return Math.sqrt(u) - u;
    if (phi === "sharp") return u * (1 - u * u);
    return 0;
  }

  function layerCakeKlosterIntegral(probs, phi) {
    const pos = Array.from(probs).filter((v) => Number.isFinite(v) && v > 0).sort((a, b) => a - b);
    if (!pos.length) return 0;
    const unique = [];
    for (const v of pos) {
      if (!unique.length || v - unique[unique.length - 1] > 1e-15) {
        unique.push(v);
      }
    }
    let integral = 0;
    let prevTau = 0;
    for (const tau of unique) {
      let aTau = 0;
      for (let i = 0; i < pos.length; i++) {
        if (pos[i] >= tau - 1e-15) aTau += 1;
      }
      integral += aTau * (klosterPrimitive(tau, phi) - klosterPrimitive(prevTau, phi));
      prevTau = tau;
    }
    return integral;
  }

  async function checkMathParity() {
    const rs = window.ResonanceStudio;
    if (!rs || typeof rs.solveBandpassKKT !== "function" || typeof rs.computeKlosterOverProbs !== "function") {
      return {
        status: "fail",
        detail: "ResonanceStudio.solveBandpassKKT / computeKlosterOverProbs missing",
      };
    }

    const logits = new Float64Array([4.2, 3.6, 3.1, 2.7, 2.2, 1.8, 1.4, 1.0]);
    const bp = rs.solveBandpassKKT(logits, 2.0, 0.8, 0.25);
    const pStar = Array.from(bp.pStar || []);
    if (!pStar.length) {
      return { status: "fail", detail: "solveBandpassKKT returned empty p*" };
    }

    const sumP = pStar.reduce((acc, v) => acc + v, 0);
    const maxP = Math.max(...pStar);
    if (Math.abs(sumP - 1.0) >= 1e-6) {
      return { status: "fail", detail: `sum(p*)=${sumP.toFixed(9)} != 1` };
    }
    if (maxP > bp.safeTauMax + 1e-6) {
      return { status: "fail", detail: `max(p*)=${maxP.toFixed(6)} > safeTauMax=${bp.safeTauMax}` };
    }

    const aTau10 = pStar.filter((p) => p > 0.10).length;
    const aTau20 = pStar.filter((p) => p > 0.20).length;

    const kernels = ["shannon", "gini", "sqrt", "sharp"];
    let maxErr = 0;
    const vals = [];
    for (const phi of kernels) {
      const direct = rs.computeKlosterOverProbs(pStar, phi).value;
      const cake = layerCakeKlosterIntegral(pStar, phi);
      const err = Math.abs(direct - cake);
      if (err > maxErr) maxErr = err;
      if (!Number.isFinite(direct) || err >= 1e-9) {
        return {
          status: "fail",
          detail: `Layer-cake mismatch for phi=${phi}: direct=${direct} vs cake=${cake} (err=${err.toExponential(2)})`,
        };
      }
      vals.push(`${phi}=${direct.toFixed(3)}`);
    }

    return {
      status: "pass",
      detail: `sum=${sumP.toFixed(6)}, max=${maxP.toFixed(3)}<=${bp.safeTauMax.toFixed(2)}, A_0.1=${aTau10}, A_0.2=${aTau20}, max|Δ|=${maxErr.toExponential(1)} (${vals.join(", ")})`,
    };
  }

  async function checkStorageAndVm(phoneTelemetry) {
    const probeVal = `probe-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    let localOk = false;
    try {
      localStorage.setItem(STORAGE_KEY_PROBE, probeVal);
      localOk = localStorage.getItem(STORAGE_KEY_PROBE) === probeVal;
      localStorage.removeItem(STORAGE_KEY_PROBE);
    } catch (_) {
      localOk = false;
    }

    let prefsStatus = "N/A";
    let prefsOk = true;
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.setOfflineSyncStore === "function" && typeof window.ZoeAndroid.getOfflineSyncStore === "function") {
        window.ZoeAndroid.setOfflineSyncStore(STORAGE_KEY_PROBE, probeVal);
        const readBack = window.ZoeAndroid.getOfflineSyncStore(STORAGE_KEY_PROBE);
        prefsOk = readBack === probeVal;
        window.ZoeAndroid.setOfflineSyncStore(STORAGE_KEY_PROBE, null);
        prefsStatus = prefsOk ? "OK" : "FAIL";
      }
    } catch (_) {
      prefsOk = false;
      prefsStatus = "ERR";
    }

    if (!localOk || !prefsOk) {
      return {
        status: "fail",
        detail: `Storage probe failed (localStorage=${localOk ? "OK" : "FAIL"}, SharedPrefs=${prefsStatus})`,
      };
    }

    if (checkOffline() || !navigator.onLine) {
      return {
        status: "pass",
        detail: `Standalone Offline OK · localStorage=OK · SharedPrefs=${prefsStatus}`,
      };
    }

    const t0 = nowMs();
    try {
      const health = await apiFetch("/api/health", { cache: "no-store" });
      const sym = await apiFetch("/api/symbiosis", {
        method: "POST",
        body: JSON.stringify({
          phone: phoneTelemetry || { source: "browser_pwa", offline_apk: false },
          include_hygiene: false,
        }),
      });
      const rttMs = nowMs() - t0;
      if (!health || health.ok !== true || !sym || sym.ok !== true) {
        return {
          status: "warn",
          detail: `localStorage=OK · SharedPrefs=${prefsStatus} · VM unexpected response (${rttMs.toFixed(0)} ms)`,
        };
      }
      return {
        status: "pass",
        detail: `localStorage=OK · SharedPrefs=${prefsStatus} · VM /api/health + /api/symbiosis (${rttMs.toFixed(1)} ms, regime=${sym.regime || "ok"})`,
      };
    } catch (err) {
      return {
        status: "warn",
        detail: `localStorage=OK · SharedPrefs=${prefsStatus} · VM unreachable (${String(err?.message || err).slice(0, 90)})`,
      };
    }
  }

  // ── Upload & Sync Pending Report ──
  async function uploadReport(report) {
    return apiFetch("/api/selftest", {
      method: "POST",
      body: JSON.stringify(report),
    });
  }

  async function syncPendingReport() {
    if (state.isRunning || state.syncInFlight) return { synced: false };
    const record = readMergedRecord();
    if (!record || !record.report) {
      syncBadgeFromRecord(null);
      return { synced: false };
    }
    if (record.pending_upload !== true) {
      syncBadgeFromRecord(record);
      return { synced: false };
    }
    if (checkOffline() || !navigator.onLine) {
      syncBadgeFromRecord(record);
      return { synced: false };
    }

    state.syncInFlight = true;
    try {
      await uploadReport(record.report);
      const current = readMergedRecord();
      if (!current || current.saved_at === record.saved_at) {
        const updated = {
          report: record.report,
          pending_upload: false,
          saved_at: record.saved_at || Date.now(),
        };
        writeRecordToAllStores(updated);
        syncBadgeFromRecord(updated);
      } else {
        syncBadgeFromRecord(current);
      }
      if (state.bridge && typeof state.bridge.azaToast === "function") {
        state.bridge.azaToast("Synced offline Hardware Gauntlet report to VM", { kind: "ok" });
      }
      return { synced: true, report: record.report };
    } catch (_) {
      syncBadgeFromRecord(record);
      return { synced: false };
    } finally {
      state.syncInFlight = false;
    }
  }

  // ── Main Sequential Runner (Re-entrancy Guarded) ──
  async function executeGauntlet(opts = {}) {
    const runBtn = $("btn-selftest-run");
    const chkMic = $("chk-selftest-mic");
    const includeMic = opts.includeMic !== undefined
      ? Boolean(opts.includeMic)
      : (chkMic ? Boolean(chkMic.checked) : true);
    const mode = opts.auto ? "auto" : "interactive";

    if (runBtn) {
      runBtn.disabled = true;
      runBtn.textContent = "⏳ Running Gauntlet…";
    }
    setSummaryBadge("RUNNING", "running");
    renderResultsList([]);

    if (opts.auto) {
      const card = $("selftest-card");
      if (card && typeof card.scrollIntoView === "function") {
        try { card.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (_) {}
      }
    }

    const tStartAll = nowMs();
    const results = [];
    let phoneTelemetry = null;

    const runOne = async (id, fn) => {
      updateRowElement(id, "running", `Running ${CHECK_META[id]?.name || id}…`, null);
      const t0 = nowMs();
      let outcome;
      try {
        outcome = await fn();
      } catch (err) {
        outcome = {
          status: "fail",
          detail: String(err?.message || err || "Unexpected error").slice(0, 240),
        };
      }
      const elapsed = Math.round(Math.max(0, nowMs() - t0) * 100) / 100;
      const entry = {
        id,
        name: CHECK_META[id]?.name || id,
        status: outcome?.status || "fail",
        detail: String(outcome?.detail || "").replace(/\x00/g, "").slice(0, 512),
        ms: elapsed,
      };
      results.push(entry);
      updateRowElement(id, entry.status, entry.detail, entry.ms);
      return outcome;
    };

    try {
      const bridgeRes = await runOne("bridge_telemetry", checkBridgeTelemetry);
      if (bridgeRes && bridgeRes.phoneTelemetry) {
        phoneTelemetry = bridgeRes.phoneTelemetry;
      }
      await runOne("haptics", checkHaptics);
      await runOne("webaudio", checkWebAudio);
      await runOne("mic_rms", () => checkMicRms(includeMic));
      await runOne("canvas_fps", checkCanvasFps);
      await runOne("webgpu_probe", checkWebGpuProbe);
      await runOne("math_parity", checkMathParity);
      await runOne("storage_and_vm", () => checkStorageAndVm(phoneTelemetry));

      const totalMs = Math.round(Math.max(0, nowMs() - tStartAll) * 100) / 100;
      const summary = summarizeCounts(results);
      const report = {
        mode,
        app_version: APP_VERSION,
        user_agent: String(navigator.userAgent || "").replace(/\x00/g, "").slice(0, 256),
        phone_telemetry: phoneTelemetry,
        results,
        summary,
        duration_ms: totalMs,
      };

      const badgeInfo = summaryBadgeText(summary);
      setSummaryBadge(badgeInfo.text, badgeInfo.cls);

      const savedAt = Date.now();
      let pendingUpload = true;
      writeRecordToAllStores({ report, pending_upload: true, saved_at: savedAt });

      if (!checkOffline() && navigator.onLine) {
        try {
          await uploadReport(report);
          pendingUpload = false;
          writeRecordToAllStores({ report, pending_upload: false, saved_at: savedAt });
          setSyncBadge("Synced to VM", "pass");
        } catch (_) {
          pendingUpload = true;
          setSyncBadge("Pending Sync", "warn");
        }
      } else {
        setSyncBadge("Pending Sync", "warn");
      }

      if (state.bridge && typeof state.bridge.azaToast === "function") {
        const toastKind = summary.fail > 0 ? "error" : "ok";
        state.bridge.azaToast(
          `Hardware Gauntlet: ${summary.pass} pass, ${summary.warn} warn, ${summary.fail} fail (${totalMs.toFixed(0)} ms)`,
          { kind: toastKind }
        );
      }

      return { report, pending_upload: pendingUpload, saved_at: savedAt };
    } finally {
      if (runBtn) {
        runBtn.disabled = false;
        runBtn.textContent = "🧪 Run Hardware Gauntlet";
      }
    }
  }

  function runGauntlet(opts = {}) {
    if (state.isRunning && state.activeRunPromise) {
      return state.activeRunPromise;
    }
    state.isRunning = true;
    const p = executeGauntlet(opts).finally(() => {
      state.isRunning = false;
      if (state.activeRunPromise === p) {
        state.activeRunPromise = null;
      }
    });
    state.activeRunPromise = p;
    return p;
  }

  function init(bridge = {}) {
    state.bridge = bridge || {};
    if (!state.initialized) {
      state.initialized = true;
      const runBtn = $("btn-selftest-run");
      if (runBtn) {
        runBtn.addEventListener("click", () => {
          if (state.bridge && typeof state.bridge.azaHaptic === "function") {
            state.bridge.azaHaptic("key");
          }
          const includeMic = $("chk-selftest-mic") ? Boolean($("chk-selftest-mic").checked) : true;
          runGauntlet({ auto: false, includeMic });
        });
      }
    }

    const last = readMergedRecord();
    if (last && last.report && Array.isArray(last.report.results)) {
      renderResultsList(last.report.results);
      const summary = last.report.summary || summarizeCounts(last.report.results);
      const badgeInfo = summaryBadgeText(summary);
      setSummaryBadge(badgeInfo.text, badgeInfo.cls);
      syncBadgeFromRecord(last);
    } else {
      renderResultsList([]);
      setSummaryBadge("IDLE", "");
      syncBadgeFromRecord(null);
    }
  }

  window.AzaSelftest = {
    init,
    runGauntlet,
    getLastReport,
    syncPendingReport,
    CHECK_IDS,
  };
})();
