(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const studio = {
    bridge: null,
    inZoeMode: false,
    activeSubtab: "chat",
    zoeBusy: false,
    zoeWs: null,
    streamBuffer: "",
    activeStreamBubble: null,
    history: [],
    notes: [],
    poems: [],
    activePoemFile: null,
    modelsLoaded: false,
    // Lab Canvas state
    rafId: null,
    labPaused: false,
    lastCanvasFrameTs: 0,
    scene: "plasma",
    frameCount: 0,
    fpsLastTs: 0,
    fpsFrames: 0,
    stars: [],
    lifeCols: 60,
    lifeRows: 30,
    lifeGrid: null,
    lifeNext: null,
    lifeLastStep: 0,
    paintingLife: false,
    // WebAudio Synth state
    audioCtx: null,
    synthPlaying: false,
    synthTimer: null,
    synthStep: 0,
    steps: [true, false, true, true, false, true, false, true],
    scaleHz: [261.63, 293.66, 329.63, 392.00, 440.00, 523.25, 587.33, 659.25],
    scaleNames: ["C4", "D4", "E4", "G4", "A4", "C5", "D5", "E5"],
    // Lab benchmark WS
    benchWs: null,
    // Bounded Creative Breadth A_τ(p) Explorer (isolated from Chat zoeWs / zoeBusy)
    zoeBreadthWs: null,
    zoeBreadthBusy: false,
    breadthData: null,
    breadthCandidates: [],
    breadthTau: 0.15,
    breadthPhi: "shannon",
    breadthTauTimer: null,
    breadthEvalSeq: 0,
    breadthSynthesis: null,
    syncInProgress: false,
  };

  function esc(s) {
    const base = (studio.bridge && studio.bridge.escapeHtml)
      ? studio.bridge.escapeHtml(s == null ? "" : s)
      : String(s == null ? "" : s)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;");
    return String(base)
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function api(url, opts = {}) {
    if (studio.bridge && studio.bridge.apiFetch) {
      return studio.bridge.apiFetch(url, opts);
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

  function wsUrl(path) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}${path}`;
  }

  const LOCAL_NOTES_KEY = "aza_local_zoe_notes";
  const LOCAL_ATELIER_LIST_KEY = "aza_resonance_atelier_list";
  const LOCAL_ATELIER_POEM_PREFIX = "aza_resonance_atelier_poem_";
  const LOCAL_DRAFTS_KEY = "aza_resonance_local_drafts";
  const OFFLINE_POEMS_KEY = "aza_offline_poems_v1";
  const OFFLINE_NOTES_KEY = "aza_offline_notes_v1";

  function isLocalOffline() {
    return !navigator.onLine || Boolean(studio.bridge?.isOfflineApk?.());
  }

  function readBridgeStore(key) {
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.getOfflineSyncStore === "function") {
        const raw = window.ZoeAndroid.getOfflineSyncStore(key);
        if (raw) {
          const parsed = JSON.parse(raw);
          return Array.isArray(parsed) ? parsed : [];
        }
      }
    } catch (_) {}
    return [];
  }

  function writeOfflineStore(key, arr) {
    const cleanArr = (Array.isArray(arr) ? arr : []).slice(0, 100);
    const json = JSON.stringify(cleanArr);
    try {
      localStorage.setItem(key, json);
    } catch (_) {}
    try {
      if (window.ZoeAndroid && typeof window.ZoeAndroid.setOfflineSyncStore === "function") {
        window.ZoeAndroid.setOfflineSyncStore(key, json);
      }
    } catch (_) {}
  }

  function readOfflineStore(key) {
    let localArr = [];
    try {
      const parsed = JSON.parse(localStorage.getItem(key) || "[]");
      if (Array.isArray(parsed)) localArr = parsed;
    } catch (_) {}
    const bridgeArr = readBridgeStore(key);
    if (!bridgeArr.length) return localArr;
    if (!localArr.length) return bridgeArr;

    const merged = new Map();
    const itemTs = (it) => Number(it.updated_at || (it.ts ? Number(it.ts) * 1000 : 0)) || 0;
    const addItem = (it) => {
      if (!it || typeof it !== "object") return;
      const k = it.client_id || it.file;
      if (!k) return;
      const prev = merged.get(k);
      if (!prev) {
        merged.set(k, it);
        return;
      }
      const tPrev = itemTs(prev);
      const tCur = itemTs(it);
      if (tCur > tPrev) {
        merged.set(k, it);
      } else if (tCur === tPrev && it.synced === false && prev.synced !== false) {
        merged.set(k, it);
      }
    };
    for (const it of localArr) addItem(it);
    for (const it of bridgeArr) addItem(it);
    return Array.from(merged.values());
  }

  function makeClientId(prefix) {
    return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
  }

  function loadLocalNotes() {
    let base = [];
    try {
      const arr = JSON.parse(localStorage.getItem(LOCAL_NOTES_KEY) || "[]");
      if (Array.isArray(arr)) base = arr;
    } catch (_) {}
    const offlineNotes = readOfflineStore(OFFLINE_NOTES_KEY).filter((n) => n && n.synced === false);
    if (!offlineNotes.length) return base;
    const seen = new Set(base.map((n) => n.client_id || n.id));
    const extras = [];
    for (const n of offlineNotes) {
      const cid = n.client_id;
      if (cid && !seen.has(cid) && !seen.has(`loc-${cid}`)) {
        extras.push({
          id: `loc-${cid}`,
          client_id: cid,
          tag: n.tag || "note",
          text: n.text || "",
          ts: n.ts || Date.now() / 1000,
        });
      }
    }
    return [...extras, ...base].slice(0, 100);
  }

  function saveLocalNotes(notes) {
    try {
      localStorage.setItem(LOCAL_NOTES_KEY, JSON.stringify((notes || []).slice(0, 100)));
    } catch (_) {}
  }

  function upsertOfflineNote(entry) {
    const arr = readOfflineStore(OFFLINE_NOTES_KEY).filter((n) => n && n.client_id !== entry.client_id);
    arr.unshift(entry);
    writeOfflineStore(OFFLINE_NOTES_KEY, arr);
    return entry;
  }

  function removeOfflineNote(nidOrClientId) {
    if (!nidOrClientId) return;
    const rawId = String(nidOrClientId);
    const arr = readOfflineStore(OFFLINE_NOTES_KEY);
    const filtered = arr.filter((n) => {
      if (!n) return false;
      if (n.client_id === rawId) return false;
      if (`loc-${n.client_id}` === rawId) return false;
      if (n.server_id && n.server_id === rawId) return false;
      return true;
    });
    if (filtered.length !== arr.length) {
      writeOfflineStore(OFFLINE_NOTES_KEY, filtered);
    }
  }

  async function addNoteLocalOrRemote(text, tag = "note") {
    const cleanText = String(text || "").trim();
    if (!cleanText) return studio.notes;
    const cleanTag = String(tag || "note").trim().slice(0, 20) || "note";
    const clientId = makeClientId("note");
    const nowSec = Date.now() / 1000;
    const pushLocal = () => {
      const note = {
        id: `loc-${clientId}`,
        client_id: clientId,
        tag: cleanTag,
        text: cleanText,
        ts: nowSec,
      };
      upsertOfflineNote({
        client_id: clientId,
        tag: cleanTag,
        text: cleanText,
        ts: nowSec,
        synced: false,
        server_id: null,
        updated_at: Date.now(),
      });
      const notes = [note, ...loadLocalNotes().filter((n) => n.id !== note.id)].slice(0, 100);
      saveLocalNotes(notes);
      studio.notes = notes;
      renderNotes(studio.notes);
      return notes;
    };
    if (isLocalOffline()) {
      return pushLocal();
    }
    try {
      const res = await api("/api/zoe/notes", {
        method: "POST",
        body: JSON.stringify({ text: cleanText, tag: cleanTag, client_id: clientId }),
      });
      studio.notes = res.notes || studio.notes;
      saveLocalNotes(studio.notes);
      renderNotes(studio.notes);
      return studio.notes;
    } catch (err) {
      const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
      if (isNet) return pushLocal();
      throw err;
    }
  }

  async function deleteNoteLocalOrRemote(nid) {
    const removeLocal = () => {
      removeOfflineNote(nid);
      const filtered = loadLocalNotes().filter((n) => n.id !== nid && n.client_id !== nid);
      saveLocalNotes(filtered);
      studio.notes = filtered;
      renderNotes(studio.notes);
      return filtered;
    };
    if (isLocalOffline() || String(nid || "").startsWith("loc-")) {
      return removeLocal();
    }
    try {
      const res = await api(`/api/zoe/notes/${encodeURIComponent(nid)}`, { method: "DELETE" });
      removeOfflineNote(nid);
      studio.notes = res.notes || [];
      saveLocalNotes(studio.notes);
      renderNotes(studio.notes);
      return studio.notes;
    } catch (err) {
      const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
      if (isNet) return removeLocal();
      throw err;
    }
  }

  function loadLocalAtelierList() {
    let base = [];
    try {
      const arr = JSON.parse(localStorage.getItem(LOCAL_ATELIER_LIST_KEY) || "[]");
      if (Array.isArray(arr)) base = arr;
    } catch (_) {}
    const offlinePoems = readOfflineStore(OFFLINE_POEMS_KEY).filter((p) => p && p.file);
    if (!offlinePoems.length) return base;
    const byFile = new Map(base.map((p) => [p.file, p]));
    for (const p of offlinePoems) {
      if (p.synced === false || !byFile.has(p.file)) {
        const words = (String(p.body || "").match(/[A-Za-z0-9']+/g) || []).length;
        byFile.set(p.file, { file: p.file, title: p.title, date: p.date, words });
        try {
          if (!localStorage.getItem(LOCAL_ATELIER_POEM_PREFIX + p.file)) {
            localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + p.file, JSON.stringify({
              file: p.file,
              title: p.title,
              body: p.body,
              date: p.date,
              words,
            }));
          }
        } catch (_) {}
      }
    }
    return Array.from(byFile.values()).slice(0, 100);
  }

  function saveLocalAtelierList(list) {
    try {
      localStorage.setItem(LOCAL_ATELIER_LIST_KEY, JSON.stringify((list || []).slice(0, 100)));
    } catch (_) {}
  }

  function makeLocalPoemFilename(title, dateStr = null) {
    const d = dateStr || new Date().toISOString().slice(0, 10);
    const slug = String(title || "untitled")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 36) || "untitled";
    return `${d}-${slug}.md`;
  }

  function upsertOfflinePoem({ title, body, file = null, date = null, synced = false } = {}) {
    const cleanTitle = String(title || "").trim() || "Untitled";
    const cleanBody = String(body || "");
    const cleanDate = date || new Date().toISOString().slice(0, 10);
    const targetFile = file || makeLocalPoemFilename(cleanTitle, cleanDate);
    const words = (cleanBody.match(/[A-Za-z0-9']+/g) || []).length;
    const poems = readOfflineStore(OFFLINE_POEMS_KEY);
    const existing = poems.find((p) => p && p.file === targetFile);
    const clientId = existing?.client_id || makeClientId("poem");
    const entry = {
      client_id: clientId,
      file: targetFile,
      title: cleanTitle,
      body: cleanBody,
      date: existing?.date || cleanDate,
      synced: Boolean(synced),
      updated_at: Date.now(),
    };
    const nextPoems = [entry, ...poems.filter((p) => p && p.file !== targetFile && p.client_id !== clientId)];
    writeOfflineStore(OFFLINE_POEMS_KEY, nextPoems);

    const poemDetail = { file: targetFile, title: cleanTitle, body: cleanBody, date: entry.date, words };
    try {
      localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + targetFile, JSON.stringify(poemDetail));
    } catch (_) {}
    const list = loadLocalAtelierList().filter((p) => p.file !== targetFile);
    list.unshift({ file: targetFile, title: cleanTitle, date: entry.date, words });
    saveLocalAtelierList(list);
    try {
      const drafts = JSON.parse(localStorage.getItem(LOCAL_DRAFTS_KEY) || "[]");
      const arr = Array.isArray(drafts) ? drafts : [];
      arr.unshift({ title: cleanTitle, body: cleanBody, file: targetFile, savedAt: new Date().toISOString() });
      localStorage.setItem(LOCAL_DRAFTS_KEY, JSON.stringify(arr.slice(0, 20)));
    } catch (_) {}
    return poemDetail;
  }

  function removeOfflinePoem(targetFile) {
    if (!targetFile) return;
    try {
      localStorage.removeItem(LOCAL_ATELIER_POEM_PREFIX + targetFile);
    } catch (_) {}
    saveLocalAtelierList(loadLocalAtelierList().filter((p) => p.file !== targetFile));
    const poems = readOfflineStore(OFFLINE_POEMS_KEY);
    const filtered = poems.filter((p) => p && p.file !== targetFile);
    if (filtered.length !== poems.length) {
      writeOfflineStore(OFFLINE_POEMS_KEY, filtered);
    }
  }

  function savePoemLocally(title, body, existingFile = null) {
    return upsertOfflinePoem({ title, body, file: existingFile, synced: false });
  }

  async function syncOfflineDrafts() {
    if (studio.syncInProgress || isLocalOffline()) return { synced: 0 };
    studio.syncInProgress = true;
    let syncedCount = 0;
    try {
      const poems = readOfflineStore(OFFLINE_POEMS_KEY);
      for (let i = 0; i < poems.length; i++) {
        const p = poems[i];
        if (!p || p.synced !== false) continue;
        try {
          const res = await api("/api/poems", {
            method: "POST",
            body: JSON.stringify({
              title: p.title || "Untitled",
              body: p.body || "",
              file: p.file || undefined,
              date: p.date || undefined,
            }),
          });
          p.synced = true;
          p.updated_at = Date.now();
          if (res?.poem?.file) p.file = res.poem.file;
          writeOfflineStore(OFFLINE_POEMS_KEY, poems);
          if (res?.poem && p.file) {
            try {
              localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + p.file, JSON.stringify(res.poem));
            } catch (_) {}
          }
          syncedCount += 1;
        } catch (err) {
          const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
          if (isNet) break;
        }
      }

      const notes = readOfflineStore(OFFLINE_NOTES_KEY);
      for (let i = 0; i < notes.length; i++) {
        const n = notes[i];
        if (!n || n.synced !== false) continue;
        try {
          const res = await api("/api/zoe/notes", {
            method: "POST",
            body: JSON.stringify({
              text: n.text || "",
              tag: n.tag || "note",
              client_id: n.client_id,
            }),
          });
          n.synced = true;
          n.server_id = res?.note?.id || n.server_id || null;
          n.updated_at = Date.now();
          writeOfflineStore(OFFLINE_NOTES_KEY, notes);
          syncedCount += 1;
        } catch (err) {
          const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
          if (isNet) break;
        }
      }

      if (syncedCount > 0) {
        await loadPoems();
        if (window.ResonanceStudio && typeof window.ResonanceStudio.refreshAtelier === "function") {
          await window.ResonanceStudio.refreshAtelier();
        }
        await loadZoeState();
        if (typeof window.azaToast === "function") {
          window.azaToast(`Synced ${syncedCount} offline draft(s) to VM`, { kind: "ok" });
        }
      }
      return { synced: syncedCount };
    } finally {
      studio.syncInProgress = false;
    }
  }

  const SUBVIEW_IDS = {
    chat: "zoe-subview-chat",
    atelier: "zoe-subview-atelier",
    lab: "zoe-subview-lab",
    breadth: "zoe-subview-breadth",
    notes: "zoe-subview-notes",
    resonance: "zoe-subview-resonance",
    flow: "zoe-subview-flow",
  };

  // ── Sub-tab Management ──
  function setSubtab(tab) {
    studio.activeSubtab = tab;
    const tabsEl = $("zoe-subtabs");
    if (tabsEl) {
      tabsEl.querySelectorAll("[data-subtab]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.subtab === tab);
      });
    }
    Object.entries(SUBVIEW_IDS).forEach(([name, id]) => {
      const panel = $(id);
      if (panel) panel.classList.toggle("active", name === tab);
    });

    if (tab === "atelier") loadPoems();
    if (tab === "notes") loadZoeState();
    if (tab === "breadth" && !studio.breadthData && !studio.zoeBreadthBusy) {
      loadBreadthDemo();
    }
    syncLabLoops();
    if (window.ResonanceStudio && typeof window.ResonanceStudio.onSubtabChange === "function") {
      window.ResonanceStudio.onSubtabChange(tab);
    }
    window.FlowStudio?.onSubtabChange?.(tab);
  }

  function onModeChange(mode) {
    studio.inZoeMode = mode === "zoe";
    if (studio.inZoeMode) {
      loadZoeState();
      loadModels();
      if (studio.activeSubtab === "atelier") loadPoems();
      if (studio.activeSubtab === "breadth" && !studio.breadthData && !studio.zoeBreadthBusy) {
        loadBreadthDemo();
      }
    }
    syncLabLoops();
    if (window.ResonanceStudio && typeof window.ResonanceStudio.onModeChange === "function") {
      window.ResonanceStudio.onModeChange(mode);
    }
    window.FlowStudio?.onModeChange?.(mode);
  }

  // ── Load State & Models ──
  async function loadModels() {
    if (studio.modelsLoaded) return;
    if (studio.bridge?.isOfflineApk?.()) return;
    const sel = $("zoe-model");
    if (!sel) return;
    try {
      const data = await api("/api/agy/models");
      const models = data.models || [];
      if (models.length) {
        const cur = sel.value;
        sel.innerHTML = `<option value="">Default</option>`;
        for (const m of models) {
          const opt = document.createElement("option");
          opt.value = m.id;
          opt.textContent = m.label || m.id;
          sel.appendChild(opt);
        }
        if (cur) sel.value = cur;
        else if (data.default && [...sel.options].some((o) => o.value === data.default)) {
          sel.value = data.default;
        }
      }
      studio.modelsLoaded = true;
    } catch (_) {}
  }

  async function loadZoeState() {
    if (studio.bridge?.isOfflineApk?.()) {
      studio.notes = loadLocalNotes();
      studio.poems = loadLocalAtelierList();
      if (!studio.history.length) {
        renderHistory([]);
      }
      renderNotes(studio.notes);
      return;
    }
    try {
      const data = await api("/api/zoe/state");
      studio.history = data.history || [];
      studio.notes = data.notes || [];
      studio.poems = data.poems || [];
      saveLocalNotes(studio.notes);
      renderHistory(studio.history);
      renderNotes(studio.notes);
      if (typeof data.streak === "number" && $("zoe-atelier-streak")) {
        $("zoe-atelier-streak").textContent = `Streak ${data.streak}d`;
      }
    } catch (_) {
      studio.notes = loadLocalNotes();
      studio.poems = loadLocalAtelierList();
      if (!studio.history.length) renderHistory([]);
      renderNotes(studio.notes);
    }
  }

  // ── Chat Formatting & Actions ──
  function extractCodeCommands(text) {
    const blocks = [];
    const re = /```(?:[a-zA-Z0-9_-]*)\n([\s\S]*?)```/g;
    let m;
    while ((m = re.exec(text)) !== null) {
      const code = m[1].trim();
      if (code) blocks.push(code);
    }
    return blocks;
  }

  function formatRichText(text) {
    const raw = String(text || "");
    const parts = [];
    const fenceRe = /```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g;
    let last = 0;
    let m;
    while ((m = fenceRe.exec(raw)) !== null) {
      if (m.index > last) {
        parts.push(formatInline(raw.slice(last, m.index)));
      }
      parts.push(`<pre class="msg-code">${esc(m[2].trimEnd())}</pre>`);
      last = m.index + m[0].length;
    }
    if (last < raw.length) {
      parts.push(formatInline(raw.slice(last)));
    }
    return parts.join("");
  }

  function formatInline(segment) {
    return esc(segment).replace(/`([^`\n]+)`/g, (_, code) => `<code class="msg-inline-code">${code}</code>`);
  }

  function makeBubbleElement(item) {
    const div = document.createElement("div");
    const isUser = item.role === "user";
    div.className = `msg-bubble ${isUser ? "user" : "zoe"}`;
    const who = isUser ? "YOU" : `ZOE${item.lens ? " · " + item.lens.toUpperCase() : ""}`;
    const t = item.ts ? new Date(item.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.textContent = `${who}${t ? " · " + t : ""}`;
    div.appendChild(meta);

    const body = document.createElement("div");
    body.className = "msg-body";
    body.innerHTML = formatRichText(item.text || "");
    div.appendChild(body);

    if (!isUser && item.text) {
      const actions = document.createElement("div");
      actions.className = "msg-actions";

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "msg-act-btn";
      copyBtn.textContent = "Copy";
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(item.text);
          copyBtn.textContent = "Copied";
          setTimeout(() => { copyBtn.textContent = "Copy"; }, 1200);
        } catch (_) {}
      });
      actions.appendChild(copyBtn);

      const pinBtn = document.createElement("button");
      pinBtn.type = "button";
      pinBtn.className = "msg-act-btn";
      pinBtn.textContent = "Pin Note";
      pinBtn.addEventListener("click", async () => {
        try {
          await addNoteLocalOrRemote(item.text.slice(0, 600), "spark");
          pinBtn.textContent = "Pinned ✓";
        } catch (_) {}
      });
      actions.appendChild(pinBtn);

      const poemBtn = document.createElement("button");
      poemBtn.type = "button";
      poemBtn.className = "msg-act-btn";
      poemBtn.textContent = "Save as Poem";
      poemBtn.addEventListener("click", () => {
        const lines = item.text.trim().split("\n");
        const firstLine = lines[0].replace(/^#+\s*/, "").slice(0, 48) || "Zoe Draft";
        if ($("zoe-poem-title")) $("zoe-poem-title").value = firstLine;
        if ($("zoe-poem-body")) $("zoe-poem-body").value = item.text.trim();
        studio.activePoemFile = null;
        if ($("zoe-poem-file-label")) $("zoe-poem-file-label").textContent = "New draft from Zoe";
        renderPoemMeter();
        setSubtab("atelier");
      });
      actions.appendChild(poemBtn);

      const cmds = extractCodeCommands(item.text);
      if (cmds.length && studio.bridge && studio.bridge.sendPtyInput) {
        const runBtn = document.createElement("button");
        runBtn.type = "button";
        runBtn.className = "msg-act-btn cmd";
        runBtn.textContent = "▶ Send cmd to Shell";
        runBtn.addEventListener("click", () => {
          const firstCmd = cmds[0].split("\n")[0].trim();
          if (firstCmd) {
            studio.bridge.setMode("terminal", false);
            studio.bridge.sendPtyInput(firstCmd + "\r");
          }
        });
        actions.appendChild(runBtn);
      }

      div.appendChild(actions);
    }
    return div;
  }

  function renderHistory(history) {
    const box = $("zoe-messages");
    if (!box) return;
    box.innerHTML = "";
    if (!history.length) {
      const welcome = document.createElement("div");
      welcome.className = "msg-bubble zoe";
      welcome.innerHTML = studio.bridge?.isOfflineApk?.()
        ? `<div class="msg-meta">STANDALONE ZOE (OFFLINE) · READY</div>Hi! I'm <strong>Zoe</strong> running standalone on your device. <strong>🎬 Flow</strong>, <strong>♪ Resonance</strong>, <strong>◈ A_τ</strong> (Local Fast), <strong>✍ Atelier</strong>, <strong>✦ Lab</strong>, and <strong>📌 Notes</strong> work 100% locally. Tap <strong>⚡ Connect VM</strong> in the top bar whenever your Linux VM is running to enable live Antigravity (<code>agy</code>) chat.`
        : `<div class="msg-meta">CREATIVE INTELLIGENCE · ZOE READY</div>Hi! I'm <strong>Zoe</strong>, your Creative Intelligence companion in <code>/home/droid</code> — wired to Antigravity, <strong>🎬 Flow</strong> Cinema Studio, your <code>/home/droid/poems</code> Atelier, NextOS telemetry, and the Pocket Demoscene Lab. Pick a lens below or tap a spark chip above!`;
      box.appendChild(welcome);
      return;
    }
    for (const item of history) {
      box.appendChild(makeBubbleElement(item));
    }
    box.scrollTop = box.scrollHeight;
  }

  function setBusy(busy) {
    studio.zoeBusy = busy;
    if ($("zoe-send")) {
      $("zoe-send").disabled = busy;
      $("zoe-send").textContent = busy ? "…" : "Send";
    }
    if ($("zoe-stop")) {
      $("zoe-stop").hidden = !busy;
    }
  }

  function ensureZoeWs() {
    return new Promise((resolve, reject) => {
      if (studio.zoeWs && studio.zoeWs.readyState === WebSocket.OPEN) {
        resolve(studio.zoeWs);
        return;
      }
      if (studio.zoeWs) {
        try { studio.zoeWs.close(); } catch (_) {}
      }
      const ws = new WebSocket(wsUrl("/ws/zoe"));
      studio.zoeWs = ws;
      const timer = setTimeout(() => {
        try { ws.close(); } catch (_) {}
        reject(new Error("WS timeout"));
      }, 2500);

      ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve(ws);
      }, { once: true });

      ws.addEventListener("error", () => {
        clearTimeout(timer);
        reject(new Error("WS error"));
      }, { once: true });
    });
  }

  async function sendZoeMessage(text, overrideLens = null) {
    const trimmed = String(text || "").trim();
    if (!trimmed || studio.zoeBusy) return;

    const lensEl = $("zoe-lens");
    if (overrideLens && lensEl) lensEl.value = overrideLens;
    const lens = lensEl ? lensEl.value : "companion";
    const model = $("zoe-model") ? $("zoe-model").value : "";
    const effort = $("zoe-effort") ? $("zoe-effort").value : "medium";
    const includeTel = $("zoe-include-tel") ? $("zoe-include-tel").checked : true;

    const box = $("zoe-messages");
    if (isLocalOffline()) {
      if (box) {
        box.appendChild(makeBubbleElement({ role: "user", text: trimmed, ts: Date.now() / 1000 }));
        const offlineNote = document.createElement("div");
        offlineNote.className = "msg-bubble zoe";
        offlineNote.innerHTML = studio.bridge?.isOfflineApk?.()
          ? `<div class="msg-meta">STANDALONE ZOE (OFFLINE)</div>Live Antigravity (<code>agy</code>) chat requires the Linux VM. Tap <strong>⚡ Connect VM</strong> when the VM is running — meanwhile <strong>✍ Atelier</strong>, <strong>✦ Lab</strong>, <strong>◈ A_τ</strong>, <strong>📌 Notes</strong>, and <strong>♪ Resonance</strong> work 100% locally!`
          : `<div class="msg-meta">ZOE · OFFLINE MODE</div>You're currently offline, so live Antigravity (<code>agy</code>) chat isn't reachable. Meanwhile, <strong>✍ Atelier</strong>, <strong>✦ Lab</strong>, <strong>◈ A_τ</strong> (Local Fast), and <strong>♪ Resonance</strong> work 100% offline!`;
        box.appendChild(offlineNote);
        box.scrollTop = box.scrollHeight;
      }
      return;
    }

    setBusy(true);

    if (box) {
      box.appendChild(makeBubbleElement({ role: "user", text: trimmed, ts: Date.now() / 1000 }));
      const pending = document.createElement("div");
      pending.className = "msg-bubble zoe";
      pending.innerHTML = `<div class="msg-meta">ZOE · ${esc(lens.toUpperCase())} · STREAMING…</div><div class="msg-body">Thinking…</div>`;
      box.appendChild(pending);
      box.scrollTop = box.scrollHeight;
      studio.activeStreamBubble = pending;
      studio.streamBuffer = "";
    }

    try {
      const ws = await ensureZoeWs();
      await new Promise((resolve, reject) => {
        let settled = false;
        const onMsg = (ev) => {
          let msg;
          try { msg = JSON.parse(ev.data); } catch (_) { return; }
          if (msg.type === "start") {
            studio.streamBuffer = "";
          } else if (msg.type === "delta") {
            studio.streamBuffer += msg.text || "";
            if (studio.activeStreamBubble) {
              const bodyEl = studio.activeStreamBubble.querySelector(".msg-body");
              if (bodyEl) bodyEl.innerHTML = formatRichText(studio.streamBuffer);
              if (box) box.scrollTop = box.scrollHeight;
            }
          } else if (msg.type === "done") {
            cleanup();
            if (Array.isArray(msg.history)) {
              studio.history = msg.history;
              renderHistory(studio.history);
            } else if (msg.cancelled) {
              renderHistory(studio.history);
            }
            settled = true;
            resolve();
          } else if (msg.type === "error") {
            cleanup();
            if (studio.activeStreamBubble) {
              studio.activeStreamBubble.innerHTML = `<div class="msg-meta">ZOE · ERROR</div>${esc(msg.message || "Error")}`;
            }
            settled = true;
            resolve();
          }
        };
        const onClose = () => {
          cleanup();
          if (!settled) reject(new Error("Stream closed"));
        };
        const cleanup = () => {
          ws.removeEventListener("message", onMsg);
          ws.removeEventListener("close", onClose);
        };
        ws.addEventListener("message", onMsg);
        ws.addEventListener("close", onClose);
        ws.send(JSON.stringify({
          action: "chat",
          message: trimmed,
          include_telemetry: includeTel,
          effort,
          lens,
          model,
        }));
      });
    } catch (_) {
      // Fallback to HTTP POST /api/zoe/chat
      try {
        const res = await api("/api/zoe/chat", {
          method: "POST",
          body: JSON.stringify({
            message: trimmed,
            include_telemetry: includeTel,
            effort,
            lens,
            model,
          }),
        });
        studio.history = res.history || [];
        renderHistory(studio.history);
      } catch (err) {
        if (studio.activeStreamBubble) {
          const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
          studio.activeStreamBubble.innerHTML = isNet
            ? `<div class="msg-meta">ZOE · OFFLINE</div>Connection unavailable for Zoe AI chat. Local Atelier, Lab, and ♪ Resonance remain active offline.`
            : `<div class="msg-meta">ZOE · ERROR</div>${esc(err.message)}`;
        }
      }
    } finally {
      studio.activeStreamBubble = null;
      setBusy(false);
    }
  }

  function stopZoeStream() {
    if (studio.zoeWs && studio.zoeWs.readyState === WebSocket.OPEN) {
      try {
        studio.zoeWs.send(JSON.stringify({ action: "stop" }));
      } catch (_) {}
    }
    setBusy(false);
  }

  // ── Atelier (Poetry Studio & Zine) ──
  function estSyllables(word) {
    let w = String(word || "").toLowerCase().replace(/[^a-z]/g, "");
    if (!w) return 0;
    if (w.length <= 3) return 1;
    w = w.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, "");
    w = w.replace(/^y/, "");
    const groups = w.match(/[aeiouy]{1,2}/g);
    return Math.max(1, groups ? groups.length : 0);
  }

  function renderPoemMeter() {
    const bodyEl = $("zoe-poem-body");
    const meterEl = $("zoe-poem-meter");
    const statsEl = $("zoe-poem-stats");
    if (!bodyEl || !meterEl) return;

    const lines = bodyEl.value.split("\n").filter((l) => l.trim().length > 0);
    const words = [];
    for (const l of lines) {
      const m = l.match(/[A-Za-z']+/g);
      if (m) words.push(...m);
    }
    const lowerWords = words.map((w) => w.toLowerCase());
    const freq = new Map();
    for (const w of lowerWords) {
      freq.set(w, (freq.get(w) || 0) + 1);
    }
    const uniq = freq.size;
    const totalW = lowerWords.length;
    const richness = totalW ? ((uniq / totalW) * 100).toFixed(1) : "0.0";

    const tauLex = 0.02;
    let aTauLex = 0;
    let hBits = 0;
    let tailWord = "";
    let tailLeap = 0;
    if (totalW > 0) {
      for (const cnt of freq.values()) {
        const p = cnt / totalW;
        if (p > tauLex) aTauLex += 1;
        if (p > 0) hBits -= p * Math.log2(p);
      }
      tailWord = lowerWords[totalW - 1];
      const pTail = (freq.get(tailWord) || 0) / totalW;
      for (const cnt of freq.values()) {
        if (cnt / totalW > pTail) tailLeap += 1;
      }
    }

    if (statsEl) {
      statsEl.textContent = totalW
        ? `${lines.length}L · ${totalW}W · ${richness}% vocab · A_0.02=${aTauLex} · leap=${tailLeap}`
        : `0L · 0W · 0.0% vocab · A_0.02=0`;
    }

    if (!lines.length) {
      meterEl.innerHTML = `<div class="muted-mono">Type verse above to inspect syllable cadence, vocabulary richness, and lexical A_τ.</div>`;
      return;
    }

    const lexChip = `<div class="atelier-breadth-chip"><span>Lexical A_τ (τ=0.02): <strong>${aTauLex}</strong></span><span>H(p)=${hBits.toFixed(2)}b</span><span>Tail "${esc(tailWord)}" N400 leap=${tailLeap}</span></div>`;

    meterEl.innerHTML = lexChip + lines.map((line, idx) => {
      const syl = line.trim().split(/\s+/).reduce((acc, w) => acc + estSyllables(w), 0);
      const pct = Math.min(100, Math.round((syl / 18) * 100));
      return `<div class="meter-row">
        <span class="muted-mono">${idx + 1}</span>
        <span class="muted-mono">${syl} syl</span>
        <div class="meter-bar-track"><div class="meter-bar-fill" style="width:${pct}%"></div></div>
        <span class="meter-line">${esc(line)}</span>
      </div>`;
    }).join("");
  }

  async function loadPoems() {
    const listEl = $("zoe-poem-list");
    if (!listEl) return;
    const renderList = (poems, streak = 0, totalWords = 0) => {
      studio.poems = poems || [];
      if ($("zoe-atelier-streak")) $("zoe-atelier-streak").textContent = `Streak ${streak}d`;
      if ($("zoe-atelier-words")) $("zoe-atelier-words").textContent = `${totalWords} words`;
      if ($("zoe-poem-count")) $("zoe-poem-count").textContent = String(studio.poems.length);

      if (!studio.poems.length) {
        listEl.innerHTML = `<div class="muted-mono">No poems in /home/droid/poems yet. Compose one below!</div>`;
        return;
      }
      listEl.innerHTML = "";
      for (const p of studio.poems) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `poem-item${studio.activePoemFile === p.file ? " active" : ""}`;
        btn.innerHTML = `<div><div class="poem-item-title">${esc(p.title)}</div><div class="poem-item-meta">${esc(p.date || "")} · ${esc(p.file)}</div></div><span class="poem-item-meta">${p.words || 0}w</span>`;
        btn.addEventListener("click", () => openPoem(p.file));
        listEl.appendChild(btn);
      }
    };

    if (isLocalOffline()) {
      const cached = loadLocalAtelierList();
      const totalWords = cached.reduce((acc, p) => acc + Number(p.words || 0), 0);
      renderList(cached, 0, totalWords);
      return;
    }

    try {
      const data = await api("/api/poems");
      saveLocalAtelierList(data.poems || []);
      renderList(data.poems || [], data.streak || 0, data.total_words || 0);
    } catch (_) {
      const cached = loadLocalAtelierList();
      const totalWords = cached.reduce((acc, p) => acc + Number(p.words || 0), 0);
      renderList(cached, 0, totalWords);
    }
  }

  async function openPoem(file) {
    let p = null;
    if (isLocalOffline()) {
      try {
        p = JSON.parse(localStorage.getItem(LOCAL_ATELIER_POEM_PREFIX + file) || "null");
      } catch (_) {
        p = null;
      }
    } else {
      try {
        p = await api(`/api/poems/${encodeURIComponent(file)}`);
        try {
          localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + file, JSON.stringify(p));
        } catch (_) {}
      } catch (_) {
        try {
          p = JSON.parse(localStorage.getItem(LOCAL_ATELIER_POEM_PREFIX + file) || "null");
        } catch (_) {
          p = null;
        }
      }
    }
    if (!p) return;
    studio.activePoemFile = p.file || file;
    if ($("zoe-poem-title")) $("zoe-poem-title").value = p.title || "";
    if ($("zoe-poem-body")) $("zoe-poem-body").value = p.body || "";
    if ($("zoe-poem-file-label")) $("zoe-poem-file-label").textContent = p.file || file;
    renderPoemMeter();
    loadPoems();
  }

  async function savePoem() {
    const title = ($("zoe-poem-title")?.value || "").trim() || "Untitled";
    const body = $("zoe-poem-body")?.value || "";
    const payload = { title, body };
    if (studio.activePoemFile) payload.file = studio.activePoemFile;
    const btn = $("zoe-poem-save");
    const lbl = $("zoe-poem-file-label");

    if (isLocalOffline()) {
      const saved = savePoemLocally(title, body, studio.activePoemFile);
      studio.activePoemFile = saved.file;
      if (lbl) lbl.textContent = `${saved.file} (saved locally)`;
      await loadPoems();
      if (window.ResonanceStudio && typeof window.ResonanceStudio.refreshAtelier === "function") {
        window.ResonanceStudio.refreshAtelier();
      }
      if (btn) {
        btn.textContent = "Saved Local ✓";
        setTimeout(() => { btn.textContent = "Save Poem"; }, 1400);
      }
      return;
    }

    if (btn) btn.textContent = "Saving…";
    try {
      const res = await api("/api/poems", { method: "POST", body: JSON.stringify(payload) });
      if (res.poem && res.poem.file) {
        studio.activePoemFile = res.poem.file;
        if (lbl) lbl.textContent = res.poem.file;
        upsertOfflinePoem({
          title: res.poem.title || title,
          body: res.poem.body ?? body,
          file: res.poem.file,
          date: res.poem.date,
          synced: true,
        });
      }
      await loadPoems();
      if (window.ResonanceStudio && typeof window.ResonanceStudio.refreshAtelier === "function") {
        window.ResonanceStudio.refreshAtelier();
      }
      if (btn) {
        btn.textContent = "Saved ✓";
        setTimeout(() => { btn.textContent = "Save Poem"; }, 1200);
      }
    } catch (err) {
      if (btn) btn.textContent = "Save Poem";
      const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
      if (isNet) {
        const saved = savePoemLocally(title, body, studio.activePoemFile);
        studio.activePoemFile = saved.file;
        if (lbl) lbl.textContent = `${saved.file} (saved locally)`;
        await loadPoems();
        if (window.ResonanceStudio && typeof window.ResonanceStudio.refreshAtelier === "function") {
          window.ResonanceStudio.refreshAtelier();
        }
      } else if (lbl) {
        lbl.textContent = `Save failed: ${err.message}`;
      }
    }
  }

  async function deleteCurrentPoem() {
    if (!studio.activePoemFile) return;
    const targetFile = studio.activePoemFile;
    const clearAndRefresh = async () => {
      studio.activePoemFile = null;
      if ($("zoe-poem-title")) $("zoe-poem-title").value = "";
      if ($("zoe-poem-body")) $("zoe-poem-body").value = "";
      if ($("zoe-poem-file-label")) $("zoe-poem-file-label").textContent = "New draft";
      renderPoemMeter();
      await loadPoems();
      if (window.ResonanceStudio && typeof window.ResonanceStudio.refreshAtelier === "function") {
        window.ResonanceStudio.refreshAtelier();
      }
    };
    const deleteLocal = () => {
      removeOfflinePoem(targetFile);
    };
    if (isLocalOffline()) {
      deleteLocal();
      await clearAndRefresh();
      return;
    }
    try {
      await api(`/api/poems/${encodeURIComponent(targetFile)}`, { method: "DELETE" });
      deleteLocal();
      await clearAndRefresh();
    } catch (err) {
      const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
      if (isNet) {
        deleteLocal();
        await clearAndRefresh();
      }
    }
  }

  async function remixCurrentPoem() {
    const title = ($("zoe-poem-title")?.value || "").trim() || "Untitled";
    const body = ($("zoe-poem-body")?.value || "").trim();
    const box = $("zoe-poem-remix-box");
    const btn = $("zoe-poem-remix");
    if (!box) return;
    box.hidden = false;
    if (isLocalOffline()) {
      box.textContent = "Offline — Zoe AI remix needs the Linux VM connection. You can still write, check cadence, and perform in ♪ Resonance offline.";
      return;
    }
    box.textContent = "Zoe (Poet lens) is composing a continuation…";
    if (btn) btn.disabled = true;
    try {
      const prompt = body
        ? `Continue or remix this poem titled "${title}" with 4 matching lines in the same cadence:\n\n${body}`
        : `Write a fresh 4-to-6 line poem titled "${title}" inspired by lean pocket Linux craftsmanship.`;
      const res = await api("/api/zoe/chat", {
        method: "POST",
        body: JSON.stringify({
          message: prompt,
          lens: "poet",
          effort: $("zoe-effort")?.value || "medium",
          model: $("zoe-model")?.value || "",
          include_telemetry: false,
        }),
      });
      const replyText = res.reply?.text || "";
      box.innerHTML = "";
      const txt = document.createElement("div");
      txt.textContent = replyText;
      const applyBtn = document.createElement("button");
      applyBtn.type = "button";
      applyBtn.className = "pill-btn zoe";
      applyBtn.style.marginTop = "8px";
      applyBtn.textContent = "Append to Draft";
      applyBtn.addEventListener("click", () => {
        const b = $("zoe-poem-body");
        if (b) {
          b.value = (b.value.trimEnd() ? b.value.trimEnd() + "\n\n" : "") + replyText.trim();
          renderPoemMeter();
        }
      });
      box.appendChild(txt);
      box.appendChild(applyBtn);
    } catch (err) {
      const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
      box.textContent = isNet
        ? "Offline — Zoe AI remix needs a connection. Local cadence meter & ♪ Resonance remain active."
        : `Remix error: ${err.message}`;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function publishAndViewZine() {
    if (isLocalOffline()) {
      if ($("zoe-poem-file-label")) {
        $("zoe-poem-file-label").textContent = "Offline — tap ⚡ Connect VM to publish /zine to /home/droid/poems";
      }
      return;
    }
    try {
      await api("/api/poems/publish", { method: "POST", body: JSON.stringify({}) });
      const frame = $("zoe-zine-frame");
      if (frame) frame.src = `/zine?t=${Date.now()}`;
      if ($("zoe-zine-modal")) $("zoe-zine-modal").classList.add("open");
    } catch (err) {
      if ($("zoe-poem-file-label")) {
        $("zoe-poem-file-label").textContent = `Publish failed: ${err.message}`;
      }
    }
  }

  // ── Lab: Generative Canvas2D (Strict RAF Pause) ──
  function initLabSceneData() {
    studio.stars = Array.from({ length: 140 }, () => ({
      x: (Math.random() - 0.5) * 2,
      y: (Math.random() - 0.5) * 2,
      z: Math.random(),
    }));
    const total = studio.lifeCols * studio.lifeRows;
    studio.lifeGrid = new Uint8Array(total);
    studio.lifeNext = new Uint8Array(total);
    for (let i = 0; i < total; i++) {
      studio.lifeGrid[i] = Math.random() < 0.24 ? 1 : 0;
    }
  }

  function stepLife() {
    const cols = studio.lifeCols;
    const rows = studio.lifeRows;
    const g = studio.lifeGrid;
    const n = studio.lifeNext;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        let count = 0;
        for (let dy = -1; dy <= 1; dy++) {
          for (let dx = -1; dx <= 1; dx++) {
            if (dx === 0 && dy === 0) continue;
            const nx = (x + dx + cols) % cols;
            const ny = (y + dy + rows) % rows;
            count += g[ny * cols + nx];
          }
        }
        const idx = y * cols + x;
        n[idx] = g[idx] ? (count === 2 || count === 3 ? 1 : 0) : (count === 3 ? 1 : 0);
      }
    }
    studio.lifeGrid.set(n);
  }

  function renderCanvasFrame(ts) {
    const canvas = $("zoe-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const w = canvas.width;
    const h = canvas.height;
    const t = ts * 0.001;

    studio.fpsFrames++;
    if (!studio.fpsLastTs) studio.fpsLastTs = ts;
    if (ts - studio.fpsLastTs >= 500) {
      const fps = Math.round((studio.fpsFrames * 1000) / (ts - studio.fpsLastTs));
      if ($("zoe-canvas-fps")) $("zoe-canvas-fps").textContent = `${fps} FPS`;
      studio.fpsLastTs = ts;
      studio.fpsFrames = 0;
    }

    if (studio.scene === "plasma") {
      const step = 4;
      for (let y = 0; y < h; y += step) {
        for (let x = 0; x < w; x += step) {
          const v = Math.sin(x * 0.032 + t * 2.0)
            + Math.sin(y * 0.045 - t * 1.6)
            + Math.sin((x + y) * 0.025 + t * 1.3)
            + Math.sin(Math.hypot(x - w * 0.5, y - h * 0.5) * 0.04 - t * 2.2);
          const r = Math.floor(120 + 115 * Math.sin(v * 0.9 + 1.2));
          const g = Math.floor(100 + 115 * Math.sin(v * 0.9 + 3.1));
          const b = Math.floor(165 + 90 * Math.cos(v * 0.9));
          ctx.fillStyle = `rgb(${r},${g},${b})`;
          ctx.fillRect(x, y, step, step);
        }
      }
    } else if (studio.scene === "torus") {
      ctx.fillStyle = "rgba(4, 7, 12, 0.25)";
      ctx.fillRect(0, 0, w, h);
      const R = 64;
      const r = 26;
      const ca = Math.cos(t * 0.9), sa = Math.sin(t * 0.9);
      const cb = Math.cos(t * 0.6), sb = Math.sin(t * 0.6);
      for (let u = 0; u < Math.PI * 2; u += 0.22) {
        for (let v = 0; v < Math.PI * 2; v += 0.45) {
          const x0 = (R + r * Math.cos(v)) * Math.cos(u);
          const y0 = (R + r * Math.cos(v)) * Math.sin(u);
          const z0 = r * Math.sin(v);
          const y1 = y0 * ca - z0 * sa;
          const z1 = y0 * sa + z0 * ca;
          const x2 = x0 * cb + z1 * sb;
          const z2 = -x0 * sb + z1 * cb + 170;
          const scale = 230 / Math.max(40, z2);
          const px = w / 2 + x2 * scale;
          const py = h / 2 + y1 * scale;
          const hue = Math.round(((u / (Math.PI * 2)) * 180 + t * 40) % 360);
          ctx.fillStyle = `hsl(${hue}, 88%, 65%)`;
          ctx.fillRect(px, py, 2.4, 2.4);
        }
      }
    } else if (studio.scene === "starfield") {
      ctx.fillStyle = "rgba(4, 7, 12, 0.35)";
      ctx.fillRect(0, 0, w, h);
      for (const s of studio.stars) {
        s.z -= 0.016;
        if (s.z <= 0.02) {
          s.x = (Math.random() - 0.5) * 2;
          s.y = (Math.random() - 0.5) * 2;
          s.z = 1;
        }
        const px = w / 2 + (s.x / s.z) * (w * 0.48);
        const py = h / 2 + (s.y / s.z) * (h * 0.48);
        const sz = Math.max(1, (1 - s.z) * 3.5);
        ctx.fillStyle = s.z < 0.35 ? "#67e8f9" : s.z < 0.7 ? "#c084fc" : "#94a3b8";
        ctx.fillRect(px, py, sz, sz);
      }
    } else if (studio.scene === "life") {
      if (ts - studio.lifeLastStep > 110) {
        stepLife();
        studio.lifeLastStep = ts;
      }
      ctx.fillStyle = "#04070c";
      ctx.fillRect(0, 0, w, h);
      const cw = w / studio.lifeCols;
      const ch = h / studio.lifeRows;
      for (let y = 0; y < studio.lifeRows; y++) {
        for (let x = 0; x < studio.lifeCols; x++) {
          if (studio.lifeGrid[y * studio.lifeCols + x]) {
            ctx.fillStyle = (x + y) % 2 === 0 ? "#34d399" : "#22d3ee";
            ctx.fillRect(x * cw + 1, y * ch + 1, Math.max(1, cw - 2), Math.max(1, ch - 2));
          }
        }
      }
    }
  }

  function getSymbiosisCanvasCap() {
    try {
      const cap = window.AzaSymbiosis?.getPlan?.()?.phone_to_app?.canvas_fps_cap;
      return typeof cap === "number" && Number.isFinite(cap) ? cap : 60;
    } catch (_) {
      return 60;
    }
  }

  function canvasLoop(ts) {
    if (!shouldRunCanvas()) {
      studio.rafId = null;
      return;
    }
    const cap = getSymbiosisCanvasCap();
    if (cap <= 0) {
      studio.rafId = null;
      if ($("zoe-canvas-fps")) $("zoe-canvas-fps").textContent = "PAUSED · ECO";
      return;
    }
    if (cap < 60) {
      const minInterval = 1000 / cap;
      if (!studio.lastCanvasFrameTs || (ts - studio.lastCanvasFrameTs) >= minInterval) {
        studio.lastCanvasFrameTs = ts;
        renderCanvasFrame(ts);
      }
    } else {
      studio.lastCanvasFrameTs = ts;
      renderCanvasFrame(ts);
    }
    studio.rafId = requestAnimationFrame(canvasLoop);
  }

  function shouldRunCanvas() {
    if (!studio.inZoeMode || studio.activeSubtab !== "lab" || document.hidden || studio.labPaused) {
      return false;
    }
    return getSymbiosisCanvasCap() > 0;
  }

  function syncLabLoops() {
    if (shouldRunCanvas()) {
      if (!studio.rafId) {
        studio.fpsLastTs = 0;
        studio.fpsFrames = 0;
        studio.lastCanvasFrameTs = 0;
        studio.rafId = requestAnimationFrame(canvasLoop);
      }
    } else {
      if (studio.rafId) {
        cancelAnimationFrame(studio.rafId);
        studio.rafId = null;
      }
      const cap = getSymbiosisCanvasCap();
      if ($("zoe-canvas-fps")) {
        if (!studio.inZoeMode || studio.activeSubtab !== "lab" || document.hidden) {
          $("zoe-canvas-fps").textContent = "PAUSED";
        } else if (cap <= 0) {
          $("zoe-canvas-fps").textContent = "PAUSED · ECO";
        }
      }
    }
    if ((!studio.inZoeMode || studio.activeSubtab !== "lab" || document.hidden) && studio.synthPlaying) {
      stopSynth();
    }
  }

  function paintLifeAt(ev) {
    if (studio.scene !== "life" || !studio.lifeGrid) return;
    const canvas = $("zoe-canvas");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const gx = Math.floor(((ev.clientX - rect.left) / rect.width) * studio.lifeCols);
    const gy = Math.floor(((ev.clientY - rect.top) / rect.height) * studio.lifeRows);
    if (gx >= 0 && gx < studio.lifeCols && gy >= 0 && gy < studio.lifeRows) {
      studio.lifeGrid[gy * studio.lifeCols + gx] = 1;
      renderCanvasFrame(performance.now());
    }
  }

  // ── WebAudio 8-Step Pocket Telemetry Synth ──
  function renderSynthSteps() {
    const host = $("zoe-synth-steps");
    if (!host) return;
    host.innerHTML = "";
    studio.steps.forEach((on, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `synth-step${on ? " on" : ""}${studio.synthPlaying && studio.synthStep === idx ? " playing" : ""}`;
      btn.innerHTML = `<span>${idx + 1}</span><span>${studio.scaleNames[idx]}</span>`;
      btn.addEventListener("click", () => {
        studio.steps[idx] = !studio.steps[idx];
        renderSynthSteps();
      });
      host.appendChild(btn);
    });
  }

  function triggerSynthNote(stepIdx) {
    if (!studio.audioCtx || !studio.steps[stepIdx]) return;
    const ctx = studio.audioCtx;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const filter = ctx.createBiquadFilter();
    const gain = ctx.createGain();

    let freq = studio.scaleHz[stepIdx];
    let cutoff = 1200;
    const modTel = $("zoe-synth-tel-mod")?.checked;
    const tel = studio.bridge?.getTelemetry ? studio.bridge.getTelemetry() : null;
    if (modTel && tel && tel.ram) {
      const ramPct = Number(tel.ram.pct || 40);
      cutoff = Math.max(300, Math.min(2600, 320 + ramPct * 22));
      const loadVal = parseFloat(String(tel.load || "0").split(/\s+/)[0]) || 0;
      osc.detune.setValueAtTime(Math.min(45, loadVal * 12), now);
    }

    osc.type = $("zoe-synth-wave")?.value || "triangle";
    osc.frequency.setValueAtTime(freq, now);
    filter.type = "lowpass";
    filter.frequency.setValueAtTime(cutoff, now);

    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(0.12, now + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.22);

    osc.connect(filter);
    filter.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.24);
  }

  function startSynth() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!studio.audioCtx) studio.audioCtx = new AudioCtx();
    if (studio.audioCtx.state === "suspended") studio.audioCtx.resume().catch(() => {});

    studio.synthPlaying = true;
    studio.synthStep = 0;
    if ($("zoe-synth-toggle")) $("zoe-synth-toggle").textContent = "■ Stop Synth";

    const schedule = () => {
      if (!studio.synthPlaying) return;
      triggerSynthNote(studio.synthStep);
      renderSynthSteps();
      studio.synthStep = (studio.synthStep + 1) % 8;
    };
    const bpm = Number($("zoe-synth-bpm")?.value || 112);
    const ms = Math.round((60 / bpm / 2) * 1000);
    schedule();
    studio.synthTimer = setInterval(schedule, ms);
  }

  function stopSynth() {
    studio.synthPlaying = false;
    if (studio.synthTimer) {
      clearInterval(studio.synthTimer);
      studio.synthTimer = null;
    }
    if (studio.audioCtx && studio.audioCtx.state === "running") {
      studio.audioCtx.suspend().catch(() => {});
    }
    if ($("zoe-synth-toggle")) $("zoe-synth-toggle").textContent = "▶ Start Synth";
    renderSynthSteps();
  }

  async function exportFrameToNote() {
    let summary = `[Lab Frame · ${studio.scene}]`;
    if (studio.scene === "life" && studio.lifeGrid) {
      const lines = [];
      for (let y = 0; y < 12; y++) {
        let row = "";
        for (let x = 0; x < 28; x++) {
          row += studio.lifeGrid[y * studio.lifeCols + x] ? "█" : "·";
        }
        lines.push(row);
      }
      summary = `Game of Life Snapshot:\n${lines.join("\n")}`;
    } else {
      const tel = studio.bridge?.getTelemetry ? studio.bridge.getTelemetry() : null;
      const ram = tel?.ram ? `${tel.ram.pct}% RAM / ${tel.ram.os_pss_mb}M PSS` : "live";
      summary = `Demoscene Frame (${studio.scene}) · ${ram}`;
    }
    try {
      await addNoteLocalOrRemote(summary, "art");
      const btn = $("zoe-lab-export-note");
      if (btn) {
        btn.textContent = "Exported ✓";
        setTimeout(() => { btn.textContent = "Export Frame to Note"; }, 1200);
      }
    } catch (_) {}
  }

  async function generateMachinePortrait() {
    const preview = $("zoe-portrait-preview");
    if (!preview) return;
    let tel = studio.bridge?.getTelemetry ? studio.bridge.getTelemetry() : null;
    if (!tel) {
      try { tel = await api("/api/telemetry"); } catch (_) { tel = {}; }
    }
    const ramPct = Math.round(tel.ram?.pct || 0);
    const pss = tel.ram?.os_pss_mb || 0;
    const diskPct = Math.round(tel.disk?.pct || 0);
    const zramRatio = tel.zram?.ratio || "0.0";
    const arch = esc(tel.arch || "aarch64");
    const kernel = esc((tel.kernel || "linux").slice(0, 26));
    const uptime = esc(tel.uptime || "--");
    const load = esc(tel.load || "--");
    const ramCirc = Math.round((ramPct / 100) * 251);
    const diskCirc = Math.round((diskPct / 100) * 251);

    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 220">
  <defs>
    <linearGradient id="mpbg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0b1220"/>
      <stop offset="100%" stop-color="#060911"/>
    </linearGradient>
    <linearGradient id="mpstroke" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#22d3ee"/>
      <stop offset="50%" stop-color="#c084fc"/>
      <stop offset="100%" stop-color="#34d399"/>
    </linearGradient>
  </defs>
  <rect width="460" height="220" rx="16" fill="url(#mpbg)" stroke="url(#mpstroke)" stroke-width="2"/>
  <text x="20" y="32" fill="#f5d0fe" font-family="monospace" font-size="14" font-weight="bold">CREATIVE INTELLIGENCE (ZOE) · MACHINE PORTRAIT</text>
  <text x="20" y="52" fill="#8ea0b8" font-family="monospace" font-size="11">${arch} · ${kernel} · up ${uptime}</text>
  <circle cx="80" cy="128" r="40" fill="none" stroke="#1e293b" stroke-width="10"/>
  <circle cx="80" cy="128" r="40" fill="none" stroke="#22d3ee" stroke-width="10" stroke-dasharray="${ramCirc} 251" transform="rotate(-90 80 128)"/>
  <text x="80" y="126" text-anchor="middle" fill="#e6edf7" font-family="monospace" font-size="14" font-weight="bold">${ramPct}%</text>
  <text x="80" y="142" text-anchor="middle" fill="#8ea0b8" font-family="monospace" font-size="10">RAM</text>
  <circle cx="185" cy="128" r="40" fill="none" stroke="#1e293b" stroke-width="10"/>
  <circle cx="185" cy="128" r="40" fill="none" stroke="#34d399" stroke-width="10" stroke-dasharray="${diskCirc} 251" transform="rotate(-90 185 128)"/>
  <text x="185" y="126" text-anchor="middle" fill="#e6edf7" font-family="monospace" font-size="14" font-weight="bold">${diskPct}%</text>
  <text x="185" y="142" text-anchor="middle" fill="#8ea0b8" font-family="monospace" font-size="10">DISK</text>
  <text x="255" y="102" fill="#c084fc" font-family="monospace" font-size="12">OS PSS : ${pss} MiB</text>
  <text x="255" y="124" fill="#67e8f9" font-family="monospace" font-size="12">ZRAM   : ${esc(zramRatio)}x</text>
  <text x="255" y="146" fill="#6ee7b7" font-family="monospace" font-size="12">LOAD   : ${load}</text>
  <text x="255" y="176" fill="#8ea0b8" font-family="monospace" font-size="10">Lean · Creative · Alive</text>
</svg>`;

    preview.hidden = false;
    preview.innerHTML = svg + `<div class="lab-btn-row" style="justify-content:center;"><a class="pill-btn primary" download="zoe-machine-portrait.svg" href="data:image/svg+xml;utf8,${encodeURIComponent(svg)}">Download SVG</a></div>`;
  }

  function runNativeDemoBench() {
    const out = $("zoe-lab-bench-out");
    if (!out) return;
    out.hidden = false;
    if (isLocalOffline()) {
      out.textContent = "Standalone Zoe (Offline) — Tap ⚡ Connect VM to benchmark native C nextos-demo on the Linux VM.\n";
      return;
    }
    out.textContent = "Connecting to /ws/ablate for native C nextos-demo benchmark…\n";
    if (studio.benchWs && studio.benchWs.readyState <= 1) {
      try { studio.benchWs.close(); } catch (_) {}
    }
    const ws = new WebSocket(wsUrl("/ws/ablate"));
    studio.benchWs = ws;
    const sceneMap = { plasma: 2, torus: 1, starfield: 3, life: 4 };
    const sceneNum = sceneMap[studio.scene] || 1;
    ws.onopen = () => {
      ws.send(JSON.stringify({ action: "demo_bench", scene: sceneNum, frames: 60 }));
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "start") {
          out.textContent = `▶ ${msg.label || "nextos-demo --bench"}\n`;
        } else if (msg.type === "line") {
          out.textContent += `${msg.text}\n`;
          out.scrollTop = out.scrollHeight;
        } else if (msg.type === "done") {
          out.textContent += `[Finished · exit ${msg.code}]\n`;
          ws.close();
        }
      } catch (_) {}
    };
    ws.onerror = () => {
      out.textContent += "Benchmark WebSocket error.\n";
    };
  }

  // ── Bounded Creative Breadth A_τ(p) Explorer ──
  const DEMO_BREADTH_SEED = "Write a nocturnal poem or pocket-Linux spark about zram compression, silicon, and live signal";
  const KLOSTER_PHI_KERNELS = ["shannon", "gini", "sqrt", "sharp"];

  function normalizeKlosterPhi(phiName) {
    const val = String(phiName || "shannon").trim().toLowerCase();
    return KLOSTER_PHI_KERNELS.includes(val) ? val : "shannon";
  }

  function klosterPhiEval(u, phiName) {
    if (u <= 0) return 0;
    if (phiName === "shannon") return -u * Math.log2(u);
    if (phiName === "gini") return u * (1 - u);
    if (phiName === "sqrt") return Math.sqrt(u) - u;
    if (phiName === "sharp") return u * (1 - u * u);
    return -u * Math.log2(u);
  }

  function evalKlosterKernelSum(probs, phiName) {
    if (!probs.length || !probs.some((p) => p > 0)) return 0;
    let total = 0;
    const phi0 = klosterPhiEval(0, phiName);
    for (const p of probs) {
      total += klosterPhiEval(p, phiName) - phi0;
    }
    return total <= 0 ? 0 : total;
  }

  function computeKlosterClient(candidates, tau, phiName) {
    const phiVal = normalizeKlosterPhi(phiName ?? studio.breadthPhi);
    const rawTau = Number(tau ?? studio.breadthTau ?? 0.15);
    const tauVal = Number.isFinite(rawTau) && rawTau > 0 && rawTau < 1 ? rawTau : 0.15;

    const list = Array.isArray(candidates) ? candidates : [];
    const rawWeights = list.map((c) => {
      const w = Number(c && (c.weight ?? c.p ?? 0));
      return Number.isFinite(w) && w > 0 ? w : 0;
    });
    const sumW = rawWeights.reduce((acc, w) => acc + w, 0);
    const normProbs = sumW > 0 ? rawWeights.map((w) => w / sumW) : rawWeights.map(() => 0);

    const n = normProbs.length;
    const hasSignal = normProbs.some((p) => p > 0);
    const aTau = hasSignal ? normProbs.filter((p) => p > tauVal).length : 0;
    const klosterVal = evalKlosterKernelSum(normProbs, phiVal);
    const kMax = n > 1 && hasSignal ? n * klosterPhiEval(1 / n, phiVal) : 0;
    const klosterNorm = kMax > 0 ? Math.max(0, Math.min(1, klosterVal / kMax)) : 0;
    const sharpness = hasSignal ? 1 - klosterNorm : 0;

    let decision;
    if (!hasSignal || aTau === 0 || (aTau === 1 && klosterNorm > 0.72) || (aTau >= 5 && klosterNorm >= 0.995)) {
      decision = "recalibrate";
    } else if ((aTau === 1 && klosterNorm <= 0.72) || (aTau >= 2 && klosterNorm <= 0.55)) {
      decision = "act";
    } else {
      decision = "explore";
    }

    let readinessPct = 0.0;
    if (hasSignal) {
      if (aTau === 0) readinessPct = Math.round(100.0 * 0.30 * sharpness * 10) / 10;
      else if (aTau === 1) readinessPct = Math.round(100.0 * (0.25 + 0.75 * sharpness) * 10) / 10;
      else readinessPct = Math.round(100.0 * (0.10 + 0.80 * sharpness) * 10) / 10;
    }

    const normPct = Math.round(klosterNorm * 100);
    let rationale;
    if (!hasSignal) {
      rationale = "No probability mass yet — run Diverge & Score or Load Demo to measure 𝒦_φ(p) and Autonomy readiness.";
    } else if (decision === "recalibrate") {
      if (aTau === 0) {
        rationale = `A_τ=${aTau} at τ=${tauVal.toFixed(2)} — no option clears threshold; lower τ or widen divergence.`;
      } else if (aTau === 1) {
        rationale = `A_τ=${aTau} yet 𝒦_${phiVal} remains diffuse (${normPct}% of max) — recalibrate before acting.`;
      } else {
        rationale = `A_τ=${aTau} near uniform dispersion (${normPct}% of max) — sharpen priors or raise τ.`;
      }
    } else if (decision === "act") {
      rationale = `A_τ=${aTau} with sharp 𝒦_${phiVal} concentration (${normPct}% of max) — belief is crisp enough to act.`;
    } else {
      rationale = `A_τ=${aTau} open options with balanced 𝒦_${phiVal} (${normPct}% of max) — room to explore & synthesize.`;
    }

    return {
      phi: phiVal,
      value: klosterVal,
      layer_cake_value: klosterVal,
      residual: 0,
      kernels: {
        shannon: evalKlosterKernelSum(normProbs, "shannon"),
        gini: evalKlosterKernelSum(normProbs, "gini"),
        sqrt: evalKlosterKernelSum(normProbs, "sqrt"),
        sharp: evalKlosterKernelSum(normProbs, "sharp"),
      },
      autonomy: {
        kloster_value: Number(klosterVal.toFixed(6)),
        kloster_normalized: Number(klosterNorm.toFixed(6)),
        phi_kernel: phiVal,
        decision,
        readiness_pct: readinessPct,
        rationale,
        a_tau: aTau,
        tau: tauVal,
      },
    };
  }

  function renderKloster(klosterObj) {
    const obj = klosterObj || computeKlosterClient(studio.breadthCandidates, studio.breadthTau, studio.breadthPhi);
    const autonomy = obj.autonomy || {};
    const activePhi = normalizeKlosterPhi(autonomy.phi_kernel || obj.phi || studio.breadthPhi);
    studio.breadthPhi = activePhi;

    const phiGroup = $("zoe-kloster-phi");
    if (phiGroup) {
      phiGroup.querySelectorAll("[data-phi]").forEach((btn) => {
        const isActive = btn.dataset.phi === activePhi;
        btn.classList.toggle("active", isActive);
        btn.setAttribute("aria-pressed", isActive ? "true" : "false");
      });
    }

    const kVal = Number(autonomy.kloster_value ?? obj.value ?? 0);
    const kNormPct = Math.round(Number(autonomy.kloster_normalized ?? 0) * 100);
    const readyVal = Number(autonomy.readiness_pct ?? 0);
    const readyText = Number.isInteger(readyVal) ? String(readyVal) : readyVal.toFixed(1).replace(/\.0$/, "");
    const unit = activePhi === "shannon" ? "b" : "";

    const valEl = $("zoe-kloster-value");
    if (valEl) {
      valEl.innerHTML = `<span class="kloster-metric"><strong>𝒦<sub>${esc(activePhi)}</sub></strong> = ${kVal.toFixed(3)}${unit}</span>`
        + `<span class="kloster-sep">·</span>`
        + `<span class="kloster-metric"><strong>${kNormPct}%</strong> of max</span>`
        + `<span class="kloster-sep">·</span>`
        + `<span class="kloster-metric kloster-ready">Readiness <strong>${esc(readyText)}%</strong></span>`;
    }

    const pillEl = $("zoe-autonomy-pill");
    if (pillEl) {
      const dec = ["act", "explore", "recalibrate"].includes(autonomy.decision)
        ? autonomy.decision
        : "recalibrate";
      const labelMap = {
        act: "ACT · Sharp",
        explore: "EXPLORE · Open",
        recalibrate: "RECALIBRATE · Diffuse",
      };
      pillEl.className = `autonomy-pill ${dec}`;
      pillEl.textContent = labelMap[dec];
    }

    const ratEl = $("zoe-autonomy-rationale");
    if (ratEl) {
      ratEl.textContent = autonomy.rationale || "Adjust τ or switch φ to evaluate room to choose vs belief sharpness.";
    }
  }

  function extractShellCommand(text) {
    const raw = String(text || "");
    const fenced = extractCodeCommands(raw);
    if (fenced.length) {
      const firstLine = fenced[0].split("\n").map((l) => l.trim()).find((l) => l && !l.startsWith("#"));
      if (firstLine) return firstLine.replace(/^\$\s+/, "");
    }
    for (const line of raw.split("\n")) {
      const trimmed = line.trim();
      if (trimmed.startsWith("$ ") && trimmed.length > 3) {
        return trimmed.slice(2).trim();
      }
    }
    const inlineRe = /`([^`\n]{3,140})`/g;
    let m;
    const cmdPrefix = /^(?:nextos|python3|agy|cat|free|zramctl|systemctl|uname|ps|ss|top|ls|cc|gcc|awk|grep)\b/;
    while ((m = inlineRe.exec(raw)) !== null) {
      const cand = m[1].trim();
      if (cmdPrefix.test(cand)) return cand;
    }
    return null;
  }

  function formatLeapLabel(leap, zone) {
    const n = Number(leap || 0);
    if (zone === "sweet_spot_turn") return `N400 L${n} · Poetic Turn`;
    if (zone === "far_leap") return `N400 L${n} · Far Leap`;
    return `N400 L${n} · Cliché Rail`;
  }

  function setBreadthBusy(busy, statusText = "") {
    studio.zoeBreadthBusy = busy;
    const runBtn = $("zoe-breadth-run");
    const stopBtn = $("zoe-breadth-stop");
    const statusEl = $("zoe-breadth-status");
    if (runBtn) {
      runBtn.disabled = busy;
      runBtn.textContent = busy ? "Diverging…" : "◈ Diverge & Score";
    }
    if (stopBtn) {
      stopBtn.hidden = !busy;
    }
    if (statusEl) {
      statusEl.hidden = !statusText;
      statusEl.textContent = statusText;
    }
  }

  function ensureBreadthWs() {
    return new Promise((resolve, reject) => {
      if (studio.zoeBreadthWs && studio.zoeBreadthWs.readyState === WebSocket.OPEN) {
        resolve(studio.zoeBreadthWs);
        return;
      }
      if (studio.zoeBreadthWs) {
        try { studio.zoeBreadthWs.close(); } catch (_) {}
      }
      const ws = new WebSocket(wsUrl("/ws/zoe"));
      studio.zoeBreadthWs = ws;
      const timer = setTimeout(() => {
        try { ws.close(); } catch (_) {}
        reject(new Error("Breadth WS timeout"));
      }, 2500);

      ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve(ws);
      }, { once: true });

      ws.addEventListener("error", () => {
        clearTimeout(timer);
        reject(new Error("Breadth WS error"));
      }, { once: true });
    });
  }

  function renderBreadthSvg(crossover, tau) {
    const svg = $("zoe-breadth-svg");
    if (!svg) return;

    const grid = Array.isArray(crossover?.tau_grid) && crossover.tau_grid.length
      ? crossover.tau_grid
      : [0.02, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50];
    const before = Array.isArray(crossover?.before_curve) && crossover.before_curve.length === grid.length
      ? crossover.before_curve
      : grid.map(() => 0);
    const after = Array.isArray(crossover?.after_curve) && crossover.after_curve.length === grid.length
      ? crossover.after_curve
      : grid.map(() => 0);

    const x0 = 34;
    const y0 = 16;
    const plotW = 370;
    const plotH = 128;
    const y1 = y0 + plotH;
    const tauMin = Math.min(...grid, 0.02);
    const tauMax = Math.max(...grid, 0.50);
    const tauSpan = Math.max(0.01, tauMax - tauMin);
    const yMax = Math.max(2, ...before, ...after);

    const tauToX = (t) => x0 + ((Math.max(tauMin, Math.min(tauMax, t)) - tauMin) / tauSpan) * plotW;
    const valToY = (v) => y1 - (Math.max(0, Math.min(yMax, v)) / yMax) * plotH;

    const beforePts = grid.map((t, i) => `${tauToX(t).toFixed(1)},${valToY(before[i]).toFixed(1)}`).join(" ");
    const afterPts = grid.map((t, i) => `${tauToX(t).toFixed(1)},${valToY(after[i]).toFixed(1)}`).join(" ");

    const ticks = [
      { t: 0.05, label: "Low 0.05" },
      { t: 0.25, label: "Mid 0.25" },
      { t: 0.50, label: "High 0.50" },
    ];
    const tickSvg = ticks.map((tk) => {
      const tx = tauToX(tk.t).toFixed(1);
      return `<line x1="${tx}" y1="${y0}" x2="${tx}" y2="${y1}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="2 3"/>
        <text x="${tx}" y="${y1 + 12}" text-anchor="middle" fill="#8ea0b8" font-family="monospace" font-size="9">${tk.label}</text>`;
    }).join("");

    const midY = Math.round(yMax / 2);
    const yGridVals = [0, midY, yMax];
    const yGridSvg = yGridVals.map((yv) => {
      const py = valToY(yv).toFixed(1);
      return `<line x1="${x0}" y1="${py}" x2="${x0 + plotW}" y2="${py}" stroke="rgba(148,163,184,0.14)"/>
        <text x="${x0 - 5}" y="${Number(py) + 3}" text-anchor="end" fill="#8ea0b8" font-family="monospace" font-size="9">${yv}</text>`;
    }).join("");

    let haloSvg = "";
    const crossTau = crossover?.crossover_tau;
    if (crossTau !== null && crossTau !== undefined && Number.isFinite(Number(crossTau))) {
      const ct = Number(crossTau);
      let bestIdx = 0;
      let bestDist = Infinity;
      grid.forEach((g, idx) => {
        const d = Math.abs(g - ct);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = idx;
        }
      });
      const cx = tauToX(ct);
      const cy = valToY(after[bestIdx] ?? 0);
      const lblAnchor = cx > x0 + plotW - 75 ? "end" : "start";
      const lblDx = lblAnchor === "end" ? -10 : 10;
      haloSvg = `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="9" fill="rgba(34,211,238,0.22)" stroke="#22d3ee" stroke-width="1"/>
        <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.6" fill="#67e8f9"/>
        <text x="${(cx + lblDx).toFixed(1)}" y="${Math.max(y0 + 10, cy - 8).toFixed(1)}" text-anchor="${lblAnchor}" fill="#67e8f9" font-family="monospace" font-size="9.5" font-weight="bold">Focus τ=${ct.toFixed(2)}</text>`;
    }

    const curX = tauToX(Number(tau || 0.15));
    const curAnchor = curX > x0 + plotW - 55 ? "end" : "start";
    const curDx = curAnchor === "end" ? -4 : 4;
    const cursorSvg = `<line x1="${curX.toFixed(1)}" y1="${y0 - 2}" x2="${curX.toFixed(1)}" y2="${y1}" stroke="#c084fc" stroke-width="1.8" stroke-dasharray="3 3"/>
      <text x="${(curX + curDx).toFixed(1)}" y="${y0 + 8}" text-anchor="${curAnchor}" fill="#e9d5ff" font-family="monospace" font-size="9.5" font-weight="bold">τ=${Number(tau || 0.15).toFixed(2)}</text>`;

    svg.innerHTML = `<rect width="420" height="185" rx="8" fill="#05080d"/>
      ${yGridSvg}
      ${tickSvg}
      <polyline fill="none" stroke="#fbbf24" stroke-width="2" stroke-dasharray="5 4" points="${beforePts}"/>
      <polyline fill="none" stroke="#22d3ee" stroke-width="2.4" points="${afterPts}"/>
      ${haloSvg}
      ${cursorSvg}
      <line x1="36" y1="172" x2="54" y2="172" stroke="#fbbf24" stroke-width="2" stroke-dasharray="4 3"/>
      <text x="58" y="175" fill="#fde68a" font-family="monospace" font-size="9">Before (Open)</text>
      <line x1="154" y1="172" x2="172" y2="172" stroke="#22d3ee" stroke-width="2.4"/>
      <text x="176" y="175" fill="#67e8f9" font-family="monospace" font-size="9">After (Fast-Map)</text>
      <circle cx="294" cy="172" r="3.2" fill="#c084fc"/>
      <text x="301" y="175" fill="#e9d5ff" font-family="monospace" font-size="9">Live τ Cursor</text>`;
  }

  function renderBreadthBars(candidates, tau) {
    const host = $("zoe-breadth-bars");
    if (!host) return;
    if (!candidates || !candidates.length) {
      host.innerHTML = `<div class="muted-mono">No candidate distribution yet.</div>`;
      return;
    }
    const maxP = Math.max(0.52, ...candidates.map((c) => Number(c.p || 0) * 1.12));
    const tauPct = Math.max(0, Math.min(100, (Number(tau || 0.15) / maxP) * 100));

    host.innerHTML = candidates.map((c, idx) => {
      const p = Number(c.p || 0);
      const survived = typeof c.survived === "boolean" ? c.survived : p > tau;
      const wPct = Math.max(2, Math.min(100, (p / maxP) * 100));
      const label = esc(c.angle || c.title || c.id || `cand-${idx + 1}`);
      const leap = Number(c.poetic_leap || 0);
      const zone = esc(c.leap_zone || "cliche_rail");
      return `<div class="breadth-bar-row">
        <span class="breadth-bar-label" title="${label}">${label}</span>
        <div class="breadth-bar-track">
          <div class="breadth-bar-fill ${survived ? "surviving" : "pruned"}" style="width:${wPct.toFixed(1)}%"></div>
          <div class="breadth-tau-line" style="left:${tauPct.toFixed(2)}%" title="τ=${Number(tau).toFixed(2)}"></div>
        </div>
        <span class="breadth-bar-meta">
          <span>${(p * 100).toFixed(1)}%</span>
          <span class="leap-badge ${zone}">L${leap}</span>
        </span>
      </div>`;
    }).join("");
  }

  function renderBreadthSynthesis(synth) {
    const box = $("zoe-breadth-synth-box");
    if (!box) return;
    if (!synth || !synth.text) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    box.hidden = false;
    box.innerHTML = "";

    const head = document.createElement("div");
    head.className = "card-head";
    head.innerHTML = `<span class="card-title">${esc(synth.title || "Synthesized Survivors")}</span>
      <span class="chip ok">${esc(synth.source || "local")} · A_τ=${Number(synth.a_tau || 0)}</span>`;
    box.appendChild(head);

    const body = document.createElement("div");
    body.className = "breadth-synth-text";
    body.innerHTML = formatRichText(synth.text || "");
    box.appendChild(body);

    const actions = document.createElement("div");
    actions.className = "msg-actions";

    const pinBtn = document.createElement("button");
    pinBtn.type = "button";
    pinBtn.className = "msg-act-btn";
    pinBtn.textContent = "Pin to Notes";
    pinBtn.addEventListener("click", async () => {
      try {
        await addNoteLocalOrRemote(`${synth.title || "Synthesis"}\n${synth.text || ""}`.slice(0, 600), "spark");
        pinBtn.textContent = "Pinned ✓";
      } catch (_) {}
    });
    actions.appendChild(pinBtn);

    const atelierBtn = document.createElement("button");
    atelierBtn.type = "button";
    atelierBtn.className = "msg-act-btn";
    atelierBtn.textContent = "Send to Atelier";
    atelierBtn.addEventListener("click", () => {
      if ($("zoe-poem-title")) $("zoe-poem-title").value = (synth.title || "Synthesized Draft").slice(0, 64);
      if ($("zoe-poem-body")) $("zoe-poem-body").value = String(synth.text || "").trim();
      studio.activePoemFile = null;
      if ($("zoe-poem-file-label")) $("zoe-poem-file-label").textContent = "Synthesized from A_τ";
      renderPoemMeter();
      setSubtab("atelier");
    });
    actions.appendChild(atelierBtn);

    const chatBtn = document.createElement("button");
    chatBtn.type = "button";
    chatBtn.className = "msg-act-btn";
    chatBtn.textContent = "Continue in Chat";
    chatBtn.addEventListener("click", () => {
      setSubtab("chat");
      const inp = $("zoe-input");
      if (inp) {
        inp.value = `Expand on this synthesized A_τ draft:\n${String(synth.text || "").trim()}`;
        inp.focus();
      }
    });
    actions.appendChild(chatBtn);

    box.appendChild(actions);
  }

  function renderBreadthList(candidates, tau) {
    const list = $("zoe-breadth-list");
    if (!list) return;
    if (!candidates || !candidates.length) {
      list.innerHTML = `<div class="card muted-mono">Run Diverge &amp; Score or Load Demo to inspect surviving and pruned branches.</div>`;
      return;
    }
    list.innerHTML = "";
    for (const c of candidates) {
      const p = Number(c.p || 0);
      const survived = typeof c.survived === "boolean" ? c.survived : p > tau;
      const card = document.createElement("div");
      card.className = `breadth-card ${survived ? "surviving" : "pruned"}`;

      const head = document.createElement("div");
      head.className = "breadth-card-head";

      const title = document.createElement("div");
      title.className = "breadth-card-title";
      title.textContent = c.title || c.angle || c.id || "Branch";
      head.appendChild(title);

      const meta = document.createElement("div");
      meta.className = "breadth-card-meta";
      const zone = c.leap_zone || "cliche_rail";
      meta.innerHTML = `<span class="chip ${survived ? "ok" : "hole"}">${survived ? "SURVIVING" : "PRUNED"}</span>
        <span class="leap-badge ${esc(zone)}">${esc(formatLeapLabel(c.poetic_leap, zone))}</span>
        <span>p=${(p * 100).toFixed(1)}%</span>
        <span>q=${Number(c.quality ?? 0).toFixed(2)}</span>
        <span>d=${Number(c.distinctness ?? 0).toFixed(2)}</span>`;
      head.appendChild(meta);
      card.appendChild(head);

      const body = document.createElement("div");
      body.className = "breadth-card-body";
      body.innerHTML = formatRichText(c.text || "");
      card.appendChild(body);

      const actions = document.createElement("div");
      actions.className = "msg-actions";
      const shellCmd = extractShellCommand(c.text || "");

      const pinBtn = document.createElement("button");
      pinBtn.type = "button";
      pinBtn.className = "msg-act-btn";
      pinBtn.textContent = "Pin to Notes";
      pinBtn.addEventListener("click", async () => {
        try {
          const noteText = shellCmd && String(c.text || "").length > 500
            ? shellCmd
            : `[${c.angle || "branch"}] ${c.title || ""}\n${c.text || ""}`.trim().slice(0, 600);
          await addNoteLocalOrRemote(noteText, shellCmd ? "cmd" : "spark");
          pinBtn.textContent = "Pinned ✓";
        } catch (_) {}
      });
      actions.appendChild(pinBtn);

      const atelierBtn = document.createElement("button");
      atelierBtn.type = "button";
      atelierBtn.className = "msg-act-btn";
      atelierBtn.textContent = "Send to Atelier";
      atelierBtn.addEventListener("click", () => {
        if ($("zoe-poem-title")) $("zoe-poem-title").value = (c.title || c.angle || "Zoe Branch").slice(0, 64);
        if ($("zoe-poem-body")) $("zoe-poem-body").value = String(c.text || "").trim();
        studio.activePoemFile = null;
        if ($("zoe-poem-file-label")) $("zoe-poem-file-label").textContent = `Branch (${c.angle || "A_τ"})`;
        renderPoemMeter();
        setSubtab("atelier");
      });
      actions.appendChild(atelierBtn);

      if (shellCmd && studio.bridge && studio.bridge.sendPtyInput) {
        const runBtn = document.createElement("button");
        runBtn.type = "button";
        runBtn.className = "msg-act-btn cmd";
        runBtn.textContent = "▶ Run in Shell";
        runBtn.addEventListener("click", () => {
          studio.bridge.setMode("terminal", false);
          studio.bridge.sendPtyInput(shellCmd + "\r");
        });
        actions.appendChild(runBtn);
      }

      const chatBtn = document.createElement("button");
      chatBtn.type = "button";
      chatBtn.className = "msg-act-btn";
      chatBtn.textContent = "Continue in Chat";
      chatBtn.addEventListener("click", () => {
        setSubtab("chat");
        const inp = $("zoe-input");
        if (inp) {
          inp.value = `Expand on this branch (${c.angle || c.title || "draft"}):\n${String(c.text || "").trim()}`;
          inp.focus();
        }
      });
      actions.appendChild(chatBtn);

      card.appendChild(actions);
      list.appendChild(card);
    }
  }

  function renderBreadth(data) {
    if (!data) return;
    studio.breadthData = data;
    const metrics = data.metrics || {};
    const tau = Number(metrics.tau ?? studio.breadthTau ?? 0.15);
    studio.breadthTau = tau;
    const candidates = Array.isArray(data.candidates) ? data.candidates : [];
    const survivors = Array.isArray(data.survivors)
      ? data.survivors
      : candidates.filter((c) => Number(c.p || 0) > tau);

    if ($("zoe-breadth-tau")) $("zoe-breadth-tau").value = tau.toFixed(2);
    if ($("zoe-breadth-tau-val")) $("zoe-breadth-tau-val").textContent = tau.toFixed(2);

    const regimeEl = $("zoe-breadth-regime");
    if (regimeEl) {
      const regimeKey = metrics.regime || "noise_floor_zero";
      regimeEl.className = `breadth-regime-badge ${regimeKey}`;
      const label = metrics.regime_label || "Noise Floor";
      const poetic = metrics.poetic_label ? ` · ${metrics.poetic_label}` : "";
      regimeEl.textContent = `${label}${poetic}`;
    }

    const readoutEl = $("zoe-breadth-readout");
    if (readoutEl) {
      const aTau = Number(metrics.a_tau ?? survivors.length);
      const ceil = Number(metrics.theoretical_ceiling ?? 0);
      const effPct = (Number(metrics.breadth_efficiency ?? 0) * 100).toFixed(0);
      const hSh = Number(metrics.shannon_entropy ?? 0).toFixed(3);
      const hLc = Number(metrics.layer_cake_entropy ?? hSh).toFixed(3);
      const perp = Number(metrics.perplexity ?? 0).toFixed(2);
      const hNorm = Number(metrics.normalized_entropy ?? 0).toFixed(2);
      const src = esc(data.source || "local") + (data.fallback_used ? " (fallback)" : "");
      const dedup = Number(data.dedup_removed ?? 0);
      readoutEl.innerHTML = `<div class="breadth-stat"><div class="breadth-stat-label">A_τ / ⌊1/τ⌋</div><div class="breadth-stat-val">${aTau} / ${ceil} (${effPct}%)</div></div>
        <div class="breadth-stat"><div class="breadth-stat-label">H(p) · Layer-Cake</div><div class="breadth-stat-val">${hSh}b / ${hLc}b</div></div>
        <div class="breadth-stat"><div class="breadth-stat-label">Perplexity · Evenness</div><div class="breadth-stat-val">${perp} · ${hNorm}</div></div>
        <div class="breadth-stat"><div class="breadth-stat-label">Source · Dedup</div><div class="breadth-stat-val">${src} · -${dedup}</div></div>`;
    }

    if ($("zoe-breadth-synth")) {
      $("zoe-breadth-synth").disabled = survivors.length === 0;
    }

    renderBreadthSvg(data.crossover || null, tau);
    renderBreadthBars(candidates, tau);
    renderBreadthList(candidates, tau);
    const klosterObj = data.kloster || computeKlosterClient(candidates, tau, studio.breadthPhi);
    renderKloster(klosterObj);
    if (data.synthesis !== undefined) {
      studio.breadthSynthesis = data.synthesis;
      renderBreadthSynthesis(studio.breadthSynthesis);
    }
  }

  const LOCAL_BREADTH_STOPWORDS = new Set([
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "it", "with", "as", "by", "at",
  ]);
  const LOCAL_TAU_GRID = [0.02, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50];
  const LOCAL_LENS_ANGLES = {
    companion: [
      { id: "quick-action", label: "Quick Action", cue: "immediate high-leverage step" },
      { id: "deep-refactor", label: "Deep Refactor", cue: "clean structural redesign" },
      { id: "diagnostic-probe", label: "Diagnostic Probe", cue: "empirical verification check" },
      { id: "creative-twist", label: "Creative Twist", cue: "lateral reframing turning constraint into delight" },
      { id: "minimal-patch", label: "Minimal Patch", cue: "smallest reversible diff" },
      { id: "architecture-lens", label: "Architecture Lens", cue: "decoupled module interfaces" },
      { id: "mobile-ux", label: "Mobile UX", cue: "thumb-friendly 360px layout" },
      { id: "memory-diet", label: "Memory Diet", cue: "lean zero-dependency discipline" },
    ],
    poet: [
      { id: "haiku-cadence", label: "Haiku Cadence", cue: "compressed 5-7-5 breath catching silicon stillness" },
      { id: "free-verse", label: "Free Verse", cue: "syncopated line breaks echoing packet jitter" },
      { id: "telemetry-elegy", label: "Telemetry Elegy", cue: "lyrical meditation woven from zram and signal" },
      { id: "concrete-minimal", label: "Concrete Minimal", cue: "spare typographic stanzas carved like prompts" },
      { id: "spoken-rhythm", label: "Spoken Rhythm", cue: "percussive alliteration built to be read aloud" },
      { id: "sonnet-fragment", label: "Sonnet Fragment", cue: "measured iambic turn on an unexpected N400 leap" },
      { id: "zen-couplet", label: "Zen Couplet", cue: "two antithetical lines balancing stillness and voltage" },
      { id: "nocturne-imagery", label: "Nocturne Imagery", cue: "indigo pocket glow and quiet reflections" },
    ],
    alchemist: [
      { id: "cgroup-cage", label: "Cgroup Cage", cue: "bounded MemoryMax and CPUQuota containment" },
      { id: "zram-tuning", label: "ZRAM Tuning", cue: "lz4/zstd swap compression ratio equilibrium" },
      { id: "proc-telemetry", label: "Proc Telemetry", cue: "zero-overhead /proc signal distillation" },
      { id: "bbr-network", label: "BBR Network", cue: "congestion pacing and low-jitter frames" },
      { id: "oom-resilience", label: "OOM Resilience", cue: "pressure-stall safeguards keeping shells responsive" },
      { id: "zero-copy-io", label: "Zero-Copy I/O", cue: "pre-compressed ETag static caching" },
      { id: "thermal-pacing", label: "Thermal Pacing", cue: "staggered bursts for cool ARM64 cores" },
      { id: "entropy-distill", label: "Entropy Distill", cue: "Shannon H(p) vs Layer-Cake recovery" },
    ],
    demoscene: [
      { id: "plasma-shader", label: "Plasma Shader", cue: "sine-wave interference palette cycling at 60 FPS" },
      { id: "torus-projection", label: "Torus Projection", cue: "rotating 3D donut with z-buffer luminance" },
      { id: "lfsr-starfield", label: "LFSR Starfield", cue: "16-bit Galois LFSR parallax star tunnel" },
      { id: "conway-ca", label: "Conway CA", cue: "bitwise cellular automaton packed into rows" },
      { id: "fixed-point-arm64", label: "Fixed-Point ARM64", cue: "16.16 integer trigonometry LUT" },
      { id: "audio-fm-synth", label: "Audio FM Synth", cue: "phase-modulation chiptune bytebeat loop" },
      { id: "ascii-raymarch", label: "ASCII Raymarch", cue: "signed distance sphere-tracing in glyphs" },
      { id: "metaballs-2d", label: "Metaballs 2D", cue: "inverse-distance wells thresholded above tau" },
    ],
    storyteller: [
      { id: "micro-fiction", label: "Micro-Fiction", cue: "three-beat pocket vignette with closing revelation" },
      { id: "dialogue-spark", label: "Dialogue Spark", cue: "two voices debating over a blinking cursor" },
      { id: "field-log", label: "Field Log", cue: "expedition dispatch from an off-grid pocket node" },
      { id: "fork-in-kernel", label: "Fork in Kernel", cue: "fable about a child process remembering its parent" },
      { id: "midnight-commit", label: "Midnight Commit", cue: "mystery inside a forgotten git diff and poem margin" },
      { id: "solarpunk-pocket", label: "Solarpunk Pocket", cue: "sun-charged mesh relaying verse across rooftops" },
      { id: "clockwork-parable", label: "Clockwork Parable", cue: "cartographer pruning maps at threshold tau" },
      { id: "cartography-myth", label: "Cartography Myth", cue: "mapmakers discovering an archipelago of paths" },
    ],
  };

  function localBreadthTokenize(text) {
    return String(text || "").toLowerCase().replace(/```[a-z0-9_-]*\n?|```/gi, " ").match(/[a-z0-9']+/g) || [];
  }

  function localBreadthSimilarity(a, b) {
    const ta = localBreadthTokenize(a);
    const tb = localBreadthTokenize(b);
    if (!ta.length && !tb.length) return 1;
    if (!ta.length || !tb.length) return 0;
    const na = ta.join(" ");
    const nb = tb.join(" ");
    if (na === nb) return 1;
    const ca = new Set(ta.filter((w) => !LOCAL_BREADTH_STOPWORDS.has(w)));
    const cb = new Set(tb.filter((w) => !LOCAL_BREADTH_STOPWORDS.has(w)));
    const sa = ca.size ? ca : new Set(ta);
    const sb = cb.size ? cb : new Set(tb);
    let interW = 0;
    sa.forEach((w) => { if (sb.has(w)) interW++; });
    const jWord = interW / Math.max(1, sa.size + sb.size - interW);
    const tri = (s) => {
      const out = new Set();
      if (s.length < 3) { out.add(s); return out; }
      for (let i = 0; i <= s.length - 3; i++) out.add(s.slice(i, i + 3));
      return out;
    };
    const triA = tri(na);
    const triB = tri(nb);
    let interT = 0;
    triA.forEach((t) => { if (triB.has(t)) interT++; });
    const jTri = interT / Math.max(1, triA.size + triB.size - interT);
    return Math.max(0, Math.min(1, 0.6 * jWord + 0.4 * jTri));
  }

  function localSeedSubject(prompt) {
    const words = localBreadthTokenize(prompt).filter((w) => !LOCAL_BREADTH_STOPWORDS.has(w));
    return words.length ? words.slice(0, 5).join(" ") : (String(prompt || "").trim().slice(0, 48) || "pocket linux");
  }

  function localHashStr(s) {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function localLeapZone(leap, n) {
    if (leap <= 0) return "cliche_rail";
    const sweetMax = Math.max(1, Math.floor((n - 1) / 2));
    return leap <= sweetMax ? "sweet_spot_turn" : "far_leap";
  }

  function localClassifyRegime(aTau, totalCandidates) {
    if (aTau <= 0) {
      return { regime: "noise_floor_zero", regime_label: "Noise Floor", poetic_regime: "incoherent_noise", poetic_label: "Word Salad / Noise Collapse" };
    }
    if (aTau === 1) {
      return { regime: "mode_collapse", regime_label: "Mode Collapse", poetic_regime: "cliche_locked", poetic_label: "Cliché / Locked Rail" };
    }
    let poeticRegime = "poetic_polysemy";
    let poeticLabel = "Charged Poetic Polysemy";
    if (aTau > 15) {
      poeticRegime = "wide_dispersion";
      poeticLabel = "Wide Dispersion";
    } else if (totalCandidates >= 3 && aTau === 2) {
      poeticRegime = "emerging_polysemy";
      poeticLabel = "Dual-Branch Tension";
    }
    return { regime: "optimal_breadth", regime_label: "Optimal Breadth", poetic_regime: poeticRegime, poetic_label: poeticLabel };
  }

  function localBuildBranchText(prompt, lens, angle, subject) {
    const aid = angle.id;
    if (lens === "poet") {
      const map = {
        "haiku-cadence": `Cold glass drinks the spark—\n${subject} hums in compressed dark,\none pulse clears the gate.`,
        "free-verse": `Between two quiet heartbeats,\n${subject} refuses the obvious rail;\ncompressed pages breathe silver mist\nwhile unpruned stanzas wait above threshold tau.`,
        "telemetry-elegy": `Forty megabytes of quiet wakefulness,\nzram folding memory like origami cranes—\nremember how ${subject} kept singing\nlong after heavier daemons fell asleep.`,
        "concrete-minimal": `zoe@pocket:~$ listen\n  [ ${subject} ]\n  branch // uncollapsed\n  signal > noise.`,
        "spoken-rhythm": `Tap the glass, clock the pulse, trace ${subject} line by line—\nnot the first flat cliché, not static on the wire,\nbut the third sharp turn where copper catches fire.`,
        "sonnet-fragment": `While common tongues repeat the nearest phrase,\nOur lean device preserves a wider sky;\nIn ${subject} the hidden cadence stays,\nAnd leaps past rails the careless passerby.`,
        "zen-couplet": `Prune what is loud until silence speaks;\ninside ${subject}, three true branches bloom.`,
        "nocturne-imagery": `Indigo LED on pocket slate, midnight rain outside,\n${subject} drifts through offline verse\nlike lanterns reflected in quiet water.`,
      };
      if (map[aid]) return map[aid];
    } else if (lens === "alchemist") {
      const map = {
        "cgroup-cage": `Wrap '${subject}' in a bounded nextos cage:\n\`nextos cage --mem 64M --cpu 50 -- /bin/sh -c 'uptime'\`\nKeeps latency predictable without starving sibling shells.`,
        "zram-tuning": `Inspect zram compression ratio for ${subject} via \`/sys/block/zram0/mm_stat\`;\nprefer zstd/lz4 balance so cold pages compress cleanly.`,
        "proc-telemetry": `Sample \`/proc/self/status\` VmRSS and \`/proc/loadavg\`;\nverify ${subject} stays lean under mobile RAM budgets.`,
        "bbr-network": `Keep WebSocket frames compact and coalesce slider updates at 35ms for ${subject} so mobile radios never stall.`,
        "oom-resilience": `Monitor memory pressure alongside MemAvailable; shed optional caches early when ${subject} tightens.`,
        "zero-copy-io": `Serve pre-gzipped assets with ETag revalidation and atomic writes for ${subject}.`,
        "thermal-pacing": `Stagger bursts for ${subject} so ARM64 cores stay cool and responsive.`,
        "entropy-distill": `Compare Shannon H(p) against Layer-Cake recovery across ${subject} to prune tail noise below tau.`,
      };
      if (map[aid]) return map[aid];
    } else if (lens === "demoscene") {
      const map = {
        "plasma-shader": `Render ${subject} as an 8-bit interference plasma:\n\`v = sin(x*0.09 + t) + sin((x+y)*0.07 - t)\` across a 16-char ramp.`,
        "torus-projection": `Project ${subject} onto a rotating ASCII torus with reciprocal z-buffer luminance.`,
        "lfsr-starfield": `Drive a 60 FPS parallax tunnel for ${subject} using a 16-bit Galois LFSR (\`x ^= (x & 1) ? 0xB400 : 0\`).`,
        "conway-ca": `Pack ${subject} rows into bitboards and step neighbors across the grid in microseconds.`,
        "fixed-point-arm64": `Precompute a 256-entry 16.16 fixed-point sine LUT for ${subject} to avoid float stalls.`,
        "audio-fm-synth": `Synthesize a bytebeat soundtrack for ${subject}: \`(t * ((t>>10|t>>6)&63)) & 255\`.`,
        "ascii-raymarch": `Sphere-trace ${subject} in 12 steps with finite-difference normals and glyph shading.`,
        "metaballs-2d": `Sum inverse-distance energy wells representing ${subject} surviving branches above tau.`,
      };
      if (map[aid]) return map[aid];
    } else if (lens === "storyteller") {
      const map = {
        "micro-fiction": `At 03:12 UTC the pocket studio offered five futures for ${subject}. She rejected the loudest answer first—knowing the quiet third branch held the real door.`,
        "dialogue-spark": `"Why keep three drafts of ${subject}?" asked the daemon.\n"Because certainty is just mode collapse wearing a neat tie," Zoe answered.`,
        "field-log": `[FIELD LOG · OFFLINE NODE]\nSubject: ${subject}. Three distinct pathways survived threshold tau; recording coordinates before dawn.`,
        "fork-in-kernel": `When fork() split the process, the child remembered ${subject} differently—not as an error code, but as an unwalked alley.`,
        "midnight-commit": `In the margin of a midnight commit about ${subject}, someone left three stanzas and a threshold slider; sliding tau down unlocked a forgotten branch.`,
        "solarpunk-pocket": `Charged by a balcony solar cell, the pocket studio braided ${subject} into an offline zine relayed across three rooftops.`,
        "clockwork-parable": `The cartographer drew ${subject} with a brass compass set to tau: too wide and the valley vanished into fog; too narrow and only one road remained.`,
        "cartography-myth": `Old maps marked ${subject} as a single strait, until sailors measured its accessible volume and found an archipelago.`,
      };
      if (map[aid]) return map[aid];
    }
    return `${angle.label} on ${subject}: explore ${angle.cue} for "${String(prompt || "").trim().slice(0, 72)}".`;
  }

  function localEvaluateCandidates(rawList, tau, prompt, lens, phiName) {
    const tauVal = Math.max(0.01, Math.min(0.99, Number(tau || 0.15)));
    const phiVal = normalizeKlosterPhi(phiName || studio.breadthPhi);
    const list = Array.isArray(rawList) ? rawList : [];
    const n = list.length;
    if (!n) {
      return {
        metrics: { tau: tauVal, total_candidates: 0, probabilities: [], a_tau: 0, theoretical_ceiling: Math.floor(1 / tauVal), effective_ceiling: 0, breadth_efficiency: 0, shannon_entropy: 0, layer_cake_entropy: 0, entropy_residual: 0, normalized_entropy: 0, perplexity: 0, max_prob: 0, ...localClassifyRegime(0, 0) },
        crossover: { tau_grid: LOCAL_TAU_GRID, before_curve: LOCAL_TAU_GRID.map(() => 0), after_curve: LOCAL_TAU_GRID.map(() => 0), delta_curve: LOCAL_TAU_GRID.map(() => 0), crossover_tau: null, crossover_detected: false },
        candidates: [],
        survivors: [],
        pruned: [],
        dedup_removed: 0,
        kloster: computeKlosterClient([], tauVal, phiVal),
      };
    }

    const distinctnessScores = list.map((item, i) => {
      if (Number.isFinite(Number(item.distinctness)) && Number.isFinite(Number(item.weight))) {
        return Math.max(0, Math.min(1, Number(item.distinctness)));
      }
      if (n <= 1 || !String(item.text || "").trim()) return 1.0;
      const sims = [];
      for (let j = 0; j < n; j++) {
        if (i === j || !String(list[j].text || "").trim()) continue;
        sims.push(localBreadthSimilarity(item.text, list[j].text));
      }
      if (!sims.length) return 1.0;
      const maxSim = Math.max(...sims);
      const meanSim = sims.reduce((a, b) => a + b, 0) / sims.length;
      return Math.max(0.05, Math.min(1.0, Number((1 - (0.65 * maxSim + 0.35 * meanSim)).toFixed(4))));
    });

    const qualities = list.map((item, idx) => {
      const q = Number(item.quality);
      if (Number.isFinite(q) && q >= 0) return Math.max(0.05, Math.min(1.0, q));
      return Math.max(0.35, 0.88 - idx * (0.42 / Math.max(1, n - 1)));
    });

    const rawWeights = list.map((item, i) => {
      const expW = Number(item.weight ?? item.raw_weight);
      if (Number.isFinite(expW) && expW > 0) return expW;
      return Math.pow(Math.max(0.01, qualities[i]), 1.35) * (0.45 + 0.55 * distinctnessScores[i]);
    });

    const sumW = rawWeights.reduce((a, b) => a + b, 0);
    const probs = sumW > 0 ? rawWeights.map((w) => w / sumW) : rawWeights.map(() => 0);

    const aTau = probs.filter((p) => p > tauVal).length;
    const tCeil = Math.floor(1000000 / Math.max(1, Math.round(tauVal * 1000000)));
    const effCeil = Math.min(n, tCeil);
    const efficiency = effCeil > 0 ? Math.max(0, Math.min(1, Number((aTau / effCeil).toFixed(4)))) : 0;

    let shannon = 0;
    for (const p of probs) {
      if (p > 0) shannon -= p * Math.log2(p);
    }
    shannon = Math.max(0, shannon);

    const bps = [...new Set(probs.filter((p) => p > 0))].sort((a, b) => a - b);
    let prevPhi = 0;
    let lcEntropy = 0;
    for (const b of bps) {
      const ck = probs.filter((p) => p >= b).length;
      const curPhi = -b * Math.log2(b);
      lcEntropy += ck * (curPhi - prevPhi);
      prevPhi = curPhi;
    }
    lcEntropy = Math.max(0, lcEntropy);

    const normEntropy = n > 1 ? shannon / Math.log2(n) : 0;
    const perplexity = sumW > 0 ? Math.pow(2, shannon) : 0;
    const reg = localClassifyRegime(aTau, n);

    const beforeProbs = list.map(() => 1 / n);
    const beforeCurve = LOCAL_TAU_GRID.map((t) => beforeProbs.filter((p) => p > t).length);
    const afterCurve = LOCAL_TAU_GRID.map((t) => probs.filter((p) => p > t).length);
    const deltaCurve = beforeCurve.map((b, idx) => b - afterCurve[idx]);
    const lowContraction = LOCAL_TAU_GRID.some((t, idx) => t <= 0.25 && deltaCurve[idx] > 0);
    let crossoverTau = null;
    let seenNonInc = false;
    for (let idx = 0; idx < LOCAL_TAU_GRID.length; idx++) {
      if (beforeCurve[idx] >= afterCurve[idx]) seenNonInc = true;
      else if (afterCurve[idx] > beforeCurve[idx] && afterCurve[idx] >= 1 && seenNonInc) {
        crossoverTau = LOCAL_TAU_GRID[idx];
        break;
      }
    }

    const enriched = list.map((item, i) => {
      const pI = probs[i];
      const leap = probs.filter((pj) => pj > pI).length;
      const survived = pI > tauVal;
      return {
        ...item,
        id: item.id || `cand-${i + 1}`,
        angle: item.angle || "general",
        title: item.title || `Branch ${i + 1}`,
        text: String(item.text || ""),
        quality: Number(qualities[i].toFixed(4)),
        distinctness: Number(distinctnessScores[i].toFixed(4)),
        weight: Number(rawWeights[i].toFixed(6)),
        p: pI,
        poetic_leap: leap,
        leap_zone: localLeapZone(leap, n),
        survived,
        status: survived ? "surviving" : "pruned",
        _origIdx: i,
      };
    });
    enriched.sort((a, b) => (b.p - a.p) || (a._origIdx - b._origIdx));
    const finalCandidates = enriched.map(({ _origIdx, ...rest }) => rest);
    const survivors = finalCandidates.filter((c) => c.survived);
    const pruned = finalCandidates.filter((c) => !c.survived);
    const kloster = computeKlosterClient(finalCandidates, tauVal, phiVal);

    return {
      metrics: {
        tau: tauVal,
        total_candidates: n,
        probabilities: finalCandidates.map((c) => c.p),
        a_tau: aTau,
        theoretical_ceiling: tCeil,
        effective_ceiling: effCeil,
        breadth_efficiency: efficiency,
        shannon_entropy: shannon,
        layer_cake_entropy: lcEntropy,
        entropy_residual: Math.abs(shannon - lcEntropy),
        normalized_entropy: normEntropy,
        perplexity,
        max_prob: probs.length ? Math.max(...probs) : 0,
        ...reg,
      },
      crossover: {
        tau_grid: LOCAL_TAU_GRID,
        before_curve: beforeCurve,
        after_curve: afterCurve,
        delta_curve: deltaCurve,
        crossover_tau: crossoverTau,
        crossover_detected: Boolean(lowContraction && crossoverTau !== null),
      },
      candidates: finalCandidates,
      survivors,
      pruned,
      dedup_removed: 0,
      kloster,
    };
  }

  function localDivergeAndScore(prompt, lens, k, tau, phiName) {
    const lensVal = LOCAL_LENS_ANGLES[lens] ? lens : "companion";
    const angles = LOCAL_LENS_ANGLES[lensVal];
    const kVal = Math.max(2, Math.min(angles.length, Number(k || 5)));
    const seedInt = localHashStr(`${lensVal}:${kVal}:${String(prompt || "").trim()}`);
    const start = seedInt % angles.length;
    const stride = 3;
    const subject = localSeedSubject(prompt);
    const rawCands = [];
    for (let i = 0; i < kVal; i++) {
      const angle = angles[(start + i * stride) % angles.length];
      const baseQ = Math.max(0.32, 0.90 - i * (0.48 / Math.max(1, kVal - 1)) + ((((seedInt >>> (i * 2)) & 3) - 1) * 0.025));
      rawCands.push({
        id: `cand-${i + 1}`,
        angle: angle.id,
        title: `${angle.label} · ${subject.slice(0, 28)}`,
        text: localBuildBranchText(prompt, lensVal, angle, subject),
        quality: Number(Math.min(0.95, Math.max(0.28, baseQ)).toFixed(4)),
      });
    }
    const evaluated = localEvaluateCandidates(rawCands, tau, prompt, lensVal, phiName);
    return {
      prompt,
      lens: lensVal,
      mode: "local",
      source: "local-offline",
      fallback_used: false,
      k_requested: kVal,
      ...evaluated,
      synthesis: null,
    };
  }

  function localSynthesizeSurvivors(prompt, survivors, lens) {
    const ordered = [...(survivors || [])].sort((a, b) => Number(b.p || b.weight || 0) - Number(a.p || a.weight || 0));
    if (!ordered.length) return null;
    const lensVal = LOCAL_LENS_ANGLES[lens] ? lens : "companion";
    const primary = ordered[0];
    const secondary = ordered.slice(1);
    const anglesStr = ordered.slice(0, 5).map((s) => s.angle || s.title || "branch").join(", ");
    const coreText = String(primary.text || primary.title || "").trim();
    let synthText;
    if (lensVal === "poet") {
      const stanzas = [coreText];
      for (const s of secondary.slice(0, 2)) {
        const lines = String(s.text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
        if (lines.length) stanzas.push(lines[lines.length - 1]);
      }
      synthText = `Synthesis across ${ordered.length} surviving stanzas (${anglesStr}):\n\n${stanzas.join("\n")}`;
    } else {
      const parts = [
        `Synthesized ${ordered.length} surviving branches [${anglesStr}]` + (prompt ? ` for: ${String(prompt).trim().slice(0, 90)}` : ""),
        `Core (${primary.angle || "primary"}): ${coreText}`,
      ];
      for (const s of secondary.slice(0, 3)) {
        const sTxt = String(s.text || "").trim().replace(/\s+/g, " ");
        if (sTxt) parts.push(`+ Turn (${s.angle || "branch"}): ${sTxt.slice(0, 180)}`);
      }
      synthText = parts.join("\n\n");
    }
    return {
      title: `Synthesized Draft · ${lensVal}`,
      text: synthText,
      source: "local-offline",
      fallback_used: false,
      used_ids: ordered.map((s, i) => s.id || `cand-${i + 1}`),
      a_tau: ordered.length,
    };
  }

  function scheduleBreadthTauEval(newTau) {
    const tau = Math.max(0.05, Math.min(0.50, Number(newTau || 0.15)));
    studio.breadthTau = tau;
    if ($("zoe-breadth-tau-val")) $("zoe-breadth-tau-val").textContent = tau.toFixed(2);

    const curCandidates = studio.breadthData?.candidates || studio.breadthCandidates || [];
    if (studio.breadthData) {
      renderBreadthSvg(studio.breadthData.crossover || null, tau);
      renderBreadthBars(studio.breadthData.candidates || [], tau);
    }
    renderKloster(computeKlosterClient(curCandidates, tau, studio.breadthPhi));

    if (!studio.breadthCandidates.length) return;
    if (studio.breadthTauTimer) clearTimeout(studio.breadthTauTimer);
    studio.breadthTauTimer = setTimeout(async () => {
      const seq = ++studio.breadthEvalSeq;
      const promptVal = ($("zoe-breadth-prompt")?.value || "").trim();
      const lensVal = $("zoe-breadth-lens")?.value || "companion";
      if (isLocalOffline()) {
        const res = localEvaluateCandidates(studio.breadthCandidates, tau, promptVal, lensVal, studio.breadthPhi);
        if (seq !== studio.breadthEvalSeq) return;
        renderBreadth({
          ...(studio.breadthData || {}),
          ...res,
        });
        return;
      }
      try {
        const res = await api("/api/zoe/breadth/evaluate", {
          method: "POST",
          body: JSON.stringify({
            tau,
            phi: studio.breadthPhi,
            prompt: promptVal,
            lens: lensVal,
            deduplicate: false,
            candidates: studio.breadthCandidates,
          }),
        });
        if (seq !== studio.breadthEvalSeq) return;
        const merged = {
          ...(studio.breadthData || {}),
          metrics: res.metrics,
          crossover: res.crossover,
          candidates: res.candidates,
          survivors: res.survivors,
          pruned: res.pruned,
          kloster: res.kloster,
          dedup_removed: res.dedup_removed ?? studio.breadthData?.dedup_removed ?? 0,
        };
        renderBreadth(merged);
      } catch (_) {
        const res = localEvaluateCandidates(studio.breadthCandidates, tau, promptVal, lensVal, studio.breadthPhi);
        if (seq !== studio.breadthEvalSeq) return;
        renderBreadth({
          ...(studio.breadthData || {}),
          ...res,
        });
      }
    }, 35);
  }

  async function runBreadthDivergence() {
    if (studio.zoeBreadthBusy) return;
    const promptInp = $("zoe-breadth-prompt");
    let prompt = (promptInp?.value || "").trim();
    if (!prompt) {
      prompt = DEMO_BREADTH_SEED;
      if (promptInp) promptInp.value = prompt;
    }
    const lens = $("zoe-breadth-lens")?.value || "companion";
    const k = Number($("zoe-breadth-k")?.value || 5);
    const mode = $("zoe-breadth-mode")?.value || "local";
    const tau = Number($("zoe-breadth-tau")?.value || studio.breadthTau || 0.15);
    const effort = $("zoe-effort")?.value || "medium";
    const model = $("zoe-model")?.value || "";

    studio.breadthSynthesis = null;
    renderBreadthSynthesis(null);

    if (isLocalOffline()) {
      const localRes = localDivergeAndScore(prompt, lens, k, tau, studio.breadthPhi);
      studio.breadthCandidates = localRes.candidates || [];
      renderBreadth(localRes);
      setBreadthBusy(false, mode === "local" ? "" : "Offline — scored locally via A_τ Fast Engine");
      return;
    }

    const payload = {
      prompt,
      lens,
      k,
      tau,
      phi: studio.breadthPhi,
      mode,
      effort,
      model,
      include_telemetry: true,
      synthesize: false,
    };

    if (mode === "local") {
      setBreadthBusy(true, "Scoring local branches…");
      try {
        const res = await api("/api/zoe/breadth", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        studio.breadthCandidates = res.candidates || [];
        renderBreadth(res);
        setBreadthBusy(false, "");
      } catch (err) {
        setBreadthBusy(false, `Breadth error: ${err.message}`);
      }
      return;
    }

    setBreadthBusy(true, `Connecting /ws/zoe (${mode})…`);
    let wsHandled = false;
    try {
      const ws = await ensureBreadthWs();
      await new Promise((resolve, reject) => {
        let settled = false;
        const cleanup = () => {
          ws.removeEventListener("message", onMsg);
          ws.removeEventListener("close", onClose);
        };
        const onMsg = (ev) => {
          let msg;
          try { msg = JSON.parse(ev.data); } catch (_) { return; }
          if (msg.type === "start") {
            setBreadthBusy(true, `Generating ${msg.k || k} branches via ${msg.source_mode || mode}…`);
          } else if (msg.type === "breadth_progress") {
            setBreadthBusy(true, msg.message || `Stage: ${msg.stage || "working"}…`);
          } else if (msg.type === "breadth_result" && msg.result) {
            wsHandled = true;
            studio.breadthCandidates = msg.result.candidates || [];
            renderBreadth(msg.result);
          } else if (msg.type === "done") {
            cleanup();
            wsHandled = true;
            if (msg.cancelled) {
              setBreadthBusy(false, "Stopped.");
            } else {
              if (msg.result) {
                studio.breadthCandidates = msg.result.candidates || [];
                renderBreadth(msg.result);
              }
              setBreadthBusy(false, "");
            }
            settled = true;
            resolve();
          } else if (msg.type === "error") {
            cleanup();
            wsHandled = true;
            setBreadthBusy(false, `Error: ${msg.message || "Breadth error"}`);
            settled = true;
            resolve();
          }
        };
        const onClose = () => {
          cleanup();
          if (!settled) reject(new Error("Breadth WS closed"));
        };
        ws.addEventListener("message", onMsg);
        ws.addEventListener("close", onClose);
        ws.send(JSON.stringify({ action: "breadth", ...payload }));
      });
    } catch (err) {
      if (!wsHandled) {
        try {
          setBreadthBusy(true, "WS unavailable; falling back to POST /api/zoe/breadth…");
          const res = await api("/api/zoe/breadth", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          studio.breadthCandidates = res.candidates || [];
          renderBreadth(res);
          setBreadthBusy(false, "");
        } catch (httpErr) {
          setBreadthBusy(false, `Breadth error: ${httpErr.message || err.message}`);
        }
      }
    }
  }

  function stopBreadthStream() {
    if (studio.zoeBreadthWs && studio.zoeBreadthWs.readyState === WebSocket.OPEN) {
      try {
        studio.zoeBreadthWs.send(JSON.stringify({ action: "stop" }));
      } catch (_) {}
    }
    setBreadthBusy(false, "Stopping…");
  }

  async function loadBreadthDemo() {
    if ($("zoe-breadth-prompt")) $("zoe-breadth-prompt").value = DEMO_BREADTH_SEED;
    if ($("zoe-breadth-lens")) $("zoe-breadth-lens").value = "poet";
    if ($("zoe-breadth-k")) $("zoe-breadth-k").value = "5";
    if ($("zoe-breadth-mode")) $("zoe-breadth-mode").value = "local";
    if ($("zoe-breadth-tau")) $("zoe-breadth-tau").value = "0.15";
    if ($("zoe-breadth-tau-val")) $("zoe-breadth-tau-val").textContent = "0.15";
    studio.breadthTau = 0.15;
    await runBreadthDivergence();
  }

  async function synthesizeBreadthSurvivors() {
    const survivors = studio.breadthData?.survivors || [];
    if (!survivors.length) return;
    const btn = $("zoe-breadth-synth");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Synthesizing…";
    }
    const promptVal = ($("zoe-breadth-prompt")?.value || "").trim();
    const lensVal = $("zoe-breadth-lens")?.value || "companion";
    if (isLocalOffline()) {
      studio.breadthSynthesis = localSynthesizeSurvivors(promptVal, survivors, lensVal);
      renderBreadthSynthesis(studio.breadthSynthesis);
      if (btn) {
        btn.textContent = "✦ Synthesize Survivors";
        btn.disabled = !(studio.breadthData?.survivors?.length);
      }
      return;
    }
    try {
      const res = await api("/api/zoe/breadth/synthesize", {
        method: "POST",
        body: JSON.stringify({
          prompt: promptVal,
          lens: lensVal,
          tau: Number($("zoe-breadth-tau")?.value || studio.breadthTau || 0.15),
          mode: $("zoe-breadth-mode")?.value || "local",
          effort: $("zoe-effort")?.value || "medium",
          model: $("zoe-model")?.value || "",
          survivors,
        }),
      });
      studio.breadthSynthesis = res.synthesis || null;
      renderBreadthSynthesis(studio.breadthSynthesis);
    } catch (err) {
      const isNet = !navigator.onLine || err instanceof TypeError || /failed to fetch|network/i.test(String(err.message || ""));
      if (isNet) {
        studio.breadthSynthesis = localSynthesizeSurvivors(promptVal, survivors, lensVal);
        renderBreadthSynthesis(studio.breadthSynthesis);
      } else {
        const statusEl = $("zoe-breadth-status");
        if (statusEl) {
          statusEl.hidden = false;
          statusEl.textContent = `Synthesize error: ${err.message}`;
        }
      }
    } finally {
      if (btn) {
        btn.textContent = "✦ Synthesize Survivors";
        btn.disabled = !(studio.breadthData?.survivors?.length);
      }
    }
  }

  // ── Notes & Sparks ──
  function renderNotes(notes) {
    const list = $("zoe-notes-list");
    if (!list) return;
    if (!notes.length) {
      list.innerHTML = `<div class="card muted-mono">No pinned notes yet. Pin insights, sparks, art frames, or 1-tap shell commands above.</div>`;
      return;
    }
    list.innerHTML = "";
    for (const n of notes) {
      const row = document.createElement("div");
      row.className = "note-row";
      const tag = (n.tag || "note").toLowerCase();

      const main = document.createElement("div");
      main.className = "note-main";
      main.innerHTML = `<span class="note-tag tag-${esc(tag)}">${esc(tag)}</span>${esc(n.text)}`;

      const acts = document.createElement("div");
      acts.className = "note-actions";

      if ((tag === "cmd" || !n.text.includes("\n")) && studio.bridge && studio.bridge.sendPtyInput) {
        const runBtn = document.createElement("button");
        runBtn.type = "button";
        runBtn.className = "msg-act-btn cmd";
        runBtn.textContent = "Run";
        runBtn.title = "1-tap Run in Shell";
        runBtn.addEventListener("click", () => {
          studio.bridge.setMode("terminal", false);
          studio.bridge.sendPtyInput(n.text.trim() + "\r");
        });
        acts.appendChild(runBtn);
      }

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "tab-close";
      delBtn.textContent = "×";
      delBtn.title = "Delete note";
      delBtn.addEventListener("click", async () => {
        try {
          await deleteNoteLocalOrRemote(n.id);
        } catch (_) {}
      });
      acts.appendChild(delBtn);

      row.appendChild(main);
      row.appendChild(acts);
      list.appendChild(row);
    }
  }

  // ── Event Wiring ──
  function bindEvents() {
    // Subtabs
    if ($("zoe-subtabs")) {
      $("zoe-subtabs").querySelectorAll("[data-subtab]").forEach((btn) => {
        btn.addEventListener("click", () => setSubtab(btn.dataset.subtab));
      });
    }

    // Header actions
    if ($("btn-zoe-open-pty")) {
      $("btn-zoe-open-pty").addEventListener("click", () => {
        if (studio.bridge?.launchSession) studio.bridge.launchSession({ preset: "zoe-pty" });
      });
    }
    if ($("btn-zoe-clear")) {
      $("btn-zoe-clear").addEventListener("click", async () => {
        if (!isLocalOffline()) {
          try { await api("/api/zoe/history", { method: "DELETE" }); } catch (_) {}
        }
        studio.history = [];
        renderHistory([]);
      });
    }

    // Chat form & sparks
    if ($("zoe-form")) {
      $("zoe-form").addEventListener("submit", (e) => {
        e.preventDefault();
        const inp = $("zoe-input");
        if (!inp) return;
        const text = inp.value;
        inp.value = "";
        sendZoeMessage(text);
      });
    }
    if ($("zoe-stop")) {
      $("zoe-stop").addEventListener("click", stopZoeStream);
    }
    document.querySelectorAll("[data-zoe-prompt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendZoeMessage(btn.dataset.zoePrompt, btn.dataset.zoeLens || null);
      });
    });

    // Atelier events
    if ($("zoe-poem-body")) {
      $("zoe-poem-body").addEventListener("input", renderPoemMeter);
    }
    if ($("zoe-poem-save")) $("zoe-poem-save").addEventListener("click", savePoem);
    if ($("zoe-poem-del")) $("zoe-poem-del").addEventListener("click", deleteCurrentPoem);
    if ($("zoe-poem-new")) {
      $("zoe-poem-new").addEventListener("click", () => {
        studio.activePoemFile = null;
        if ($("zoe-poem-title")) $("zoe-poem-title").value = "";
        if ($("zoe-poem-body")) $("zoe-poem-body").value = "";
        if ($("zoe-poem-file-label")) $("zoe-poem-file-label").textContent = "New draft";
        if ($("zoe-poem-remix-box")) $("zoe-poem-remix-box").hidden = true;
        renderPoemMeter();
        loadPoems();
      });
    }
    if ($("zoe-poem-remix")) $("zoe-poem-remix").addEventListener("click", remixCurrentPoem);
    if ($("zoe-poem-publish")) $("zoe-poem-publish").addEventListener("click", publishAndViewZine);
    if ($("zoe-zine-close")) {
      $("zoe-zine-close").addEventListener("click", () => $("zoe-zine-modal")?.classList.remove("open"));
    }
    if ($("zoe-zine-modal")) {
      $("zoe-zine-modal").addEventListener("click", (e) => {
        if (e.target === $("zoe-zine-modal")) $("zoe-zine-modal").classList.remove("open");
      });
    }

    // Lab events
    if ($("zoe-canvas-scene")) {
      $("zoe-canvas-scene").addEventListener("change", (e) => {
        studio.scene = e.target.value;
        const ctx = $("zoe-canvas")?.getContext("2d");
        if (ctx) ctx.clearRect(0, 0, $("zoe-canvas").width, $("zoe-canvas").height);
        if (studio.labPaused) renderCanvasFrame(performance.now());
      });
    }
    if ($("zoe-canvas-toggle")) {
      $("zoe-canvas-toggle").addEventListener("click", () => {
        studio.labPaused = !studio.labPaused;
        $("zoe-canvas-toggle").textContent = studio.labPaused ? "Resume" : "Pause";
        syncLabLoops();
      });
    }
    if ($("zoe-canvas-clear")) {
      $("zoe-canvas-clear").addEventListener("click", () => {
        initLabSceneData();
        renderCanvasFrame(performance.now());
      });
    }
    if ($("zoe-canvas")) {
      const c = $("zoe-canvas");
      c.addEventListener("pointerdown", (e) => {
        studio.paintingLife = true;
        paintLifeAt(e);
      });
      c.addEventListener("pointermove", (e) => {
        if (studio.paintingLife) paintLifeAt(e);
      });
      window.addEventListener("pointerup", () => { studio.paintingLife = false; });
    }
    if ($("zoe-lab-export-note")) $("zoe-lab-export-note").addEventListener("click", exportFrameToNote);
    if ($("zoe-lab-portrait")) $("zoe-lab-portrait").addEventListener("click", generateMachinePortrait);
    if ($("zoe-lab-native-demo")) {
      $("zoe-lab-native-demo").addEventListener("click", () => {
        if (studio.bridge?.launchSession) studio.bridge.launchSession({ preset: "demo" });
      });
    }
    if ($("zoe-lab-bench-demo")) $("zoe-lab-bench-demo").addEventListener("click", runNativeDemoBench);

    // Synth events
    if ($("zoe-synth-toggle")) {
      $("zoe-synth-toggle").addEventListener("click", () => {
        if (studio.synthPlaying) stopSynth();
        else startSynth();
      });
    }
    if ($("zoe-synth-bpm")) {
      $("zoe-synth-bpm").addEventListener("input", (e) => {
        if ($("zoe-synth-bpm-val")) $("zoe-synth-bpm-val").textContent = e.target.value;
        if (studio.synthPlaying) {
          stopSynth();
          startSynth();
        }
      });
    }

    // Breadth Explorer events
    if ($("zoe-breadth-tau")) {
      $("zoe-breadth-tau").addEventListener("input", (e) => {
        scheduleBreadthTauEval(e.target.value);
      });
    }
    if ($("zoe-kloster-phi")) {
      $("zoe-kloster-phi").querySelectorAll("[data-phi]").forEach((btn) => {
        btn.addEventListener("click", () => {
          studio.breadthPhi = normalizeKlosterPhi(btn.dataset.phi);
          scheduleBreadthTauEval(studio.breadthTau);
          if (window.ResonanceStudio && typeof window.ResonanceStudio.refreshKloster === "function") {
            window.ResonanceStudio.refreshKloster();
          }
        });
      });
    }
    if ($("zoe-breadth-run")) $("zoe-breadth-run").addEventListener("click", runBreadthDivergence);
    if ($("zoe-breadth-stop")) $("zoe-breadth-stop").addEventListener("click", stopBreadthStream);
    if ($("zoe-breadth-demo")) $("zoe-breadth-demo").addEventListener("click", loadBreadthDemo);
    if ($("zoe-breadth-synth")) $("zoe-breadth-synth").addEventListener("click", synthesizeBreadthSurvivors);
    if ($("zoe-breadth-prompt")) {
      $("zoe-breadth-prompt").addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          runBreadthDivergence();
        }
      });
    }

    // Notes events
    if ($("zoe-note-add")) {
      $("zoe-note-add").addEventListener("click", async () => {
        const inp = $("zoe-note-input");
        const tag = $("zoe-note-tag")?.value || "note";
        if (!inp || !inp.value.trim()) return;
        const text = inp.value.trim();
        inp.value = "";
        try {
          await addNoteLocalOrRemote(text, tag);
        } catch (_) {}
      });
    }
    if ($("zoe-note-input")) {
      $("zoe-note-input").addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          $("zoe-note-add")?.click();
        }
      });
    }

    document.addEventListener("visibilitychange", () => {
      syncLabLoops();
      if (window.ResonanceStudio && typeof window.ResonanceStudio.onVisibilityChange === "function") {
        window.ResonanceStudio.onVisibilityChange();
      }
      window.FlowStudio?.onVisibilityChange?.();
    });
    window.addEventListener("aza-symbiosis-update", () => {
      syncLabLoops();
    });
  }

  function init(bridge) {
    studio.bridge = bridge || {};
    initLabSceneData();
    renderSynthSteps();
    renderPoemMeter();
    renderKloster(computeKlosterClient(studio.breadthCandidates, studio.breadthTau, studio.breadthPhi));
    bindEvents();
    if (window.ResonanceStudio && typeof window.ResonanceStudio.init === "function") {
      window.ResonanceStudio.init(studio.bridge);
    }
    window.FlowStudio?.init?.(studio.bridge);
  }

  window.CreativeStudio = {
    init,
    onModeChange,
    setSubtab,
    refreshPoems: loadPoems,
    getBreadthPhi: () => studio.breadthPhi,
    syncOfflineDrafts,
    recordOfflinePoem: upsertOfflinePoem,
    removeOfflinePoem,
  };
})();
