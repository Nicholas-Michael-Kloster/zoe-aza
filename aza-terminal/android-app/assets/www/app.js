(() => {
  "use strict";

  const state = {
    mode: "terminal",
    sessions: [],
    activeSessionId: null,
    ws: null,
    ablateWs: null,
    term: null,
    fitAddon: null,
    fontSize: Number(localStorage.getItem("aza_font_size") || (window.innerWidth < 500 ? 13 : 14)),
    modCtrl: false,
    modAlt: false,
    telemetry: null,
    offlineTermNotified: false,
    telemetryWasOffline: false,
    symbiosisPlan: null,
    phoneSnapshot: null,
    pollTimer: null,
    pollInFlight: false,
    browserProbesPromise: null,
    batteryManager: null,
    webgpuProbe: {
      webgpu_supported: false,
      webgpu_f16: false,
      webgpu_vendor: "",
      webgpu_arch: "",
      webgpu_device: "",
      webgpu_description: "",
      webgpu_max_buffer_mb: null,
    },
  };

  const HAPTICS_KEY = "aza_haptics_enabled";
  const VALID_ZOE_TABS = new Set(["chat", "atelier", "lab", "breadth", "notes", "resonance", "flow"]);
  const VALID_APP_MODES = new Set(["terminal", "antigravity", "zoe", "ablation"]);

  const $ = (id) => document.getElementById(id);

  function isOfflineApk() {
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.isOfflineApk === "function" && window.ZoeAndroid.isOfflineApk()) {
        return true;
      }
    } catch (_) {}
    const params = new URLSearchParams(window.location.search);
    if (params.get("offline_apk") === "1") return true;
    return window.location.hostname === "zoe.local";
  }

  // ── Register PWA Service Worker ──
  if ("serviceWorker" in navigator && !isOfflineApk()) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  // ── Keep App Height Locked Above Android Soft Keyboard ──
  function syncViewportHeight() {
    const h = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    document.documentElement.style.setProperty("--app-height", `${Math.round(h)}px`);
    if (state.fitAddon && (state.mode === "terminal" || state.mode === "antigravity")) {
      requestAnimationFrame(() => fitAndSendResize());
    }
  }
  window.addEventListener("resize", syncViewportHeight);
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", syncViewportHeight);
  }
  syncViewportHeight();

  // ── Helpers ──
  async function api(url, opts = {}) {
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

  function wsUrl(path) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}${path}`;
  }

  function escHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  // ── Toast Host & Native Haptics ──
  function azaToast(msg, opts = {}) {
    const host = $("aza-toast-host");
    if (!host) return;
    while (host.children.length >= 3) {
      host.removeChild(host.firstChild);
    }
    const toast = document.createElement("div");
    const kind = opts.kind === "ok" || opts.kind === "error" ? opts.kind : "info";
    toast.className = `aza-toast ${kind}`;

    const textSpan = document.createElement("span");
    textSpan.textContent = String(msg || "");
    toast.appendChild(textSpan);

    const dismiss = () => {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    };

    if (opts.actionLabel && typeof opts.onAction === "function") {
      const actBtn = document.createElement("button");
      actBtn.type = "button";
      actBtn.className = "aza-toast-action";
      actBtn.textContent = String(opts.actionLabel);
      actBtn.addEventListener("click", () => {
        try { opts.onAction(); } catch (_) {}
        dismiss();
      });
      toast.appendChild(actBtn);
    }

    host.appendChild(toast);
    const ms = Number(opts.durationMs) || (opts.actionLabel ? 5500 : 3400);
    setTimeout(dismiss, ms);
  }
  window.azaToast = azaToast;

  function isHapticsEnabled() {
    try {
      return localStorage.getItem(HAPTICS_KEY) !== "0";
    } catch (_) {
      return true;
    }
  }

  function syncHapticsButton() {
    const btn = $("btn-haptics-toggle");
    if (!btn) return;
    const on = isHapticsEnabled();
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.classList.toggle("active", on);
    btn.title = on ? "Haptics On (Tap to mute)" : "Haptics Off (Tap to enable)";
  }

  function azaHaptic(kind = "key") {
    if (!isHapticsEnabled()) return;
    const k = String(kind || "key");
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.haptic === "function") {
        window.ZoeAndroid.haptic(k);
        return;
      }
    } catch (_) {}
    try {
      if (navigator && typeof navigator.vibrate === "function") {
        if (k === "chill") navigator.vibrate([28, 35, 55]);
        else if (k === "beat") navigator.vibrate(24);
        else if (k === "tick") navigator.vibrate(10);
        else if (k === "key") navigator.vibrate(15);
        else navigator.vibrate(14);
      }
    } catch (_) {}
  }
  window.azaHaptic = azaHaptic;

  async function copyToClipboard(text) {
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(String(text || ""));
        return true;
      }
    } catch (_) {}
    return false;
  }

  async function loadAndRenderUploads(container, context) {
    if (!container) return;
    container.innerHTML = `<span class="muted-mono">Loading uploads…</span>`;
    if (isOfflineApk() || !navigator.onLine) {
      container.innerHTML = `<span class="muted-mono">VM offline — connect VM to browse /home/droid/uploads</span>`;
      return;
    }
    try {
      const data = await api("/api/uploads");
      const uploads = Array.isArray(data.uploads) ? data.uploads : [];
      container.innerHTML = "";

      const refreshBtn = document.createElement("button");
      refreshBtn.type = "button";
      refreshBtn.className = "pill-btn";
      refreshBtn.textContent = "↻";
      refreshBtn.title = "Refresh uploads";
      refreshBtn.addEventListener("click", () => loadAndRenderUploads(container, context));
      container.appendChild(refreshBtn);

      if (!uploads.length) {
        const empty = document.createElement("span");
        empty.className = "muted-mono";
        empty.textContent = "No uploaded images yet — share an image to Zoe · AZA.";
        container.appendChild(empty);
        return;
      }

      for (const u of uploads) {
        const ref = u.ref || `@/home/droid/uploads/${u.filename}`;
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "upload-chip";
        chip.textContent = `🖼 ${u.filename}`;
        chip.title = `Insert & copy ${ref}`;
        chip.addEventListener("click", async () => {
          azaHaptic("key");
          await copyToClipboard(ref);
          if (context === "shell") {
            sendPtyInput(`${ref} `);
            if (state.term) state.term.focus();
            container.hidden = true;
            fitAndSendResize();
            azaToast(`Inserted ${ref} into Shell`, { kind: "ok" });
          } else {
            const inp = $("zoe-input");
            if (inp) {
              const cur = inp.value;
              const prefix = cur && !/\s$/.test(cur) ? " " : "";
              inp.value = `${cur}${prefix}${ref} `;
              inp.focus();
            }
            azaToast(`Inserted & copied ${ref}`, { kind: "ok" });
          }
        });
        container.appendChild(chip);
      }
    } catch (_) {
      container.innerHTML = `<span class="muted-mono">Could not reach /api/uploads</span>`;
    }
  }

  function refreshOpenUploadsDrawers() {
    const zoeBar = $("zoe-uploads-bar");
    if (zoeBar && !zoeBar.hidden) loadAndRenderUploads(zoeBar, "zoe");
    const shellDrawer = $("shell-uploads-drawer");
    if (shellDrawer && !shellDrawer.hidden) loadAndRenderUploads(shellDrawer, "shell");
  }

  function applyRouteIntent(rawRoute) {
    if (!rawRoute) return false;
    const str = String(rawRoute).trim();
    if (!str) return false;
    const qIdx = str.indexOf("?");
    const query = qIdx >= 0 ? str.slice(qIdx) : (str.includes("=") ? `?${str}` : "");
    if (!query) return false;
    const params = new URLSearchParams(query);
    const tab = (params.get("tab") || "").trim().toLowerCase();
    const mode = (params.get("mode") || "").trim().toLowerCase();
    const selftest = params.get("selftest") === "1";

    if (VALID_ZOE_TABS.has(tab)) {
      setMode("zoe", false);
      if (window.CreativeStudio && typeof window.CreativeStudio.setSubtab === "function") {
        window.CreativeStudio.setSubtab(tab);
      }
      return true;
    }
    if (VALID_APP_MODES.has(mode)) {
      setMode(mode, mode === "antigravity");
      return true;
    }
    if (selftest) {
      setMode("ablation", false);
      return true;
    }
    return false;
  }

  function consumeAndroidShare() {
    let raw = null;
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.consumePendingShare === "function") {
        raw = window.ZoeAndroid.consumePendingShare();
      }
    } catch (_) {
      raw = null;
    }
    if (!raw) return;
    let share = null;
    try {
      share = typeof raw === "string" ? JSON.parse(raw) : raw;
    } catch (_) {
      return;
    }
    if (!share || typeof share !== "object") return;

    if (share.kind === "text" && share.text) {
      setMode("zoe", false);
      if (window.CreativeStudio && typeof window.CreativeStudio.setSubtab === "function") {
        window.CreativeStudio.setSubtab("resonance");
      }
      if (window.ResonanceStudio && typeof window.ResonanceStudio.loadSharedText === "function") {
        window.ResonanceStudio.loadSharedText(share.text, share.subject || "Shared Poem");
      }
      azaToast("Shared text loaded into ♪ Resonance", { kind: "ok" });
    } else if (share.kind === "image") {
      refreshOpenUploadsDrawers();
      window.FlowStudio?.refreshKeyframes?.();
      const ref = share.ref || (share.path ? `@${share.path}` : `@/home/droid/uploads/${share.filename || ""}`);
      azaToast(`Image uploaded: ${ref}`, {
        kind: "ok",
        durationMs: 6000,
        actionLabel: "Copy @path",
        onAction: async () => {
          await copyToClipboard(ref);
          azaToast(`Copied ${ref}`, { kind: "ok" });
        },
      });
    } else if (share.kind === "image_error") {
      azaToast(share.error || "Shared image upload failed", { kind: "error", durationMs: 5000 });
    }
  }

  // ── Initialize xterm.js ──
  function initTerminal() {
    const term = new window.Terminal({
      cursorBlink: true,
      cursorStyle: "block",
      fontFamily: '"JetBrains Mono", "Fira Code", "DejaVu Sans Mono", monospace',
      fontSize: state.fontSize,
      lineHeight: 1.18,
      scrollback: 5000,
      allowProposedApi: true,
      theme: {
        background: "#05080d",
        foreground: "#e6edf7",
        cursor: "#22d3ee",
        cursorAccent: "#05080d",
        selectionBackground: "rgba(34, 211, 238, 0.28)",
        black: "#0f172a",
        red: "#f87171",
        green: "#34d399",
        yellow: "#fbbf24",
        blue: "#60a5fa",
        magenta: "#c084fc",
        cyan: "#22d3ee",
        white: "#e2e8f0",
        brightBlack: "#475569",
        brightRed: "#fca5a5",
        brightGreen: "#6ee7b7",
        brightYellow: "#fde68a",
        brightBlue: "#93c5fd",
        brightMagenta: "#e9d5ff",
        brightCyan: "#67e8f9",
        brightWhite: "#ffffff",
      },
    });

    const fitAddon = new window.FitAddon.FitAddon();
    term.loadAddon(fitAddon);
    term.open($("xterm-host"));
    fitAddon.fit();

    term.onData((raw) => {
      let data = raw;
      if (state.modCtrl && data.length === 1) {
        const code = data.toUpperCase().charCodeAt(0);
        if (code >= 64 && code <= 95) {
          data = String.fromCharCode(code - 64);
        } else if (data === " ") {
          data = "\x00";
        }
        setModifier("ctrl", false);
      } else if (state.modAlt && data.length >= 1) {
        data = "\x1b" + data;
        setModifier("alt", false);
      }
      sendPtyInput(data);
    });

    // Tap terminal surface to bring up phone keyboard
    $("term-wrap").addEventListener("click", () => term.focus());

    state.term = term;
    state.fitAddon = fitAddon;
  }

  function fitAndSendResize() {
    if (!state.fitAddon || !state.term) return;
    try {
      state.fitAddon.fit();
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({
          type: "resize",
          cols: state.term.cols,
          rows: state.term.rows,
        }));
      }
    } catch (_) {}
  }

  function sendPtyInput(data) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "input", data }));
    }
  }

  function setModifier(which, val) {
    if (which === "ctrl") {
      state.modCtrl = val;
      $("ek-ctrl").classList.toggle("armed", val);
    } else if (which === "alt") {
      state.modAlt = val;
      $("ek-alt").classList.toggle("armed", val);
    }
  }

  // ── Offline / Online Telemetry Badge ──
  function setOfflineBadge(isOffline) {
    const dot = $("conn-dot");
    const pill = $("ram-pill");
    if (isOffline) {
      state.telemetryWasOffline = true;
      if (dot) dot.classList.add("offline");
      if (pill) pill.textContent = isOfflineApk() ? "Standalone Zoe (Offline)" : "Offline · Local Zoe";
    } else {
      if (dot) dot.classList.remove("offline");
    }
  }

  function showOfflineVmNotice(target = "terminal") {
    const msg = "Standalone Zoe (Offline) — Tap ⚡ Connect VM when Linux VM is running";
    const connectBtn = $("btn-connect-vm");
    if (connectBtn) {
      connectBtn.hidden = false;
    }
    if (target === "ablation") {
      const log = $("ablate-log");
      if (log) log.textContent = msg;
      if ($("ablate-uptime")) $("ablate-uptime").textContent = "VM offline";
      return;
    }
    const strip = $("tab-strip");
    if (strip) {
      strip.innerHTML = `<div class="muted-mono" style="padding:3px 6px;">${escHtml(msg)}</div>`;
    }
    if (state.term && !state.offlineTermNotified) {
      state.offlineTermNotified = true;
      state.term.writeln(`\r\n\x1b[36m${msg}\x1b[0m`);
    }
  }

  // ── PTY Sessions Management ──
  async function loadSessions(autoSelect = true) {
    if (isOfflineApk()) {
      showOfflineVmNotice("terminal");
      return;
    }
    try {
      const res = await api("/api/sessions");
      state.sessions = res.sessions || [];
      renderSessionTabs();
      if (autoSelect) {
        const stillExists = state.sessions.some((s) => s.id === state.activeSessionId);
        if (!stillExists && state.sessions.length > 0) {
          attachSession(state.sessions[0].id);
        }
      }
    } catch (_) {
      setOfflineBadge(true);
    }
  }

  function renderSessionTabs() {
    const strip = $("tab-strip");
    strip.innerHTML = "";
    for (const s of state.sessions) {
      const tab = document.createElement("div");
      tab.className = `session-tab preset-${s.preset}${s.id === state.activeSessionId ? " active" : ""}`;
      tab.innerHTML = `<span class="tab-dot ${s.alive ? "" : "dead"}"></span><span>${escHtml(s.title)}</span>`;
      tab.addEventListener("click", () => attachSession(s.id));

      if (state.sessions.length > 1 || !s.alive) {
        const closeBtn = document.createElement("button");
        closeBtn.className = "tab-close";
        closeBtn.textContent = "×";
        closeBtn.title = "Close session";
        closeBtn.addEventListener("click", async (e) => {
          e.stopPropagation();
          await closeSession(s.id);
        });
        tab.appendChild(closeBtn);
      }
      strip.appendChild(tab);
    }
    const addBtn = document.createElement("button");
    addBtn.className = "tab-add-btn";
    addBtn.textContent = "+";
    addBtn.title = "New session";
    addBtn.addEventListener("click", () => openLaunchModal());
    strip.appendChild(addBtn);
  }

  function attachSession(sid) {
    if (state.ws) {
      try { state.ws.close(); } catch (_) {}
      state.ws = null;
    }
    state.activeSessionId = sid;
    renderSessionTabs();
    state.term.reset();

    const ws = new WebSocket(wsUrl(`/ws/pty/${encodeURIComponent(sid)}`));
    ws.binaryType = "arraybuffer";
    state.ws = ws;

    ws.onopen = () => {
      $("conn-dot").classList.remove("offline");
      fitAndSendResize();
      state.term.focus();
    };

    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        state.term.write(new Uint8Array(ev.data));
      } else {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "exit") {
            state.term.write(`\r\n\x1b[33m[Process exited with code ${msg.code}]\x1b[0m\r\n`);
            loadSessions(false);
          } else if (msg.type === "error") {
            state.term.write(`\r\n\x1b[31m[${msg.message}]\x1b[0m\r\n`);
          }
        } catch (_) {
          state.term.write(ev.data);
        }
      }
    };

    ws.onclose = () => {
      if (state.ws === ws) {
        $("conn-dot").classList.add("offline");
      }
    };
  }

  async function launchSession(opts) {
    if (isOfflineApk()) {
      showOfflineVmNotice("terminal");
      setMode(opts && opts.preset === "antigravity" ? "antigravity" : "terminal", false);
      return null;
    }
    const cols = state.term ? state.term.cols : 80;
    const rows = state.term ? state.term.rows : 24;
    const res = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ ...opts, cols, rows }),
    });
    const sess = res.session;
    await loadSessions(false);
    setMode(opts.preset === "antigravity" ? "antigravity" : "terminal", false);
    attachSession(sess.id);
  }

  async function closeSession(sid) {
    await api(`/api/sessions/${encodeURIComponent(sid)}`, { method: "DELETE" });
    if (state.activeSessionId === sid) {
      state.activeSessionId = null;
    }
    await loadSessions(true);
  }

  // ── Mode Switcher (Terminal | Antigravity | Zoe | Ablation) ──
  async function setMode(mode, autoLaunch = true) {
    state.mode = mode;
    document.querySelectorAll(".mode-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mode === mode);
    });

    const isPtyView = mode === "terminal" || mode === "antigravity";
    $("view-terminal").classList.toggle("active", isPtyView);
    $("view-zoe").classList.toggle("active", mode === "zoe");
    $("view-ablation").classList.toggle("active", mode === "ablation");
    $("agy-bar").classList.toggle("visible", mode === "antigravity");

    if (isPtyView) {
      requestAnimationFrame(() => {
        fitAndSendResize();
        if (state.term) state.term.focus();
      });
    }

    if (mode === "terminal") {
      if (isOfflineApk()) showOfflineVmNotice("terminal");
    } else if (mode === "antigravity") {
      if (isOfflineApk()) {
        showOfflineVmNotice("terminal");
      } else {
        loadAgyConversations();
        if (autoLaunch) {
          const existingAgy = state.sessions.find((s) => s.preset === "antigravity" && s.alive);
          if (existingAgy) {
            if (state.activeSessionId !== existingAgy.id) attachSession(existingAgy.id);
          } else {
            await launchSession({ preset: "antigravity" });
          }
        }
      }
    } else if (mode === "ablation") {
      if (isOfflineApk()) {
        showOfflineVmNotice("ablation");
      } else {
        refreshTelemetry();
        ensureAblateWs();
      }
      syncSymbiosis({ includeHygiene: false });
    }

    if (window.CreativeStudio && typeof window.CreativeStudio.onModeChange === "function") {
      window.CreativeStudio.onModeChange(mode);
    }
  }

  // ── Antigravity Conversations List ──
  async function loadAgyConversations() {
    if (isOfflineApk()) return;
    try {
      const data = await api("/api/agy/conversations");
      const sel = $("agy-conv-select");
      sel.innerHTML = `<option value="">Resume conversation…</option>`;
      for (const c of data.conversations || []) {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = `${c.id.slice(0, 8)} · ${c.summary.slice(0, 34)}`;
        sel.appendChild(opt);
      }
    } catch (_) {}
  }

  // ── Phone Telemetry, WebGPU Probe & Silicon Peace Treaty (Symbiosis) ──
  const REGIME_LABELS = {
    zen_overclock: "Zen Overclock",
    balanced_treaty: "Balanced Treaty",
    ram_triage: "RAM Triage",
    battery_bunker: "Battery Bunker",
    thermal_truce: "Thermal Truce",
    standalone_hibernation: "Standalone Hibernation",
  };

  function cleanStr80(val) {
    if (val == null) return "";
    return String(val).replace(/\x00/g, "").trim().slice(0, 80);
  }

  function finiteOrNull(val, min = -Infinity, max = Infinity) {
    if (val === null || val === undefined || typeof val === "boolean") return null;
    const n = Number(val);
    if (!Number.isFinite(n)) return null;
    if (n < min || n > max) return null;
    return n;
  }

  async function ensureBrowserProbes() {
    if (state.browserProbesPromise) return state.browserProbesPromise;
    const raceTimeout = (p, ms) => {
      let tid = null;
      return Promise.race([
        Promise.resolve(p).catch(() => null),
        new Promise((resolve) => {
          tid = setTimeout(() => resolve(null), ms);
        }),
      ]).finally(() => {
        if (tid) clearTimeout(tid);
      });
    };
    state.browserProbesPromise = (async () => {
      try {
        if (navigator && typeof navigator.getBattery === "function") {
          state.batteryManager = await raceTimeout(navigator.getBattery(), 400);
        }
      } catch (_) {}

      try {
        if (navigator && "gpu" in navigator && navigator.gpu && typeof navigator.gpu.requestAdapter === "function") {
          const adapter = await raceTimeout(navigator.gpu.requestAdapter(), 1200);
          if (adapter) {
            const hasF16 = Boolean(adapter.features && adapter.features.has("shader-f16"));
            let info = adapter.info || null;
            if ((!info || (!info.vendor && !info.architecture && !info.device && !info.description)) && typeof adapter.requestAdapterInfo === "function") {
              info = await raceTimeout(adapter.requestAdapterInfo(), 1200);
            }
            const maxBytes = adapter.limits && typeof adapter.limits.maxBufferSize === "number" && Number.isFinite(adapter.limits.maxBufferSize)
              ? adapter.limits.maxBufferSize
              : null;
            state.webgpuProbe = {
              webgpu_supported: true,
              webgpu_f16: hasF16,
              webgpu_vendor: cleanStr80(info?.vendor),
              webgpu_arch: cleanStr80(info?.architecture),
              webgpu_device: cleanStr80(info?.device),
              webgpu_description: cleanStr80(info?.description),
              webgpu_max_buffer_mb: maxBytes !== null && maxBytes >= 0 ? Math.round((maxBytes / (1024 * 1024)) * 10) / 10 : null,
            };
          }
        }
      } catch (_) {}
    })();
    return state.browserProbesPromise;
  }

  function readAndroidDeviceTelemetry() {
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.getDeviceTelemetry === "function") {
        const raw = window.ZoeAndroid.getDeviceTelemetry();
        if (!raw) return null;
        const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
        return parsed && typeof parsed === "object" ? parsed : null;
      }
    } catch (_) {}
    return null;
  }

  async function collectPhoneTelemetry() {
    await ensureBrowserProbes();
    const a = readAndroidDeviceTelemetry() || {};
    const conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection || null;
    const batMgr = state.batteryManager;
    const resGpu = window.ResonanceStudio && typeof window.ResonanceStudio.getWebGpuInfo === "function"
      ? window.ResonanceStudio.getWebGpuInfo()
      : null;

    const gpuSupported = Boolean(state.webgpuProbe.webgpu_supported || resGpu?.supported);
    const gpuF16 = Boolean(state.webgpuProbe.webgpu_f16 || resGpu?.hasF16);
    const gpuVendor = state.webgpuProbe.webgpu_vendor || cleanStr80(resGpu?.vendor);
    const gpuArch = state.webgpuProbe.webgpu_arch || cleanStr80(resGpu?.arch);
    const gpuDevice = state.webgpuProbe.webgpu_device || cleanStr80(resGpu?.device);
    const gpuDesc = state.webgpuProbe.webgpu_description || cleanStr80(resGpu?.description);
    const gpuBuf = state.webgpuProbe.webgpu_max_buffer_mb ?? finiteOrNull(resGpu?.maxBufferMb, 0);

    let batPct = finiteOrNull(a.battery_pct, 0, 100);
    if (batPct === null && batMgr && typeof batMgr.level === "number" && Number.isFinite(batMgr.level)) {
      batPct = Math.max(0, Math.min(100, Math.round(batMgr.level * 100)));
    }
    let isCharging = typeof a.is_charging === "boolean" ? a.is_charging : null;
    if (isCharging === null && batMgr && typeof batMgr.charging === "boolean") {
      isCharging = batMgr.charging;
    }

    let metered = typeof a.metered === "boolean" ? a.metered : null;
    if (metered === null && conn) {
      if (conn.saveData === true || conn.type === "cellular") metered = true;
      else if (conn.type === "wifi" || conn.type === "ethernet") metered = false;
    }

    let transport = cleanStr80(a.transport);
    if (!transport) {
      if (!navigator.onLine) transport = "none";
      else if (conn && conn.type) transport = cleanStr80(conn.type);
      else transport = "unknown";
    }

    const snap = {
      source: cleanStr80(a.source) || (batMgr || gpuSupported ? "browser_pwa" : "browser_unknown"),
      sdk_int: finiteOrNull(a.sdk_int, 0, 100),
      model: cleanStr80(a.model),
      device: cleanStr80(a.device),
      hardware: cleanStr80(a.hardware),
      soc_manufacturer: cleanStr80(a.soc_manufacturer),
      soc_model: cleanStr80(a.soc_model) || cleanStr80(a.hardware),
      abi: cleanStr80(a.abi),
      battery_pct: batPct,
      is_charging: isCharging,
      battery_status: cleanStr80(a.battery_status) || (isCharging === true ? "charging" : (isCharging === false ? "discharging" : "unknown")),
      plugged: cleanStr80(a.plugged) || "unknown",
      battery_temp_c: finiteOrNull(a.battery_temp_c, -20, 90),
      current_ua: finiteOrNull(a.current_ua, -20000000, 20000000),
      voltage_mv: finiteOrNull(a.voltage_mv, 0, 25000),
      power_mw: finiteOrNull(a.power_mw, 0, 250000),
      thermal_status: cleanStr80(a.thermal_status) || "none",
      thermal_code: finiteOrNull(a.thermal_code, 0, 6),
      thermal_headroom: finiteOrNull(a.thermal_headroom, 0, 10),
      power_save_mode: typeof a.power_save_mode === "boolean" ? a.power_save_mode : null,
      display_hz: finiteOrNull(a.display_hz ?? window.screen?.refreshRate, 1, 360),
      ram_avail_mb: finiteOrNull(a.ram_avail_mb, 0),
      ram_total_mb: finiteOrNull(a.ram_total_mb, 0),
      ram_used_pct: finiteOrNull(a.ram_used_pct, 0, 100),
      low_memory: typeof a.low_memory === "boolean" ? a.low_memory : null,
      threshold_mb: finiteOrNull(a.threshold_mb, 0),
      storage_free_gb: finiteOrNull(a.storage_free_gb, 0),
      storage_total_gb: finiteOrNull(a.storage_total_gb, 0),
      metered,
      validated: typeof a.validated === "boolean" ? a.validated : Boolean(navigator.onLine),
      transport,
      offline_apk: isOfflineApk(),
      webgpu_supported: gpuSupported,
      webgpu_f16: gpuF16,
      webgpu_vendor: gpuVendor,
      webgpu_arch: gpuArch,
      webgpu_device: gpuDevice,
      webgpu_description: gpuDesc,
      webgpu_max_buffer_mb: gpuBuf,
      ts: Date.now(),
    };
    state.phoneSnapshot = snap;
    return snap;
  }

  function buildLocalOfflineTreatyPlan(phone) {
    const p = phone || state.phoneSnapshot || {};
    const bat = finiteOrNull(p.battery_pct, 0, 100);
    const charging = p.is_charging === true;
    const thermCode = finiteOrNull(p.thermal_code, 0, 6);
    const thermHr = finiteOrNull(p.thermal_headroom, 0, 10);
    const tempC = finiteOrNull(p.battery_temp_c, -20, 90);
    const lowMem = p.low_memory === true;
    const ramAvail = finiteOrNull(p.ram_avail_mb, 0);
    const metered = p.metered === true;
    const pwrSave = p.power_save_mode === true;
    const westonOn = Boolean(state.telemetry?.gui?.weston);
    const vmRamPct = finiteOrNull(state.telemetry?.ram?.pct, 0, 100) ?? 0;
    const psiMemSome = finiteOrNull(state.telemetry?.psi?.mem_some, 0) ?? 0;

    let regime = "balanced_treaty";
    if (p.offline_apk === true || (bat !== null && bat <= 12 && !charging)) {
      regime = "standalone_hibernation";
    } else if ((thermCode !== null && thermCode >= 3) || (tempC !== null && tempC >= 41.0) || (thermHr !== null && thermHr >= 0.95)) {
      regime = "thermal_truce";
    } else if (pwrSave || (bat !== null && bat <= 22 && !charging)) {
      regime = "battery_bunker";
    } else if (lowMem || vmRamPct >= 82.0 || psiMemSome >= 10.0 || (westonOn && ramAvail !== null && ramAvail < 1400)) {
      regime = "ram_triage";
    } else if ((charging || (bat !== null && bat >= 65)) && (thermCode === null || thermCode === 0) && !lowMem && !westonOn && !metered) {
      regime = "zen_overclock";
    }

    const pollByRegime = {
      zen_overclock: 4000,
      balanced_treaty: 4000,
      ram_triage: 8000,
      battery_bunker: 10000,
      thermal_truce: 15000,
      standalone_hibernation: 15000,
    };
    const fpsByRegime = {
      zen_overclock: 60,
      balanced_treaty: 30,
      ram_triage: 30,
      battery_bunker: 15,
      thermal_truce: 0,
      standalone_hibernation: 0,
    };
    const scrollByRegime = {
      zen_overclock: 5000,
      balanced_treaty: 5000,
      ram_triage: 2000,
      battery_bunker: 2000,
      thermal_truce: 1000,
      standalone_hibernation: 1000,
    };
    const cageByRegime = {
      zen_overclock: { ram_mb: 256, cpu_pct: 100, allowed_cpus: "0-7" },
      balanced_treaty: { ram_mb: 128, cpu_pct: 65, allowed_cpus: "0-5" },
      ram_triage: { ram_mb: 48, cpu_pct: 50, allowed_cpus: "0-5" },
      battery_bunker: { ram_mb: 64, cpu_pct: 35, allowed_cpus: "0-3" },
      thermal_truce: { ram_mb: 48, cpu_pct: 20, allowed_cpus: "0-3" },
      standalone_hibernation: { ram_mb: 48, cpu_pct: 20, allowed_cpus: "0-3" },
    };

    const canvasFpsCap = fpsByRegime[regime];
    const skipFrames = canvasFpsCap >= 60 ? 0 : (canvasFpsCap >= 30 ? 1 : 3);
    let neuralPolicy = "webgpu";
    if ((thermCode !== null && thermCode >= 3) || (thermHr !== null && thermHr >= 0.95) || pwrSave || (bat !== null && bat <= 15 && !charging) || lowMem) {
      neuralPolicy = "heuristic_only";
    } else if ((thermCode !== null && thermCode >= 1) || !p.webgpu_supported || (ramAvail !== null && ramAvail < 1600)) {
      neuralPolicy = "wasm";
    }

    const breadthBudget = regime === "zen_overclock"
      ? { k: 8, effort: "high", tau: 0.15 }
      : (regime === "thermal_truce" || regime === "standalone_hibernation")
        ? { k: 3, effort: "low", tau: 0.20 }
        : { k: 5, effort: "medium", tau: 0.15 };

    const phoneToApp = {
      telemetry_poll_ms: pollByRegime[regime],
      canvas_fps_cap: canvasFpsCap,
      waveform_skip_frames: skipFrames,
      xterm_scrollback: scrollByRegime[regime],
      neural_backend_policy: neuralPolicy,
      block_metered_model_download: metered,
      breadth_budget: breadthBudget,
      suggested_cage: cageByRegime[regime],
    };

    const appToPhone = [
      {
        id: "standalone_hibernation",
        title: "Standalone Offline Mode (zoe.local)",
        detail: "Serving Resonance, Atelier, Notes, and A_τ locally from zoe.local with SharedPreferences draft sync so the Debian AVF VM can stay asleep.",
        executable: false,
      },
      {
        id: "gui_off",
        title: "Headless VM GUI Reclaim (nextos gui off)",
        detail: "Stops weston + sommelier + pulseaudio inside the VM to reclaim ~140-165 MiB physical footprint when connected.",
        executable: false,
      },
      {
        id: "cage_offload",
        title: `Cgroup Cage (${phoneToApp.suggested_cage.ram_mb}M / ${phoneToApp.suggested_cage.cpu_pct}%)`,
        detail: "Bounds heavy Python/C bursts via nextos cage on the 4x A55 + 2x A78 + 2x X1 SoC.",
        executable: false,
      },
      {
        id: "bbr_gzip_etags",
        title: "Radio & Cache Diet",
        detail: metered
          ? "Metered link detected: ~118 MiB ONNX download guarded and SW cache active."
          : "Service Worker cache + ETag/gzip ready when VM reconnects.",
        executable: false,
      },
    ];

    const rawMoves = [
      { id: "offline_hibernate", title: "Hold standalone fortress on zoe.local", p: regime === "standalone_hibernation" ? 0.44 : 0.12 },
      { id: "poll_backoff", title: `Pace polling to ${phoneToApp.telemetry_poll_ms / 1000}s`, p: 0.22 },
      { id: "wasm_or_heuristic", title: `Set Resonance neural policy -> ${neuralPolicy}`, p: 0.18 },
      { id: "cage_throttle", title: `Cap cage to ${phoneToApp.suggested_cage.ram_mb}M / ${phoneToApp.suggested_cage.cpu_pct}%`, p: 0.10 },
      { id: "gui_off", title: "Keep weston headless (nextos gui off)", p: 0.04 },
      { id: "steady_cruise", title: "Cruise on balanced budget", p: 0.02 },
    ];
    const moves = rawMoves.map((m) => ({
      ...m,
      survived: m.p > 0.15,
      status: m.p > 0.15 ? "surviving" : "pruned",
    }));
    const klosterVal = 2.118;
    const kloster = {
      tau: 0.15,
      phi: "shannon",
      a_tau: moves.filter((m) => m.p > 0.15).length,
      kloster: { value: klosterVal, normalized: 0.82 },
      autonomy: {
        decision: regime === "standalone_hibernation" ? "act" : "explore",
        readiness_pct: 74.0,
        kloster_value: klosterVal,
      },
      top_move: moves[0] || null,
      moves,
    };

    const batText = bat !== null ? `${bat}%${charging ? " (charging)" : ""}` : "unknown%";
    const gpuText = p.webgpu_supported ? (p.webgpu_vendor || p.webgpu_arch || "WebGPU ready") : "WASM/Heuristic";
    const treatyTitle = regime === "standalone_hibernation"
      ? "Standalone Hibernation · Sovereign zoe.local Bunker"
      : `Local Treaty · ${REGIME_LABELS[regime] || regime}`;
    const wittyDispatch = regime === "standalone_hibernation"
      ? `The Debian VM is off the clock; Zoe is holding the fort solo at zoe.local (${batText}, ${gpuText}). Local Resonance, Atelier drafts, and Notes are cached safely on Android until you tap Connect VM.`
      : `Local offline treaty negotiated for ${batText} battery, thermal=${p.thermal_status || "none"}, radio=${p.transport || "unknown"}, GPU=${gpuText}.`;

    const treatyMarkdown = [
      `# ${treatyTitle}`,
      `- Regime: \`${regime}\``,
      `- Host: battery \`${batText}\`, thermal \`${p.thermal_status || "none"}\`, radio \`${p.transport || "unknown"}\` (metered=${String(metered)})`,
      `- WebGPU: \`${gpuText}\` (f16=${String(p.webgpu_f16)})`,
      `- Phone -> App: poll \`${phoneToApp.telemetry_poll_ms}ms\`, canvas \`${canvasFpsCap} fps\`, scrollback \`${phoneToApp.xterm_scrollback}\`, neural \`${neuralPolicy}\`, cage \`${phoneToApp.suggested_cage.ram_mb}M / ${phoneToApp.suggested_cage.cpu_pct}%\``,
      `- Offline Store: \`zoe.local\` + Android SharedPreferences (\`aza_offline_poems_v1\`, \`aza_offline_notes_v1\`)`,
    ].join("\n");

    return {
      ok: true,
      local_fallback: true,
      phone: p,
      vm: state.telemetry || null,
      hygiene: null,
      regime,
      treaty_title: treatyTitle,
      witty_dispatch: wittyDispatch,
      phone_to_app: phoneToApp,
      app_to_phone: appToPhone,
      optimization_kloster: kloster,
      treaty_markdown: treatyMarkdown,
      timestamp: Date.now() / 1000,
    };
  }

  function renderSymbiosisModal(plan) {
    if (!plan) return;
    const regime = plan.regime || "balanced_treaty";
    if ($("symbiosis-modal-title")) $("symbiosis-modal-title").textContent = `📜 ${plan.treaty_title || "The Silicon Peace Treaty"}`;
    if ($("symbiosis-modal-regime")) {
      $("symbiosis-modal-regime").textContent = REGIME_LABELS[regime] || regime;
      $("symbiosis-modal-regime").className = `symbiosis-regime-badge ${regime}`;
    }
    if ($("symbiosis-treaty-md")) {
      $("symbiosis-treaty-md").textContent = plan.treaty_markdown || "";
    }
    const body = $("symbiosis-treaty-body");
    if (!body) return;
    const p2a = plan.phone_to_app || {};
    const a2p = Array.isArray(plan.app_to_phone) ? plan.app_to_phone : [];
    const kl = plan.optimization_kloster || {};
    const klVal = Number(kl.kloster?.value ?? kl.autonomy?.kloster_value ?? 0);
    const moves = Array.isArray(kl.moves) ? kl.moves : [];
    const hygiene = plan.hygiene;
    const xmlMb = ((hygiene?.shared?.xml_dump_bytes ?? 0) / (1024 * 1024)).toFixed(2);
    const hygieneLine = hygiene
      ? `Shared XML dumps: ${hygiene.shared?.xml_dump_count ?? 0} (${xmlMb} MiB) · Uploads: ${hygiene.uploads?.file_count ?? 0} (${hygiene.uploads?.total_mb ?? 0} MiB) · APT cache: ${hygiene.apt_cache?.total_mb ?? 0} MiB`
      : "Tap Refresh + Hygiene Scan to measure /mnt/shared XML dumps, /home/droid/uploads, and /var/cache/apt.";

    body.innerHTML = `
      <div class="symbiosis-section">
        <div class="symbiosis-section-title">Diplomatic Dispatch</div>
        <div>${escHtml(plan.witty_dispatch || "")}</div>
      </div>
      <div class="symbiosis-section">
        <div class="symbiosis-section-title">Phone → App Directives</div>
        <div class="muted-mono">poll=${p2a.telemetry_poll_ms || 4000}ms · canvas=${p2a.canvas_fps_cap ?? 60}fps · wf_skip=${p2a.waveform_skip_frames ?? 0} · scrollback=${p2a.xterm_scrollback || 5000} · neural=${escHtml(p2a.neural_backend_policy || "webgpu")} · metered_guard=${Boolean(p2a.block_metered_model_download)} · cage=${p2a.suggested_cage?.ram_mb || 128}M/${p2a.suggested_cage?.cpu_pct || 65}% (cpus=${escHtml(p2a.suggested_cage?.allowed_cpus || "0-5")})</div>
      </div>
      <div class="symbiosis-section">
        <div class="symbiosis-section-title">App / VM → Phone Actions</div>
        ${a2p.map((a) => `<div><strong>${escHtml(a.title || a.id)}:</strong> ${escHtml(a.detail || "")}</div>`).join("")}
      </div>
      <div class="symbiosis-section">
        <div class="symbiosis-section-title">Kloster A_τ(p) &amp; 𝒦_φ(p) Action Ranking · ${escHtml(String(kl.autonomy?.decision || "explore").toUpperCase())}</div>
        <div class="muted-mono">A_τ=${kl.a_tau ?? "--"} · 𝒦_${escHtml(kl.phi || "shannon")}=${klVal.toFixed(3)} · Readiness ${Number(kl.autonomy?.readiness_pct ?? 0).toFixed(0)}%</div>
        ${moves.slice(0, 4).map((m) => `<div class="muted-mono">• ${escHtml(m.title || m.id)} (p=${(Number(m.p || 0) * 100).toFixed(1)}%)</div>`).join("")}
      </div>
      <div class="symbiosis-section">
        <div class="symbiosis-section-title">Storage Hygiene</div>
        <div class="muted-mono">${escHtml(hygieneLine)}</div>
      </div>
    `;
  }

  function renderSymbiosisCard(plan) {
    if (!plan) return;
    const regime = plan.regime || "balanced_treaty";
    const p = plan.phone || state.phoneSnapshot || {};
    const p2a = plan.phone_to_app || {};
    const kl = plan.optimization_kloster || {};

    const badge = $("symbiosis-regime-badge");
    if (badge) {
      badge.textContent = REGIME_LABELS[regime] || regime;
      badge.className = `symbiosis-regime-badge ${regime}`;
    }
    if ($("symbiosis-treaty-title")) {
      $("symbiosis-treaty-title").textContent = plan.treaty_title || "The Silicon Peace Treaty";
    }
    if ($("symbiosis-dispatch")) {
      $("symbiosis-dispatch").textContent = plan.witty_dispatch || "";
    }

    const batVal = finiteOrNull(p.battery_pct, 0, 100);
    const batStr = batVal !== null ? `${Math.round(batVal)}%${p.is_charging ? " ⚡" : ""}` : "Browser (N/A)";
    const tempVal = finiteOrNull(p.battery_temp_c, -20, 90);
    const powerMw = finiteOrNull(p.power_mw, 0, 250000);
    const headroomVal = finiteOrNull(p.thermal_headroom, 0, 10);
    const thermStr = `thermal=${p.thermal_status || "none"}${tempVal !== null ? ` · ${tempVal.toFixed(1)}°C` : ""}${powerMw !== null ? ` · ${(p.power_mw / 1000).toFixed(2)}W` : ""}${headroomVal !== null ? ` · HR ${p.thermal_headroom}` : ""}${p.power_save_mode ? " · Saver" : ""}`;
    if ($("symbiosis-bat")) $("symbiosis-bat").textContent = batStr;
    if ($("symbiosis-therm")) $("symbiosis-therm").textContent = thermStr;

    const ramStr = (p.ram_avail_mb != null && p.ram_total_mb != null)
      ? `${Math.round(p.ram_avail_mb)} / ${Math.round(p.ram_total_mb)}M free`
      : "Host RAM (APK)";
    const netStr = `${p.transport || "unknown"}${p.metered ? " · metered" : ""}${p.offline_apk ? " · zoe.local" : ""}`;
    if ($("symbiosis-ram")) $("symbiosis-ram").textContent = ramStr;
    if ($("symbiosis-net")) $("symbiosis-net").textContent = netStr;

    const gpuStr = p.webgpu_supported
      ? (p.webgpu_vendor || p.webgpu_arch || (p.webgpu_f16 ? "WebGPU+f16" : "WebGPU"))
      : "No WebGPU · WASM";
    if ($("symbiosis-gpu")) $("symbiosis-gpu").textContent = gpuStr;
    if ($("symbiosis-neural")) {
      $("symbiosis-neural").textContent = `policy=${p2a.neural_backend_policy || "webgpu"}${p2a.block_metered_model_download ? " · metered guard" : ""}`;
    }

    const pollSec = Math.round((Number(p2a.telemetry_poll_ms || 4000) / 1000) * 10) / 10;
    const fpsLabel = p2a.canvas_fps_cap === 0 ? "ECO PAUSE" : `${p2a.canvas_fps_cap ?? 60}fps`;
    if ($("symbiosis-budget")) {
      $("symbiosis-budget").textContent = `${pollSec}s · ${fpsLabel} · ${p2a.xterm_scrollback || 5000}L`;
    }
    if ($("symbiosis-kloster")) {
      const dec = String(kl.autonomy?.decision || "explore").toUpperCase();
      const klVal = Number(kl.kloster?.value ?? kl.autonomy?.kloster_value ?? 0);
      $("symbiosis-kloster").textContent = `A_τ=${kl.a_tau ?? "--"} · 𝒦=${klVal.toFixed(2)} · ${dec}`;
    }

    const dirs = $("symbiosis-directives");
    if (dirs) {
      const cage = p2a.suggested_cage || { ram_mb: 128, cpu_pct: 65, allowed_cpus: "0-5" };
      const chips = [
        `<span class="chip ok">cage=${cage.ram_mb}M/${cage.cpu_pct}% · cpus=${cage.allowed_cpus || "0-5"}</span>`,
        `<span class="chip">wf_skip=${p2a.waveform_skip_frames ?? 0}</span>`,
        `<span class="chip">A_τ k=${p2a.breadth_budget?.k ?? 5}</span>`,
      ];
      if (plan.hygiene) {
        const xmlCnt = plan.hygiene.shared?.xml_dump_count ?? 0;
        const xmlMb = ((plan.hygiene.shared?.xml_dump_bytes ?? 0) / (1024 * 1024)).toFixed(2);
        chips.push(`<span class="chip warn">xml=${xmlCnt} (${xmlMb}M)</span>`);
      }
      dirs.innerHTML = chips.join("");
    }

    const truceBtn = $("btn-symbiosis-truce");
    if (truceBtn) {
      const westonOn = Boolean((plan.vm?.gui?.weston) ?? (state.telemetry?.gui?.weston));
      if (westonOn && !isOfflineApk()) {
        truceBtn.textContent = "🕊 Apply GUI Off (-165M)";
        truceBtn.className = "pill-btn green";
      } else {
        truceBtn.textContent = "⚡ Refresh Treaty";
        truceBtn.className = "pill-btn primary";
      }
    }

    const cageBtn = $("btn-symbiosis-cage");
    if (cageBtn && p2a.suggested_cage) {
      cageBtn.textContent = `🧪 Run ${p2a.suggested_cage.ram_mb}M/${p2a.suggested_cage.cpu_pct}% Cage`;
    }
  }

  function applySymbiosisPlan(plan) {
    if (!plan || typeof plan !== "object") return;
    state.symbiosisPlan = plan;

    const scrollback = Number(plan.phone_to_app?.xterm_scrollback);
    if (state.term && Number.isFinite(scrollback) && scrollback >= 500) {
      if (state.term.options.scrollback !== scrollback) {
        state.term.options.scrollback = scrollback;
      }
    }

    renderSymbiosisCard(plan);
    const modal = $("symbiosis-treaty-modal");
    if (modal && modal.classList.contains("open")) {
      renderSymbiosisModal(plan);
    }

    try {
      window.dispatchEvent(new CustomEvent("aza-symbiosis-update", { detail: plan }));
    } catch (_) {}
  }

  async function syncSymbiosis(opts = {}) {
    const applyAction = opts.applyAction || null;
    const includeHygiene = Boolean(opts.includeHygiene);
    const phone = await collectPhoneTelemetry();

    if (isOfflineApk() || !navigator.onLine) {
      const localPlan = buildLocalOfflineTreatyPlan(phone);
      applySymbiosisPlan(localPlan);
      return localPlan;
    }

    try {
      const plan = await api("/api/symbiosis", {
        method: "POST",
        body: JSON.stringify({
          phone,
          apply_action: applyAction,
          include_hygiene: includeHygiene,
        }),
      });
      applySymbiosisPlan(plan);
      return plan;
    } catch (_) {
      const fallbackPlan = buildLocalOfflineTreatyPlan(phone);
      applySymbiosisPlan(fallbackPlan);
      return fallbackPlan;
    }
  }

  function openTreatyModal() {
    const modal = $("symbiosis-treaty-modal");
    if (!modal) return;
    const plan = state.symbiosisPlan || buildLocalOfflineTreatyPlan(state.phoneSnapshot);
    renderSymbiosisModal(plan);
    modal.classList.add("open");
  }

  function closeTreatyModal() {
    const modal = $("symbiosis-treaty-modal");
    if (modal) modal.classList.remove("open");
  }

  function scheduleNextPoll(delayMs) {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
    if (document.hidden) return;
    const clamped = Math.max(4000, Math.min(15000, Number(delayMs) || 4000));
    state.pollTimer = setTimeout(() => {
      runTelemetryTick(false);
    }, clamped);
  }

  async function runTelemetryTick(includeHygiene = false) {
    if (state.pollInFlight) return state.symbiosisPlan;
    state.pollInFlight = true;
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
    try {
      if (isOfflineApk()) {
        setOfflineBadge(true);
      } else {
        await refreshTelemetry();
      }
      await syncSymbiosis({ includeHygiene });
      return state.symbiosisPlan;
    } finally {
      state.pollInFlight = false;
      const nextMs = state.symbiosisPlan?.phone_to_app?.telemetry_poll_ms || 4000;
      scheduleNextPoll(nextMs);
    }
  }

  window.AzaSymbiosis = {
    getPlan: () => state.symbiosisPlan,
    getPhoneTelemetry: () => state.phoneSnapshot,
    refresh: async (opts = {}) => {
      const incHyg = opts && opts.includeHygiene !== undefined ? Boolean(opts.includeHygiene) : true;
      if (!isOfflineApk() && navigator.onLine) {
        await refreshTelemetry();
      }
      return syncSymbiosis({ includeHygiene: incHyg });
    },
    applyAction: async (action, opts = {}) => {
      const plan = await syncSymbiosis({
        applyAction: action,
        includeHygiene: Boolean(opts && opts.includeHygiene),
      });
      if (!isOfflineApk() && navigator.onLine) {
        await refreshTelemetry();
      }
      return plan;
    },
    openTreatyModal,
  };

  // ── Telemetry & Ablation Cockpit ──
  async function refreshTelemetry() {
    if (isOfflineApk()) {
      setOfflineBadge(true);
      return;
    }
    if (!navigator.onLine) {
      setOfflineBadge(true);
      return;
    }
    try {
      const t = await api("/api/telemetry");
      const recovered = state.telemetryWasOffline;
      state.telemetryWasOffline = false;
      state.telemetry = t;
      setOfflineBadge(false);
      if (recovered && window.CreativeStudio && typeof window.CreativeStudio.syncOfflineDrafts === "function") {
        window.CreativeStudio.syncOfflineDrafts();
      }
      if (recovered && window.AzaSelftest && typeof window.AzaSelftest.syncPendingReport === "function") {
        window.AzaSelftest.syncPendingReport();
      }
      $("ram-pill").textContent = `RAM ${Math.round(t.ram.pct)}% · PSS ${t.ram.os_pss_mb}M`;

      $("ablate-uptime").textContent = `up ${t.uptime}`;
      $("m-ram").textContent = `${t.ram.used_mb} / ${t.ram.total_mb} MiB`;
      $("m-pss").textContent = `OS PSS: ${t.ram.os_pss_mb} MiB (target ≤96)`;
      const ramBar = $("bar-ram");
      ramBar.style.width = `${Math.min(100, t.ram.pct)}%`;
      ramBar.className = `bar-fill ${t.ram.pct >= 88 ? "high" : t.ram.pct >= 70 ? "warn" : ""}`;

      $("m-zram").textContent = t.zram.active ? `${t.zram.ratio || "0.0"}x (${t.zram.algo})` : "inactive";
      $("m-zram-sub").textContent = t.zram.active ? `${t.zram.orig_mb} → ${t.zram.compr_mb} MiB` : "no zram";

      $("m-disk").textContent = `${t.disk.used_gb} / ${t.disk.total_gb} GiB`;
      $("m-disk-sub").textContent = `${t.disk.pct}% used · ${t.disk.free_gb} GiB free`;
      const diskBar = $("bar-disk");
      diskBar.style.width = `${Math.min(100, t.disk.pct)}%`;
      diskBar.className = `bar-fill ${t.disk.pct >= 88 ? "high" : t.disk.pct >= 75 ? "warn" : ""}`;

      $("m-load").textContent = t.load;
      $("m-svc").textContent = `svc ${t.services.running} · fail ${t.services.failed} · z ${t.services.zombies}`;

      const guiBtn = $("btn-gui-toggle");
      guiBtn.textContent = t.gui.weston ? "GUI: ON (Tap to free 165M)" : "GUI: OFF (Lean)";
      guiBtn.className = `pill-btn ${t.gui.weston ? "primary" : "green"}`;

      $("tuning-row").innerHTML = [
        `<span class="chip ok">nextos v${escHtml(t.nextos_version || "2.5.0")}</span>`,
        `<span class="chip ${t.hardware?.simd_accelerated ? "ok" : ""}">simd=${t.hardware?.simd_accelerated ? "NEON-C" : "py"}</span>`,
        `<span class="chip ${Number(t.tuning.swappiness) >= 90 ? "ok" : "warn"}">swap=${escHtml(t.tuning.swappiness)}</span>`,
        `<span class="chip ${t.tuning.page_cluster === "0" ? "ok" : "hole"}">page-cluster=${escHtml(t.tuning.page_cluster)}</span>`,
        `<span class="chip ok">vfs=${escHtml(t.tuning.vfs_cache_pressure)}</span>`,
        `<span class="chip ${t.tuning.tcp_cc === "bbr" ? "ok" : "warn"}">tcp=${escHtml(t.tuning.tcp_cc)}</span>`,
        `<span class="chip ${t.hardware?.vda_rotational === 0 ? "ok" : "warn"}">flash=${t.hardware?.vda_rotational === 0 ? "nonrot" : "rot"}</span>`,
        `<span class="chip ${(t.hardware?.mglru_min_ttl_ms || 0) > 0 ? "ok" : ""}">mglru=${t.hardware?.mglru_min_ttl_ms || 0}ms</span>`,
        `<span class="chip ${(t.psi?.mem_some ?? 0) >= 10 ? "warn" : "ok"}">psi=${(t.psi?.mem_some ?? 0).toFixed(1)}%</span>`,
        `<span class="chip">${escHtml(t.arch)}</span>`,
      ].join("");

      $("proc-list").innerHTML = (t.top_procs || [])
        .map((p) => `<div class="proc-row"><span>${escHtml(p.comm)} <span style="color:var(--muted)">#${p.pid}</span></span><span>${p.rss_mb} MiB</span></div>`)
        .join("");
    } catch (_) {
      setOfflineBadge(true);
    }
  }

  function ensureAblateWs() {
    if (isOfflineApk()) {
      showOfflineVmNotice("ablation");
      return;
    }
    if (state.ablateWs && state.ablateWs.readyState <= 1) return;
    const ws = new WebSocket(wsUrl("/ws/ablate"));
    state.ablateWs = ws;
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      const log = $("ablate-log");
      if (msg.type === "start") {
        log.innerHTML = `<div class="log-section">▶ ${escHtml(msg.label)} (${escHtml(msg.cmd)})</div>`;
        updateAblateCounts({ pass: 0, warn: 0, hole: 0 });
      } else if (msg.type === "line") {
        const div = document.createElement("div");
        div.className = `log-${msg.kind || "info"}`;
        div.textContent = msg.text;
        log.appendChild(div);
        log.scrollTop = log.scrollHeight;
        if (msg.counts) updateAblateCounts(msg.counts);
      } else if (msg.type === "done") {
        const div = document.createElement("div");
        div.className = msg.code === 0 ? "log-pass" : "log-warn";
        div.textContent = `\n[Finished · exit ${msg.code}]`;
        log.appendChild(div);
        log.scrollTop = log.scrollHeight;
        if (msg.counts) updateAblateCounts(msg.counts);
        refreshTelemetry();
      }
    };
  }

  function updateAblateCounts(c) {
    $("cnt-pass").textContent = `PASS ${c.pass}`;
    $("cnt-warn").textContent = `WARN ${c.warn}`;
    $("cnt-hole").textContent = `HOLE ${c.hole}`;
  }

  function sendAblateAction(payload) {
    if (isOfflineApk()) {
      showOfflineVmNotice("ablation");
      return;
    }
    ensureAblateWs();
    const go = () => state.ablateWs.send(JSON.stringify(payload));
    if (state.ablateWs.readyState === WebSocket.OPEN) {
      go();
    } else {
      state.ablateWs.addEventListener("open", go, { once: true });
    }
  }

  // ── Modal Controls ──
  function openLaunchModal() { $("new-modal").classList.add("open"); }
  function closeLaunchModal() { $("new-modal").classList.remove("open"); }

  // ── Wire All Events ──
  function bindEvents() {
    document.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => setMode(btn.dataset.mode));
    });

    $("live-pill").addEventListener("click", () => setMode("ablation"));

    $("btn-font-dec").addEventListener("click", () => {
      state.fontSize = Math.max(9, state.fontSize - 1);
      localStorage.setItem("aza_font_size", String(state.fontSize));
      state.term.options.fontSize = state.fontSize;
      fitAndSendResize();
    });

    $("btn-font-inc").addEventListener("click", () => {
      state.fontSize = Math.min(24, state.fontSize + 1);
      localStorage.setItem("aza_font_size", String(state.fontSize));
      state.term.options.fontSize = state.fontSize;
      fitAndSendResize();
    });

    $("btn-macros").addEventListener("click", () => {
      const open = $("macro-strip").classList.toggle("open");
      $("btn-macros").classList.toggle("active", open);
      fitAndSendResize();
    });

    if ($("btn-haptics-toggle")) {
      $("btn-haptics-toggle").addEventListener("click", () => {
        const next = !isHapticsEnabled();
        try {
          localStorage.setItem(HAPTICS_KEY, next ? "1" : "0");
        } catch (_) {}
        syncHapticsButton();
        if (next) azaHaptic("key");
        azaToast(next ? "Haptics On" : "Haptics Off", { durationMs: 1800 });
      });
    }

    if ($("btn-zoe-uploads")) {
      $("btn-zoe-uploads").addEventListener("click", () => {
        const bar = $("zoe-uploads-bar");
        if (!bar) return;
        bar.hidden = !bar.hidden;
        if (!bar.hidden) loadAndRenderUploads(bar, "zoe");
      });
    }

    $("btn-new-modal").addEventListener("click", openLaunchModal);
    $("modal-close").addEventListener("click", closeLaunchModal);
    $("new-modal").addEventListener("click", (e) => {
      if (e.target === $("new-modal")) closeLaunchModal();
    });

    document.querySelectorAll("[data-launch]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        closeLaunchModal();
        const kind = btn.dataset.launch;
        if (kind === "antigravity-continue") {
          await launchSession({ preset: "antigravity", continue_last: true });
        } else {
          await launchSession({ preset: kind });
        }
      });
    });

    // Antigravity Bar
    $("agy-new").addEventListener("click", () => launchSession({ preset: "antigravity" }));
    $("agy-continue").addEventListener("click", () => launchSession({ preset: "antigravity", continue_last: true }));
    $("agy-zoe-pty").addEventListener("click", () => launchSession({ preset: "zoe-pty" }));
    $("agy-conv-select").addEventListener("change", (e) => {
      const cid = e.target.value;
      if (cid) {
        launchSession({ preset: "antigravity", resume_id: cid });
        e.target.value = "";
      }
    });

    // Extra Keys Bar
    $("extra-keys").querySelectorAll(".ek-btn").forEach((btn) => {
      btn.addEventListener("pointerdown", (e) => e.preventDefault()); // keep phone keyboard open!
      btn.addEventListener("click", async () => {
        azaHaptic("key");
        if (btn.id === "btn-shell-uploads") {
          const drawer = $("shell-uploads-drawer");
          if (drawer) {
            drawer.hidden = !drawer.hidden;
            if (!drawer.hidden) loadAndRenderUploads(drawer, "shell");
            fitAndSendResize();
          }
          return;
        }
        if (btn.dataset.mod) {
          const m = btn.dataset.mod;
          setModifier(m, m === "ctrl" ? !state.modCtrl : !state.modAlt);
        } else if (btn.id === "ek-paste") {
          try {
            const clip = await navigator.clipboard.readText();
            if (clip) sendPtyInput(clip);
          } catch (_) {
            const manual = prompt("Paste text to send to terminal:");
            if (manual) sendPtyInput(manual);
          }
        } else if (btn.dataset.seq) {
          sendPtyInput(btn.dataset.seq);
        }
        state.term.focus();
      });
    });

    // Macros Strip
    $("macro-strip").querySelectorAll(".macro-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendPtyInput(btn.dataset.cmd);
        state.term.focus();
      });
    });

    // Ablation Events
    $("btn-run-ablate").addEventListener("click", () => sendAblateAction({ action: "ablate" }));
    if ($("btn-run-optimize")) $("btn-run-optimize").addEventListener("click", () => sendAblateAction({ action: "optimize" }));
    $("btn-run-bench").addEventListener("click", () => sendAblateAction({ action: "bench" }));
    $("btn-run-bench-vs").addEventListener("click", () => sendAblateAction({ action: "bench_vs" }));
    if ($("btn-run-update-check")) $("btn-run-update-check").addEventListener("click", () => sendAblateAction({ action: "update_check" }));
    if ($("btn-run-trim")) $("btn-run-trim").addEventListener("click", () => sendAblateAction({ action: "trim" }));
    if ($("btn-run-radar")) $("btn-run-radar").addEventListener("click", () => sendAblateAction({ action: "radar" }));
    if ($("btn-run-autopilot")) $("btn-run-autopilot").addEventListener("click", () => sendAblateAction({ action: "autopilot" }));
    if ($("btn-run-simd")) $("btn-run-simd").addEventListener("click", () => sendAblateAction({ action: "simd_bench" }));
    if ($("btn-run-ablate-flow")) $("btn-run-ablate-flow").addEventListener("click", () => sendAblateAction({ action: "ablate_flow" }));
    if ($("btn-run-pixel-bench")) $("btn-run-pixel-bench").addEventListener("click", () => sendAblateAction({ action: "pixel_bench" }));
    if ($("btn-run-evolve")) $("btn-run-evolve").addEventListener("click", () => sendAblateAction({ action: "evolve" }));
    $("btn-stop-ablate").addEventListener("click", () => sendAblateAction({ action: "stop" }));
    $("btn-run-cage").addEventListener("click", () => {
      sendAblateAction({
        action: "cage",
        ram_mb: Number($("cage-ram").value || 64),
        cpu_pct: Number($("cage-cpu").value || 35),
        command: $("cage-cmd").value,
      });
    });
    $("btn-gui-toggle").addEventListener("click", async () => {
      if (isOfflineApk()) {
        showOfflineVmNotice("ablation");
        return;
      }
      const nextAction = state.telemetry && state.telemetry.gui.weston ? "off" : "on";
      $("btn-gui-toggle").textContent = "Switching…";
      await api("/api/gui", { method: "POST", body: JSON.stringify({ action: nextAction }) });
      await refreshTelemetry();
      syncSymbiosis({ includeHygiene: false });
    });
    $("btn-open-demo").addEventListener("click", () => launchSession({ preset: "demo" }));
    if ($("btn-download-apk")) {
      $("btn-download-apk").addEventListener("click", () => {
        azaHaptic("key");
        azaToast("Downloading ZoeAZA v2.5.0 APK…", { kind: "ok" });
      });
    }

    // Silicon Peace Treaty Cockpit Events
    if ($("btn-symbiosis-truce")) {
      $("btn-symbiosis-truce").addEventListener("click", async () => {
        azaHaptic("key");
        const plan = state.symbiosisPlan;
        const westonOn = Boolean((plan?.vm?.gui?.weston) ?? (state.telemetry?.gui?.weston));
        if (westonOn && !isOfflineApk() && navigator.onLine) {
          $("btn-symbiosis-truce").disabled = true;
          $("btn-symbiosis-truce").textContent = "Applying GUI Off…";
          try {
            const res = await window.AzaSymbiosis.applyAction("gui_off", { includeHygiene: false });
            azaToast(res?.action_result?.output || "Weston GUI stopped (~165M reclaimed)", { kind: "ok" });
          } finally {
            $("btn-symbiosis-truce").disabled = false;
          }
        } else {
          await window.AzaSymbiosis.refresh({ includeHygiene: true });
          azaToast("Symbiosis treaty refreshed", { kind: "ok" });
        }
      });
    }

    if ($("btn-symbiosis-cage")) {
      $("btn-symbiosis-cage").addEventListener("click", () => {
        azaHaptic("key");
        const cage = state.symbiosisPlan?.phone_to_app?.suggested_cage || { ram_mb: 128, cpu_pct: 65 };
        if ($("cage-ram")) $("cage-ram").value = String(cage.ram_mb);
        if ($("cage-cpu")) $("cage-cpu").value = String(cage.cpu_pct);
        if (isOfflineApk() || !navigator.onLine) {
          azaToast(`Offline — prefilled ${cage.ram_mb}M / ${cage.cpu_pct}% cage parameters`, { kind: "info" });
          return;
        }
        sendAblateAction({
          action: "cage",
          ram_mb: Number(cage.ram_mb),
          cpu_pct: Number(cage.cpu_pct),
          command: $("cage-cmd")?.value || "python3 -c 'print(sum(range(2_000_000)))'",
        });
        azaToast(`Running ${cage.ram_mb}M / ${cage.cpu_pct}% cgroup cage`, { kind: "ok" });
      });
    }

    if ($("btn-symbiosis-scan")) {
      $("btn-symbiosis-scan").addEventListener("click", async () => {
        azaHaptic("key");
        if (isOfflineApk() || !navigator.onLine) {
          await window.AzaSymbiosis.refresh({ includeHygiene: false });
          azaToast("Offline — local treaty updated (connect VM to scan /mnt/shared)", { kind: "info" });
          return;
        }
        $("btn-symbiosis-scan").disabled = true;
        try {
          const res = await window.AzaSymbiosis.applyAction("hygiene_scan", { includeHygiene: true });
          const xmlCnt = res?.hygiene?.shared?.xml_dump_count ?? 0;
          azaToast(`Hygiene scan complete · ${xmlCnt} shared XML dump(s)`, { kind: "ok" });
        } finally {
          $("btn-symbiosis-scan").disabled = false;
        }
      });
    }

    if ($("btn-symbiosis-treaty")) {
      $("btn-symbiosis-treaty").addEventListener("click", () => {
        azaHaptic("key");
        openTreatyModal();
      });
    }
    if ($("symbiosis-treaty-close")) $("symbiosis-treaty-close").addEventListener("click", closeTreatyModal);
    if ($("btn-symbiosis-modal-close")) $("btn-symbiosis-modal-close").addEventListener("click", closeTreatyModal);
    if ($("symbiosis-treaty-modal")) {
      $("symbiosis-treaty-modal").addEventListener("click", (e) => {
        if (e.target === $("symbiosis-treaty-modal")) closeTreatyModal();
      });
    }
    if ($("btn-symbiosis-copy-md")) {
      $("btn-symbiosis-copy-md").addEventListener("click", async () => {
        const md = state.symbiosisPlan?.treaty_markdown || $("symbiosis-treaty-md")?.textContent || "";
        const ok = await copyToClipboard(md);
        azaToast(ok ? "Copied Peace Treaty Markdown" : "Clipboard unavailable", { kind: ok ? "ok" : "error" });
      });
    }
    if ($("btn-symbiosis-modal-scan")) {
      $("btn-symbiosis-modal-scan").addEventListener("click", async () => {
        if (isOfflineApk() || !navigator.onLine) {
          await window.AzaSymbiosis.refresh({ includeHygiene: false });
          return;
        }
        await window.AzaSymbiosis.applyAction("hygiene_scan", { includeHygiene: true });
        azaToast("Treaty & hygiene scan refreshed", { kind: "ok" });
      });
    }

    const connectVmBtn = $("btn-connect-vm");
    if (connectVmBtn) {
      let connectingVm = false;
      connectVmBtn.addEventListener("click", () => {
        if (connectingVm) return;
        connectingVm = true;
        connectVmBtn.disabled = true;
        connectVmBtn.textContent = "Connecting…";

        const flashRetry = () => {
          connectVmBtn.textContent = "VM Offline · Retry";
          connectVmBtn.disabled = false;
          connectingVm = false;
          setTimeout(() => {
            if (!connectingVm) connectVmBtn.textContent = "⚡ Connect VM";
          }, 1800);
        };

        if (window.ZoeAndroid && typeof window.ZoeAndroid.tryConnectVm === "function") {
          setTimeout(() => {
            let connected = false;
            try {
              connected = Boolean(window.ZoeAndroid.tryConnectVm());
            } catch (_) {
              connected = false;
            }
            if (!connected) flashRetry();
          }, 20);
        } else {
          fetch("/api/health", { cache: "no-store" })
            .then((res) => {
              if (res.ok) {
                window.location.assign("/");
              } else {
                flashRetry();
              }
            })
            .catch(() => flashRetry());
        }
      });
    }
  }

  // ── Boot ──
  syncHapticsButton();
  initTerminal();
  bindEvents();
  if (window.CreativeStudio && typeof window.CreativeStudio.init === "function") {
    window.CreativeStudio.init({
      sendPtyInput,
      launchSession,
      setMode,
      getTelemetry: () => state.telemetry,
      escapeHtml: escHtml,
      apiFetch: api,
      isOfflineApk,
      showOfflineVmNotice,
    });
  }
  if (window.AzaSelftest && typeof window.AzaSelftest.init === "function") {
    window.AzaSelftest.init({
      apiFetch: api,
      isOfflineApk,
      collectPhoneTelemetry,
      setMode,
      azaHaptic,
      azaToast,
    });
  }
  window.addEventListener("aza-route-intent", (e) => {
    const rawRoute = e && e.detail;
    applyRouteIntent(rawRoute);
    if (rawRoute && String(rawRoute).includes("selftest=1") && window.AzaSelftest && typeof window.AzaSelftest.runGauntlet === "function") {
      window.AzaSelftest.runGauntlet({ auto: true, includeMic: false });
    }
  });
  window.addEventListener("aza-share-pending", () => {
    consumeAndroidShare();
  });
  window.addEventListener("online", () => {
    if (isOfflineApk()) return;
    setOfflineBadge(false);
    runTelemetryTick(false);
    loadSessions(true);
    if (window.CreativeStudio && typeof window.CreativeStudio.syncOfflineDrafts === "function") {
      window.CreativeStudio.syncOfflineDrafts();
    }
    if (window.AzaSelftest && typeof window.AzaSelftest.syncPendingReport === "function") {
      window.AzaSelftest.syncPendingReport();
    }
  });
  window.addEventListener("offline", () => {
    if (isOfflineApk()) return;
    setOfflineBadge(true);
    syncSymbiosis({ includeHygiene: false });
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      runTelemetryTick(false);
    } else if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
  });

  const bootParams = new URLSearchParams(window.location.search);
  const autoSelftest = bootParams.get("selftest") === "1";
  const routedOnBoot = applyRouteIntent(window.location.search);

  if (isOfflineApk()) {
    setOfflineBadge(true);
    const connectVmBtn = $("btn-connect-vm");
    if (connectVmBtn) connectVmBtn.hidden = false;
    if (!routedOnBoot) {
      setMode("zoe", false);
      if (window.CreativeStudio && typeof window.CreativeStudio.setSubtab === "function") {
        window.CreativeStudio.setSubtab("resonance");
      }
    }
    runTelemetryTick(false);
  } else {
    if (!navigator.onLine) {
      setOfflineBadge(true);
    }
    loadSessions(true);
    runTelemetryTick(false).then(() => {
      if (navigator.onLine && window.CreativeStudio && typeof window.CreativeStudio.syncOfflineDrafts === "function") {
        window.CreativeStudio.syncOfflineDrafts();
      }
      if (navigator.onLine && window.AzaSelftest && typeof window.AzaSelftest.syncPendingReport === "function") {
        window.AzaSelftest.syncPendingReport();
      }
    });
  }

  if (autoSelftest && window.AzaSelftest && typeof window.AzaSelftest.runGauntlet === "function") {
    window.AzaSelftest.runGauntlet({ auto: true, includeMic: false });
  }

  consumeAndroidShare();
})();
