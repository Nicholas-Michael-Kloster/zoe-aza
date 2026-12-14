(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // =========================================================================
  // 1. DEMONSTRATION PRESETS & LEXICON
  // =========================================================================
  const PRESETS = {
    coined: {
      title: "Coined-Word Ballad",
      subtitle: "Invented portmanteau words · Triggers Dorsal Subword Echo + Contextual Fast-Mapping",
      isMetered: true,
      text: [
        "Through gloaming mist the velverings",
        "Did skirl and glimmeridge the stone,",
        "All hushbound hung their glassy wings,",
        "Until the duskbell thrummed alone."
      ].join("\n")
    },
    lyric: {
      title: "Metered Lyric Stanza",
      subtitle: "Steady iambic pulse · Builds Nucleus Accumbens anticipation before metaphor resolution",
      isMetered: true,
      text: [
        "A quiet ember keeps the frost",
        "From locking every shuttered pane,",
        "It asks no coin for what was lost,",
        "Yet turns the bitter ash to grain."
      ].join("\n")
    },
    nocturne: {
      title: "Internal-Rhyme Nocturne",
      subtitle: "Trochaic cadence & dense internal echoes · High prosodic locking and vocal motor texture",
      isMetered: true,
      text: [
        "Softly drifting, shadow shifting across the silver floor,",
        "Every spoken syllable waking echoes heard before,",
        "While the hollow midnight listens at the latched and silent door."
      ].join("\n")
    },
    prose: {
      title: "Flat Prose Baseline (Control)",
      subtitle: "Informational paraphrase · Irregular rhythm and predictable words suppress aesthetic chills",
      isMetered: false,
      text: [
        "In the late afternoon some small animals moved quickly across the wet rocks near the field.",
        "They stayed very quiet for a while until a bell rang once in the distance."
      ].join("\n")
    }
  };

  const FUNCTION_WORDS = new Set([
    "a","an","the","and","or","but","if","in","on","at","to","for","of","with","by","from",
    "through","across","until","while","yet","so","as","is","are","was","were","be","been",
    "did","do","does","has","have","had","it","its","their","his","her","my","our","your",
    "this","that","these","those","all","some","no","not","every","what","who","when","where"
  ]);

  const COMMON_WORDS = new Set([
    "quiet","keep","keeps","kept","from","locking","pane","window","asks","ask","coin",
    "lost","turns","turn","bitter","ash","grain","softly","shadow","silver","floor",
    "spoken","waking","heard","before","midnight","listens","silent","door","late",
    "afternoon","small","animals","moved","quickly","wet","rocks","near","field",
    "stayed","very","for","bell","rang","once","distance","stone","wings","alone",
    "mist","hung","hollow","drifting","shifting","syllable","echoes","frost","ember"
  ]);

  const LITERARY_WORDS = new Set([
    "gloaming","shuttered","ember","frost","syllable","echoes","latched","thrummed",
    "hollow","bitter","grain","silver","drifting","shifting","midnight","glassy"
  ]);

  const PREFIXES = ["through","over","under","out","hush","dusk","vel","glim","glass","un","re","in","be"];
  const SUFFIXES = ["ings","ing","ridge","bound","bell","ed","ly","ish","ous","ness","less","er","est","es","s","y"];
  const CURATED_BANDPASS_BANK = [
    "glimmer", "lantern", "hush", "cinder", "velvet", "threshold", "drift", "tide", "hollow", "aurora", "spindle", "echo"
  ];

  const LOCAL_ATELIER_LIST_KEY = "aza_resonance_atelier_list";
  const LOCAL_ATELIER_POEM_PREFIX = "aza_resonance_atelier_poem_";
  const LOCAL_DRAFTS_KEY = "aza_resonance_local_drafts";

  function isLocalOffline() {
    return !navigator.onLine || Boolean(state.bridge?.isOfflineApk?.());
  }

  // =========================================================================
  // 2. STUDIO STATE
  // =========================================================================
  const state = {
    bridge: null,
    initialized: false,
    inZoeMode: false,
    activeSubtab: "chat",
    mode: "pacer",
    presetKey: "coined",
    title: PRESETS.coined.title,
    subtitle: PRESETS.coined.subtitle,
    rawText: PRESETS.coined.text,
    isMeteredHint: true,
    tokens: [],
    currentIndex: 0,
    sweetSpot: 6.8,
    voiceGain: 0.50,
    wpm: 116,
    isPlaying: false,
    playTimer: null,
    chimeEnabled: true,
    speakAloud: false,
    audioCtx: null,
    tapTimestamps: [],
    liveMeterMultiplier: 1.0,
    // Mic + SpeechRecognition
    micActive: false,
    freeSpeak: false,
    mediaStream: null,
    analyser: null,
    liveVoiceRms: 0,
    recognition: null,
    // Waveform RAF
    pulseWaveformSpike: 0,
    waveAnimFrame: null,
    waveSkipCounter: 0,
    // Trajectory interactive points
    trajPoints: [],
    // Optional WebGPU/WASM Neural Logits
    neuralActive: false,
    neuralBusy: false,
    neuralModelId: "",
    neuralBackendUsed: "",
    neuralLatencyMs: 0,
    neuralVocabSize: 0,
    tfModule: null,
    tokenizer: null,
    causalLM: null,
    neuralRunSeq: 0,
    neuralDebounceTimer: null,
    neuralOverrideOnce: false,
    webgpuInfo: {
      supported: false,
      hasF16: false,
      vendor: "",
      arch: "",
      device: "",
      description: "",
      maxBufferMb: null,
    },
    // Bandpass KKT Variational Optimizer
    alpha: 2.00,
    lambda: 0.80,
    tauMax: 0.25,
    tauMinRho: 0.08,
    closedLoopTrajectory: true,
    // Atelier cache
    atelierPoems: [],
    activeFile: null,
    fingerprintBlobUrl: null,
  };

  // =========================================================================
  // 3. LEXICAL, SUBWORD & PHONETIC ENGINE
  // =========================================================================
  function cleanAlpha(raw) {
    return String(raw || "").toLowerCase().replace(/[^a-z']/g, "").replace(/^'+|'+$/g, "");
  }

  function segmentSubwords(wordClean) {
    if (!wordClean) return ["—"];
    if (FUNCTION_WORDS.has(wordClean) || (COMMON_WORDS.has(wordClean) && wordClean.length <= 6)) {
      return [wordClean];
    }
    let rem = wordClean;
    const parts = [];
    for (const pre of PREFIXES) {
      if (rem.startsWith(pre) && rem.length - pre.length >= 3) {
        parts.push(pre);
        rem = rem.slice(pre.length);
        break;
      }
    }
    let suffixFound = "";
    for (const suf of SUFFIXES) {
      if (rem.endsWith(suf) && rem.length - suf.length >= 3) {
        suffixFound = suf;
        rem = rem.slice(0, rem.length - suf.length);
        break;
      }
    }
    if (rem) parts.push(rem);
    if (suffixFound) parts.push(suffixFound);
    return parts.length > 0 ? parts : [wordClean];
  }

  function countSyllables(wordClean) {
    if (!wordClean) return 1;
    let w = wordClean.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, "");
    w = w.replace(/^y/, "");
    const m = w.match(/[aeiouy]{1,2}/g);
    return m ? Math.max(1, m.length) : 1;
  }

  function rhymeTail(wordClean) {
    if (!wordClean) return "";
    const m = wordClean.match(/[aeiouy][a-z]*$/);
    return m ? m[0].slice(-4) : wordClean.slice(-3);
  }

  function phoneticTexture(wordClean, prevClean) {
    if (!wordClean) return 0.3;
    const clusters = (wordClean.match(/[bcdfghjklmnpqrstvwxz]{2,}/g) || []).length;
    const sonorants = (wordClean.match(/[lmnrvwy]/g) || []).length / Math.max(1, wordClean.length);
    const sibilants = (wordClean.match(/[szfthv]/g) || []).length / Math.max(1, wordClean.length);
    let allitBonus = 0;
    if (prevClean && prevClean.length > 2 && wordClean.length > 2 && prevClean[0] === wordClean[0]) {
      allitBonus = 0.24;
    }
    const raw = 0.28 + Math.min(0.32, clusters * 0.14) + sonorants * 0.35 + sibilants * 0.22 + allitBonus;
    return Math.min(1.0, Math.max(0.18, raw));
  }

  // =========================================================================
  // 4. BANDPASS KKT VARIATIONAL SOLVER & CLIENT-SIDE KLOSTER K_phi(p*)
  // =========================================================================
  function getActiveKlosterPhi() {
    if (window.CreativeStudio && typeof window.CreativeStudio.getBreadthPhi === "function") {
      const phi = window.CreativeStudio.getBreadthPhi();
      if (phi === "shannon" || phi === "gini" || phi === "sqrt" || phi === "sharp") {
        return phi;
      }
    }
    return "shannon";
  }

  function klosterPhiEval(u, phiName) {
    if (u <= 0 || u >= 1) return 0;
    if (phiName === "shannon") return -u * Math.log2(u);
    if (phiName === "gini") return u * (1 - u);
    if (phiName === "sqrt") return Math.sqrt(u) - u;
    if (phiName === "sharp") return u * (1 - u * u);
    return -u * Math.log2(u);
  }

  function computeKlosterOverProbs(probs, phiName) {
    const phi = phiName || getActiveKlosterPhi();
    if (!probs || probs.length === 0) return { phi, value: 0 };
    let sum = 0;
    for (let i = 0; i < probs.length; i++) {
      const v = Number(probs[i]);
      if (Number.isFinite(v) && v > 0) sum += v;
    }
    if (sum <= 0) return { phi, value: 0 };
    let total = 0;
    for (let i = 0; i < probs.length; i++) {
      const v = Number(probs[i]);
      if (Number.isFinite(v) && v > 0) {
        total += klosterPhiEval(v / sum, phi);
      }
    }
    return { phi, value: Math.max(0, total) };
  }

  function solveBandpassKKT(rawLogitsDesc, alpha, lambdaVal, tauMaxEff) {
    const n = rawLogitsDesc.length;
    if (n === 0) {
      return {
        pStar: [],
        pSoftmax: [],
        mu: 0,
        a0: 0,
        kBand: 0,
        kBandSM: 0,
        tailLeakSM: 0,
        aTauMinStar: 0,
        aTauMinSM: 0,
        tauMin: 0.02,
        safeTauMax: tauMaxEff || 0.25,
      };
    }

    const qMax = rawLogitsDesc[0];
    let sumExp = 0;
    const pSoftmax = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      const e = Math.exp(rawLogitsDesc[i] - qMax);
      pSoftmax[i] = e;
      sumExp += e;
    }
    for (let i = 0; i < n; i++) pSoftmax[i] /= Math.max(1e-12, sumExp);

    const safeTauMax = Math.min(1.0, Math.max(tauMaxEff, 1.02 / n));
    const pStar = new Float64Array(n);
    let muStar = rawLogitsDesc[0];

    if (n === 1) {
      pStar[0] = 1.0;
    } else if (lambdaVal <= 1e-6) {
      // Water-filling cap limit as lambda -> 0
      let rem = 1.0;
      for (let i = 0; i < n && rem > 1e-12; i++) {
        const give = Math.min(safeTauMax, rem);
        pStar[i] = give;
        rem -= give;
      }
      muStar = rawLogitsDesc[Math.min(n - 1, Math.floor(1.0 / safeTauMax))];
    } else if (Math.abs(alpha - 1.0) <= 1e-4) {
      // Capped Boltzmann limit as alpha -> 1+
      const evalBoltz = (mu) => {
        let total = 0;
        for (let i = 0; i < n; i++) {
          const val = Math.exp((rawLogitsDesc[i] - mu) / lambdaVal);
          total += val < safeTauMax ? val : safeTauMax;
        }
        return total;
      };
      let muHi = rawLogitsDesc[0] + lambdaVal * Math.log(n) + 1.0;
      let muLo = rawLogitsDesc[n - 1] - lambdaVal * Math.log(Math.max(1e-6, safeTauMax)) - 1.0;
      let step = 4.0;
      while (evalBoltz(muHi) > 1.0) { muHi += step; step *= 2; }
      step = 4.0;
      while (evalBoltz(muLo) < 1.0) { muLo -= step; step *= 2; }
      for (let iter = 0; iter < 56; iter++) {
        const mid = 0.5 * (muLo + muHi);
        if (evalBoltz(mid) > 1.0) muLo = mid;
        else muHi = mid;
      }
      muStar = 0.5 * (muLo + muHi);
      let norm = 0;
      for (let i = 0; i < n; i++) {
        const val = Math.min(safeTauMax, Math.exp((rawLogitsDesc[i] - muStar) / lambdaVal));
        pStar[i] = val;
        norm += val;
      }
      if (norm > 0) for (let i = 0; i < n; i++) pStar[i] /= norm;
    } else {
      // General Tsallis Bandpass KKT
      const invAlphaMinus1 = 1.0 / (alpha - 1.0);
      const scaleDenom = alpha * lambdaVal;

      const evalSum = (mu) => {
        let total = 0;
        for (let i = 0; i < n; i++) {
          const diff = rawLogitsDesc[i] - mu;
          if (diff <= 0) break;
          const raw = Math.pow(((alpha - 1.0) * diff) / scaleDenom, invAlphaMinus1);
          total += raw < safeTauMax ? raw : safeTauMax;
        }
        return total;
      };

      const kNeed = Math.min(n - 1, Math.ceil(1.0 / safeTauMax));
      let muHi = rawLogitsDesc[0];
      let muLo = rawLogitsDesc[kNeed] - (scaleDenom / (alpha - 1.0)) * Math.pow(safeTauMax, alpha - 1.0) - 1.0;
      let step = 4.0;
      while (evalSum(muHi) > 1.0) { muHi += step; step *= 2; }
      step = 4.0;
      while (evalSum(muLo) < 1.0) { muLo -= step; step *= 2; }

      for (let iter = 0; iter < 56; iter++) {
        const mid = 0.5 * (muLo + muHi);
        if (evalSum(mid) > 1.0) muLo = mid;
        else muHi = mid;
      }
      muStar = 0.5 * (muLo + muHi);

      let normCheck = 0;
      for (let i = 0; i < n; i++) {
        const diff = rawLogitsDesc[i] - muStar;
        if (diff <= 0) break;
        const raw = Math.pow(((alpha - 1.0) * diff) / scaleDenom, invAlphaMinus1);
        const val = raw < safeTauMax ? raw : safeTauMax;
        pStar[i] = val;
        normCheck += val;
      }
      if (normCheck > 0) {
        for (let i = 0; i < n; i++) pStar[i] /= normCheck;
      }
    }

    const pMaxStar = pStar[0] || 0.1;
    const tauMin = Math.max(0.015, state.tauMinRho * pMaxStar);
    let a0 = 0;
    let aTauMinStar = 0;
    let aTauMinSM = 0;
    let tailLeakSM = 0;
    let kBand = 0;
    let kBandSM = 0;

    const nearOne = Math.abs(alpha - 1.0) <= 1e-4;
    for (let i = 0; i < n; i++) {
      const ps = pStar[i];
      const psm = pSoftmax[i];
      if (ps > 1e-7) a0++;
      if (ps > tauMin) aTauMinStar++;
      if (psm > tauMin) aTauMinSM++;
      if (psm <= tauMin) tailLeakSM += psm;

      if (ps > 0) {
        const u = ps < safeTauMax ? ps : safeTauMax;
        kBand += nearOne ? (-u * Math.log(u)) : ((u - Math.pow(u, alpha)) / (alpha - 1.0));
      }
      if (psm > 0) {
        const uSm = psm < safeTauMax ? psm : safeTauMax;
        kBandSM += nearOne ? (-uSm * Math.log(uSm)) : ((uSm - Math.pow(uSm, alpha)) / (alpha - 1.0));
      }
    }

    return {
      pStar,
      pSoftmax,
      mu: muStar,
      a0,
      kBand,
      kBandSM,
      tailLeakSM,
      aTauMinStar,
      aTauMinSM,
      tauMin,
      safeTauMax,
    };
  }

  function buildSyntheticZipfLogits(tok) {
    const N = 32;
    const q = new Float64Array(N);
    const slope = tok.surprisal < 3.4 ? 1.95 : (tok.category === "novel" ? 0.88 : 1.18);
    const leadGap = (tok.isLineEnd || tok.hasClauseBreak) ? 0.85 : 0.18;
    for (let i = 0; i < N; i++) {
      q[i] = 4.2 - slope * Math.log(i + 1) - (i === 0 ? 0 : leadGap);
    }
    return q;
  }

  // =========================================================================
  // 5. POEM PARSING & SCORING
  // =========================================================================
  function parseAndAnalyzePoem(text, isMeteredHint) {
    const lines = String(text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const rawTokens = [];
    lines.forEach((line, lineIdx) => {
      const words = line.split(/\s+/).filter(Boolean);
      words.forEach((raw, wordIdxInLine) => {
        const clean = cleanAlpha(raw);
        const hasClauseBreak = /[,;:—.!?]["'”’)]*$/.test(raw);
        const isLineEnd = wordIdxInLine === words.length - 1;
        rawTokens.push({
          raw,
          clean,
          lineIdx,
          wordIdxInLine,
          isLineEnd,
          hasClauseBreak,
          subwords: segmentSubwords(clean),
          syllables: countSyllables(clean),
          tail: rhymeTail(clean),
        });
      });
    });

    const seenCounts = {};
    const lineEndTails = [];

    rawTokens.forEach((tok, idx) => {
      const c = tok.clean;
      const prev = idx > 0 ? rawTokens[idx - 1] : null;
      const prev2 = idx > 1 ? rawTokens[idx - 2] : null;

      let category = "ventral";
      let baseS = 2.1;
      if (!c || FUNCTION_WORDS.has(c)) {
        category = "ventral";
        baseS = 1.65 + (c.length * 0.12);
      } else if (COMMON_WORDS.has(c) && !LITERARY_WORDS.has(c)) {
        category = "ventral";
        baseS = 3.6 + Math.min(1.6, c.length * 0.18);
      } else if (LITERARY_WORDS.has(c)) {
        category = "literary";
        baseS = 5.85 + Math.min(1.45, c.length * 0.14);
      } else {
        category = "novel";
        baseS = 7.35 + Math.min(1.85, tok.subwords.length * 0.45 + (c.length > 7 ? 0.45 : 0.15));
      }

      const prior = seenCounts[c] || 0;
      seenCounts[c] = prior + 1;
      if (prior > 0 && category !== "ventral") {
        baseS = Math.max(2.4, baseS - prior * 1.15);
      }

      let hashMod = 0;
      for (let i = 0; i < c.length; i++) hashMod += c.charCodeAt(i);
      const jitter = ((hashMod % 11) - 5) * 0.06;
      tok.surprisal = Math.max(1.1, Math.min(10.2, +(baseS + jitter).toFixed(2)));
      tok.category = category;

      let rhymeMatch = false;
      if (c.length >= 3) {
        for (let j = Math.max(0, idx - 14); j < idx; j++) {
          const earlier = rawTokens[j];
          if (earlier.clean !== c && earlier.tail.length >= 2 && earlier.tail === tok.tail) {
            rhymeMatch = true;
            break;
          }
        }
        if (!rhymeMatch && tok.isLineEnd) {
          for (const prevTail of lineEndTails) {
            if (prevTail.word !== c && prevTail.tail === tok.tail && tok.tail.length >= 2) {
              rhymeMatch = true;
              break;
            }
          }
        }
      }
      if (tok.isLineEnd && tok.tail) {
        lineEndTails.push({ word: c, tail: tok.tail });
      }
      tok.rhymeMatch = rhymeMatch;

      const pulseContrast = prev ? Math.min(1, Math.abs(tok.syllables - prev.syllables) * 0.35 + 0.55) : 0.72;
      const baseMeter = isMeteredHint ? (0.76 + pulseContrast * 0.14 + (rhymeMatch ? 0.08 : 0)) : (0.46 + pulseContrast * 0.12);
      tok.baseMeterLock = Math.min(0.98, Math.max(0.32, +baseMeter.toFixed(2)));

      const primedByPrev = prev && FUNCTION_WORDS.has(prev.clean);
      const primedByPrev2 = prev2 && FUNCTION_WORDS.has(prev2.clean);
      let fastMap = 0.42;
      if (category === "novel") {
        fastMap = 0.78 + (primedByPrev || primedByPrev2 ? 0.22 : 0.06) + (tok.subwords.length > 1 ? 0.14 : 0) + (rhymeMatch ? 0.12 : 0);
      } else if (category === "literary") {
        fastMap = 0.74 + (tok.hasClauseBreak || tok.isLineEnd ? 0.22 : 0.08) + (rhymeMatch ? 0.16 : 0);
      } else if (!FUNCTION_WORDS.has(c)) {
        fastMap = 0.56 + (tok.isLineEnd ? 0.18 : 0.04) + (rhymeMatch ? 0.15 : 0);
      } else {
        fastMap = 0.28;
      }
      tok.fastMap = Math.min(1.32, +fastMap.toFixed(2));
      tok.intrinsicVoice = +phoneticTexture(c, prev ? prev.clean : "").toFixed(2);
    });

    state.tokens = rawTokens;
    recomputeScores();
    if (state.neuralActive && state.tokenizer && state.causalLM) {
      scheduleNeuralScoring();
    }
  }

  function recomputeScores() {
    const S_star = state.sweetSpot;
    const gamma = state.voiceGain;
    let rollingTension = 0;

    const totalTokens = Math.max(1, state.tokens.length);
    state.tokens.forEach((tok, idx) => {
      const qVec = tok.topLogitsDesc || buildSyntheticZipfLogits(tok);
      const qGap = qVec.length >= 2 ? (qVec[0] - qVec[1]) : 0;
      const progress = idx / totalTokens;
      const isCrystallize = state.closedLoopTrajectory && (
        (tok.isLineEnd && (tok.hasClauseBreak || idx >= totalTokens - 2)) ||
        (progress > 0.72 && qGap > 0.75)
      );
      tok.phaseMode = isCrystallize ? "crystallize" : "diverge";
      const effTauMax = isCrystallize ? Math.max(state.tauMax, 0.78) : state.tauMax;
      const effLambda = isCrystallize ? Math.max(0.18, state.lambda * 0.45) : state.lambda;
      tok.bandpass = solveBandpassKKT(qVec, state.alpha, effLambda, effTauMax);

      const meterLock = Math.min(0.99, Math.max(0.25, tok.baseMeterLock * state.liveMeterMultiplier));
      tok.meterLock = +meterLock.toFixed(2);

      const ratio = tok.surprisal / S_star;
      const goldilocks = ratio * Math.exp(1 - ratio);
      tok.goldilocks = +goldilocks.toFixed(3);

      const voicePhi = state.micActive && state.liveVoiceRms > 0.02
        ? Math.min(1.0, tok.intrinsicVoice * 0.65 + Math.min(1.0, state.liveVoiceRms * 3.2) * 0.35)
        : tok.intrinsicVoice;
      tok.voicePhi = +voicePhi.toFixed(2);

      const voiceBoost = (1 + gamma * voicePhi) / (1 + gamma * 0.65);
      const rawR = 100 * meterLock * goldilocks * (tok.fastMap / 1.05) * voiceBoost;
      tok.resonance = Math.min(100, Math.max(4, +rawR.toFixed(1)));

      if (tok.surprisal >= 0.58 * S_star && meterLock >= 0.68) {
        rollingTension = Math.min(1.0, rollingTension * 0.72 + 0.34);
      } else {
        rollingTension = Math.max(0, rollingTension * 0.82);
      }
      tok.preChill = +rollingTension.toFixed(2);
      tok.isChillPeak = (
        tok.resonance >= 68 &&
        meterLock >= 0.70 &&
        tok.fastMap >= 0.82 &&
        (tok.isLineEnd || tok.hasClauseBreak || tok.rhymeMatch || tok.category === "novel")
      );
    });
  }

  // =========================================================================
  // 6. WEB AUDIO CHIMES & SPEECH SYNTHESIS
  // =========================================================================
  function ensureAudioContext() {
    if (!state.audioCtx) {
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      if (AudioContextClass) {
        try {
          state.audioCtx = new AudioContextClass();
        } catch (_) {
          state.audioCtx = null;
        }
      }
    }
    if (state.audioCtx && state.audioCtx.state === "suspended") {
      state.audioCtx.resume().catch(() => {});
    }
  }

  function playTokenChime(tok) {
    if (!state.chimeEnabled || !tok) return;
    ensureAudioContext();
    if (!state.audioCtx) return;

    try {
      const ctx = state.audioCtx;
      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      if (tok.isChillPeak) {
        osc.type = "sine";
        osc.frequency.setValueAtTime(523.25, now);
        osc.frequency.exponentialRampToValueAtTime(659.25, now + 0.18);
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.linearRampToValueAtTime(0.065, now + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0008, now + 0.36);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.38);
      } else if (tok.category === "novel") {
        osc.type = "triangle";
        osc.frequency.setValueAtTime(440, now);
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.linearRampToValueAtTime(0.035, now + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0008, now + 0.16);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.18);
      } else {
        osc.type = "sine";
        const freq = 240 + tok.resonance * 2.2;
        osc.frequency.setValueAtTime(freq, now);
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.linearRampToValueAtTime(0.02, now + 0.01);
        gain.gain.exponentialRampToValueAtTime(0.0008, now + 0.09);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.10);
      }
    } catch (_) {}
  }

  function speakWordIfEnabled(rawWord) {
    if (!state.speakAloud || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(String(rawWord || "").replace(/[^\w\s'-]/g, ""));
      utter.rate = Math.min(1.6, Math.max(0.75, state.wpm / 115));
      utter.pitch = 1.02;
      window.speechSynthesis.speak(utter);
    } catch (_) {}
  }

  // =========================================================================
  // 7. RENDERING: STAGE, BANDPASS + KLOSTER, CORTICAL, GOLDILOCKS, CANVAS2D
  // =========================================================================
  function renderPoemStage() {
    const stage = $("res-poem-stage");
    if (!stage) return;
    if ($("res-poem-title")) $("res-poem-title").textContent = state.title;
    if ($("res-poem-subtitle")) $("res-poem-subtitle").textContent = state.subtitle;

    const linesMap = new Map();
    state.tokens.forEach((tok, idx) => {
      if (!linesMap.has(tok.lineIdx)) linesMap.set(tok.lineIdx, []);
      linesMap.get(tok.lineIdx).push({ tok, idx });
    });

    stage.innerHTML = "";
    linesMap.forEach((items) => {
      const lineDiv = document.createElement("div");
      lineDiv.className = "res-poem-line";

      items.forEach(({ tok, idx }) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.dataset.wordIdx = String(idx);

        const isRead = idx <= state.currentIndex;
        const isCurrent = idx === state.currentIndex;
        const classes = ["word-chip"];
        if (isRead) {
          classes.push("is-read");
          if (tok.isChillPeak) classes.push("is-chill");
          else if (tok.resonance >= 52) classes.push("is-sweet");
          else if (tok.category === "novel") classes.push("is-novel-read");
        }
        if (tok.category === "novel") classes.push("is-novel");
        if (isCurrent) classes.push("is-current");

        btn.className = classes.join(" ");
        btn.textContent = tok.raw;
        btn.addEventListener("click", () => setActiveWord(idx, true));
        lineDiv.appendChild(btn);
      });

      stage.appendChild(lineDiv);
    });
  }

  function renderGoldilocksCurve() {
    const svg = $("res-goldilocks-svg");
    if (!svg) return;
    const S_star = state.sweetSpot;
    const gamma = state.voiceGain;
    const xMin = 42, xMax = 398, yBottom = 124, maxH = 98;
    const maxTokenS = state.tokens.reduce((m, t) => Math.max(m, t.surprisal || 0), 11.5);
    const maxS = state.neuralActive ? Math.max(16.0, Math.min(28.0, Math.ceil(maxTokenS + 2))) : 11.5;

    let dSpoken = "";
    let dSilent = "";
    for (let i = 0; i <= 46; i++) {
      const s = (i / 46) * maxS;
      const ratio = s / S_star;
      const g = ratio * Math.exp(1 - ratio);
      const x = xMin + (s / maxS) * (xMax - xMin);
      const spokenAmp = Math.min(1.08, g * (0.76 + gamma * 0.28));
      const silentAmp = g * 0.48;
      const ySpoken = yBottom - spokenAmp * maxH;
      const ySilent = yBottom - silentAmp * maxH;
      dSpoken += (i === 0 ? "M " : " L ") + x.toFixed(1) + " " + ySpoken.toFixed(1);
      dSilent += (i === 0 ? "M " : " L ") + x.toFixed(1) + " " + ySilent.toFixed(1);
    }

    $("res-svg-curve-spoken")?.setAttribute("d", dSpoken);
    $("res-svg-curve-silent")?.setAttribute("d", dSilent);

    const sweetX = xMin + (S_star / maxS) * (xMax - xMin);
    const sweetLine = $("res-svg-sweet-line");
    if (sweetLine) {
      sweetLine.setAttribute("x1", sweetX.toFixed(1));
      sweetLine.setAttribute("x2", sweetX.toFixed(1));
    }
    const sweetLabel = $("res-svg-sweet-label");
    if (sweetLabel) {
      sweetLabel.setAttribute("x", sweetX.toFixed(1));
      sweetLabel.textContent = "S* (" + S_star.toFixed(1) + "b)";
    }
    if ($("res-goldilocks-zone-label")) {
      $("res-goldilocks-zone-label").textContent = "Sweet Spot S* = " + S_star.toFixed(1) + "b";
    }

    const tok = state.tokens[state.currentIndex];
    const dot = $("res-svg-word-dot");
    if (tok && dot) {
      const dotX = xMin + (Math.min(maxS, tok.surprisal) / maxS) * (xMax - xMin);
      const ratio = tok.surprisal / S_star;
      const g = ratio * Math.exp(1 - ratio);
      const activeAmp = Math.min(1.08, g * tok.meterLock * (0.76 + gamma * 0.28));
      const dotY = yBottom - activeAmp * maxH;
      dot.setAttribute("cx", dotX.toFixed(1));
      dot.setAttribute("cy", dotY.toFixed(1));
      dot.setAttribute("fill", tok.isChillPeak ? "#fbbf24" : (tok.category === "novel" ? "#c084fc" : "#60a5fa"));
    }
  }

  function updateBrainNodes(tok) {
    if (!tok) return;
    const audPct = Math.round(tok.meterLock * 75 + tok.voicePhi * 25);
    const dorPct = tok.category === "novel"
      ? Math.min(99, Math.round(78 + tok.voicePhi * 20))
      : Math.round(25 + tok.voicePhi * 45);
    const n400Pct = Math.min(99, Math.round((tok.surprisal / 9.5) * 100));
    const dmnPct = Math.min(99, Math.round((tok.fastMap / 1.32) * 100));
    const naccPct = tok.isChillPeak
      ? Math.min(99, Math.round(85 + tok.resonance * 0.14))
      : Math.min(88, Math.round(tok.preChill * 65 + tok.resonance * 0.22));

    const specs = [
      ["res-node-auditory", "res-pct-auditory", audPct, "rgba(52, 211, 153, 0.55)"],
      ["res-node-dorsal", "res-pct-dorsal", dorPct, "rgba(192, 132, 252, 0.65)"],
      ["res-node-n400", "res-pct-n400", n400Pct, "rgba(96, 165, 250, 0.65)"],
      ["res-node-dmn", "res-pct-dmn", dmnPct, "rgba(129, 140, 248, 0.65)"],
      ["res-node-nacc", "res-pct-nacc", naccPct, "rgba(251, 191, 36, 0.75)"]
    ];

    specs.forEach(([nodeId, pctId, val, glowColor]) => {
      const pctEl = $(pctId);
      const nodeEl = $(nodeId);
      if (pctEl) pctEl.textContent = val + "%";
      if (nodeEl) {
        if (val >= 72) {
          nodeEl.style.borderColor = glowColor;
          nodeEl.style.boxShadow = "0 0 14px " + glowColor.replace("0.", "0.2");
        } else {
          nodeEl.style.borderColor = "rgba(148, 163, 184, 0.16)";
          nodeEl.style.boxShadow = "none";
        }
      }
    });
  }

  function renderBandpassPanel(tok) {
    if (!tok || !tok.bandpass || !$("res-accessible-vol-svg")) return;
    const bp = tok.bandpass;

    const phaseBadge = $("res-bandpass-phase-badge");
    if (phaseBadge) {
      if (tok.phaseMode === "crystallize") {
        phaseBadge.textContent = "Crystallize · Anneal τ_max → " + bp.safeTauMax.toFixed(2);
        phaseBadge.className = "chip warn";
      } else {
        phaseBadge.textContent = "Diverge · Cap τ_max = " + bp.safeTauMax.toFixed(2);
        phaseBadge.className = "chip ok";
      }
    }

    if ($("res-val-a0-sparse")) $("res-val-a0-sparse").textContent = String(bp.a0);
    if ($("res-val-a-tau-band")) $("res-val-a-tau-band").textContent = bp.aTauMinStar + " (SM " + bp.aTauMinSM + ")";
    if ($("res-val-tail-leak")) $("res-val-tail-leak").textContent = "0% (SM " + Math.round(bp.tailLeakSM * 100) + "%)";
    if ($("res-val-k-band")) $("res-val-k-band").textContent = bp.kBand.toFixed(2);

    const kl = computeKlosterOverProbs(bp.pStar, getActiveKlosterPhi());
    if ($("res-val-kloster")) {
      const unit = kl.phi === "shannon" ? "b" : "";
      $("res-val-kloster").textContent = `${kl.phi.slice(0, 4)} ${kl.value.toFixed(3)}${unit}`;
    }

    const barsGroup = $("res-svg-candidate-bars");
    const x0 = 34, yBase = 116, plotH = 92;
    const maxP = Math.max(0.32, bp.safeTauMax * 1.15, bp.pSoftmax[0] || 0.3, bp.pStar[0] || 0.3);
    if (barsGroup) {
      const countBars = Math.min(10, bp.pStar.length);
      let barsHtml = "";
      for (let i = 0; i < countBars; i++) {
        const bx = x0 + i * 16;
        const hSm = Math.min(plotH, (bp.pSoftmax[i] / maxP) * plotH);
        const hSt = Math.min(plotH, (bp.pStar[i] / maxP) * plotH);
        barsHtml += `<rect x="${bx}" y="${(yBase - hSm).toFixed(1)}" width="5" height="${Math.max(1, hSm).toFixed(1)}" rx="1.5" fill="#64748b" fill-opacity="0.55"/>`;
        const barFill = bp.pStar[i] > bp.tauMin ? "#38bdf8" : "#334155";
        barsHtml += `<rect x="${(bx + 5.5).toFixed(1)}" y="${(yBase - hSt).toFixed(1)}" width="6.5" height="${Math.max(0.5, hSt).toFixed(1)}" rx="1.5" fill="${barFill}"/>`;
      }
      barsGroup.innerHTML = barsHtml;
    }

    const yTauMax = yBase - Math.min(plotH, (bp.safeTauMax / maxP) * plotH);
    const yTauMin = yBase - Math.min(plotH, (bp.tauMin / maxP) * plotH);
    const tauMaxGuide = $("res-svg-tau-max-guide");
    const tauMinGuide = $("res-svg-tau-min-guide");
    if (tauMaxGuide) {
      tauMaxGuide.setAttribute("y1", yTauMax.toFixed(1));
      tauMaxGuide.setAttribute("y2", yTauMax.toFixed(1));
    }
    if (tauMinGuide) {
      tauMinGuide.setAttribute("y1", yTauMin.toFixed(1));
      tauMinGuide.setAttribute("y2", yTauMin.toFixed(1));
    }

    const sx0 = 232, sxMax = 404, syBase = 116, sPlotH = 92;
    const maxCount = Math.max(6, bp.a0 + 2, bp.aTauMinSM + 2);
    const tauScaleMax = Math.max(0.30, maxP);

    function buildStaircasePath(probArr) {
      const nz = Array.from(probArr).filter((v) => v > 1e-4).sort((a, b) => a - b);
      if (nz.length === 0) return { line: `M ${sx0} ${syBase} L ${sxMax} ${syBase}`, area: "" };
      let curCount = Math.min(maxCount, nz.length);
      let curY = syBase - (curCount / maxCount) * sPlotH;
      let d = `M ${sx0.toFixed(1)} ${curY.toFixed(1)}`;
      for (let i = 0; i < nz.length; i++) {
        const tauVal = nz[i];
        const tx = Math.min(sxMax, sx0 + (tauVal / tauScaleMax) * (sxMax - sx0));
        d += ` L ${tx.toFixed(1)} ${curY.toFixed(1)}`;
        curCount = Math.min(maxCount, nz.length - 1 - i);
        curY = syBase - (curCount / maxCount) * sPlotH;
        d += ` L ${tx.toFixed(1)} ${curY.toFixed(1)}`;
      }
      d += ` L ${sxMax} ${syBase}`;
      const area = `M ${sx0} ${syBase} ${d.slice(2)} Z`;
      return { line: d, area };
    }

    const stStar = buildStaircasePath(bp.pStar);
    const stSm = buildStaircasePath(bp.pSoftmax);
    $("res-svg-staircase-bandpass")?.setAttribute("d", stStar.line);
    $("res-svg-staircase-area")?.setAttribute("d", stStar.area);
    $("res-svg-staircase-softmax")?.setAttribute("d", stSm.line);
  }

  function renderTrajectoryCanvas() {
    const canvas = $("res-trajectory-canvas");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const cssW = rect.width || 360;
    const cssH = rect.height || 190;
    const dpr = window.devicePixelRatio || 1;
    const targetW = Math.floor(cssW * dpr);
    const targetH = Math.floor(cssH * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.save();
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, cssW, cssH);

    const padL = 30;
    const padR = 12;
    const padT = 12;
    const padB = 26;
    const plotW = Math.max(40, cssW - padL - padR);
    const plotH = Math.max(40, cssH - padT - padB);
    const yMax = 105;

    // Grid & Y labels
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    ctx.font = "10px ui-monospace, Menlo, monospace";
    ctx.fillStyle = "#8ea0b8";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";

    for (const v of [0, 25, 50, 75, 100]) {
      const y = padT + plotH - (v / yMax) * plotH;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + plotW, y);
      ctx.stroke();
      ctx.fillText(String(v), padL - 5, y);
    }

    const tokens = state.tokens;
    const n = tokens.length;
    state.trajPoints = [];
    if (n === 0) {
      ctx.restore();
      return;
    }

    const idx = Math.min(state.currentIndex, n - 1);
    const xAt = (i) => (n === 1 ? padL + plotW * 0.5 : padL + (i / (n - 1)) * plotW);
    const yAt = (val) => padT + plotH - (Math.max(0, Math.min(yMax, val)) / yMax) * plotH;

    // 1. Upcoming preview curve across all tokens
    ctx.strokeStyle = "rgba(148, 163, 184, 0.24)";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    for (let i = 0; i < n; i++) {
      const x = xAt(i);
      const y = yAt(tokens[i].resonance);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    // 2. Dashed purple N400 S_t curve up to currentIndex
    const sScale = state.neuralActive ? 4.5 : 10.0;
    ctx.save();
    ctx.strokeStyle = "#c084fc";
    ctx.lineWidth = 1.7;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    for (let i = 0; i <= idx; i++) {
      const x = xAt(i);
      const y = yAt(Math.min(104, tokens[i].surprisal * sScale));
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
    ctx.restore();

    // 3. Filled blue R_t area + line up to currentIndex
    ctx.fillStyle = "rgba(59, 130, 246, 0.16)";
    ctx.beginPath();
    for (let i = 0; i <= idx; i++) {
      const x = xAt(i);
      const y = yAt(tokens[i].resonance);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.lineTo(xAt(idx), padT + plotH);
    ctx.lineTo(xAt(0), padT + plotH);
    ctx.closePath();
    ctx.fill();

    ctx.strokeStyle = "#3b82f6";
    ctx.lineWidth = 2.3;
    ctx.beginPath();
    for (let i = 0; i <= idx; i++) {
      const x = xAt(i);
      const y = yAt(tokens[i].resonance);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    // Vertical cursor at active index
    const curX = xAt(idx);
    ctx.save();
    ctx.strokeStyle = "rgba(34, 211, 238, 0.45)";
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 3]);
    ctx.beginPath();
    ctx.moveTo(curX, padT);
    ctx.lineTo(curX, padT + plotH);
    ctx.stroke();
    ctx.restore();

    // 4. Token dots & sparse X labels
    const labelStep = Math.max(1, Math.ceil(n / 8));
    ctx.font = "9.5px ui-monospace, Menlo, monospace";
    ctx.textBaseline = "top";
    for (let i = 0; i < n; i++) {
      const tok = tokens[i];
      const x = xAt(i);
      const y = yAt(tok.resonance);
      state.trajPoints.push({ x, y, idx: i });

      if (i <= idx) {
        const dotColor = tok.isChillPeak ? "#fbbf24" : (tok.category === "novel" ? "#c084fc" : "#3b82f6");
        ctx.fillStyle = dotColor;
        ctx.beginPath();
        ctx.arc(x, y, i === idx ? 4.8 : 3.2, 0, Math.PI * 2);
        ctx.fill();
        if (i === idx) {
          ctx.strokeStyle = "#e0f2fe";
          ctx.lineWidth = 1.4;
          ctx.stroke();
        }
      } else {
        ctx.fillStyle = "rgba(148, 163, 184, 0.35)";
        ctx.beginPath();
        ctx.arc(x, y, 2.0, 0, Math.PI * 2);
        ctx.fill();
      }

      if (i % labelStep === 0 || i === idx) {
        ctx.fillStyle = i === idx ? "#e0f2fe" : "#8ea0b8";
        ctx.textAlign = i === 0 ? "left" : (i === n - 1 ? "right" : "center");
        const lbl = (tok.clean || tok.raw || "").slice(0, 8);
        ctx.fillText(lbl, x, padT + plotH + 6);
      }
    }

    ctx.restore();
  }

  function updateTelemetryUI() {
    const total = state.tokens.length;
    if (total === 0) return;
    const idx = Math.min(state.currentIndex, total - 1);
    const tok = state.tokens[idx];

    if ($("res-progress-pill")) $("res-progress-pill").textContent = `Word ${idx + 1} / ${total}`;
    if ($("res-inspect-word")) $("res-inspect-word").textContent = tok.raw;
    if ($("res-inspect-subwords")) $("res-inspect-subwords").textContent = tok.neuralSubwordLabel || tok.subwords.join(" + ");

    const streamBadge = $("res-inspect-stream-badge");
    if (streamBadge) {
      if (tok.category === "novel") {
        streamBadge.textContent = "Dorsal Echo + Fast-Map";
        streamBadge.className = "chip res-chip-purple";
      } else if (tok.category === "literary") {
        streamBadge.textContent = "Poetic N400 Sweet Spot";
        streamBadge.className = "chip ok";
      } else {
        streamBadge.textContent = "Ventral Fast Lookup";
        streamBadge.className = "chip";
      }
    }

    const chillTag = $("res-inspect-chill-tag");
    if (chillTag) chillTag.hidden = !tok.isChillPeak;

    if ($("res-factor-meter")) $("res-factor-meter").textContent = tok.meterLock.toFixed(2);
    if ($("res-factor-surprisal")) $("res-factor-surprisal").textContent = tok.surprisal.toFixed(1) + " bits";
    if ($("res-factor-fastmap")) $("res-factor-fastmap").textContent = tok.fastMap.toFixed(2);
    if ($("res-factor-voice")) $("res-factor-voice").textContent = tok.voicePhi.toFixed(2);

    let note = "";
    if (tok.category === "novel") {
      note = `Unfamiliar/coined word! Dorsal articulatory loop splits "${tok.clean}" into [${tok.subwords.join(" + ")}], fires N400 (${tok.surprisal.toFixed(1)} bits), and fast-maps meaning from grammar and cadence.`;
    } else if (tok.isChillPeak) {
      note = `Aesthetic Chill Peak! Prosodic lock (${tok.meterLock.toFixed(2)}) built pre-chill tension and "${tok.clean}" resolved inside the Goldilocks N400 zone.`;
    } else if (tok.surprisal < 3.2) {
      note = `Low-surprisal structural word (${tok.surprisal.toFixed(1)} bits). Ventral lookup keeps the rhythmic clock moving.`;
    } else {
      note = `Evocative content word at ${tok.surprisal.toFixed(1)} bits surprisal${tok.rhymeMatch ? " with phonetic echo locking" : ""}, contextual ΔH = ${tok.fastMap.toFixed(2)}.`;
    }

    const predRow = $("res-neural-preds-row");
    if (predRow) {
      if (state.neuralActive && tok.topPredsText) {
        predRow.hidden = false;
        if ($("res-inspect-top-preds")) $("res-inspect-top-preds").textContent = tok.topPredsText;
        if ($("res-inspect-entropy-shift")) {
          $("res-inspect-entropy-shift").textContent = tok.hPrior !== undefined
            ? `${tok.hPrior.toFixed(2)}b → ${tok.hPost.toFixed(2)}b (ΔH ${(tok.hPrior - tok.hPost >= 0 ? "+" : "")}${(tok.hPrior - tok.hPost).toFixed(2)}b)`
            : "—";
        }
        note = `[Real Neural Logits · ${state.neuralBackendUsed}] ` + note;
      } else {
        predRow.hidden = true;
      }
    }
    if ($("res-inspect-narrative")) $("res-inspect-narrative").textContent = note;

    if ($("res-kpi-resonance")) $("res-kpi-resonance").textContent = tok.resonance.toFixed(1);
    if ($("res-bar-resonance")) $("res-bar-resonance").style.width = Math.min(100, tok.resonance) + "%";

    const chillsSoFar = state.tokens.slice(0, idx + 1).filter((t) => t.isChillPeak).length;
    if ($("res-kpi-chill-count")) $("res-kpi-chill-count").textContent = String(chillsSoFar);

    const chillStateEl = $("res-kpi-chill-state");
    if (chillStateEl) {
      if (tok.isChillPeak) {
        chillStateEl.textContent = "✦ Aesthetic Chill Peak!";
        chillStateEl.className = "res-kpi-state amber";
      } else if (tok.category === "novel") {
        chillStateEl.textContent = "Fast-Mapping Novel Word";
        chillStateEl.className = "res-kpi-state violet";
      } else if (tok.preChill >= 0.45) {
        chillStateEl.textContent = "NAcc Pre-Chill Rising…";
        chillStateEl.className = "res-kpi-state cyan";
      } else {
        chillStateEl.textContent = "Rhythmic Entrainment";
        chillStateEl.className = "res-kpi-state";
      }
    }

    const hMeter = Math.max(0.05, -Math.log(tok.meterLock)).toFixed(2);
    if ($("res-cadence-readout")) $("res-cadence-readout").textContent = `H_meter: ${hMeter} bits`;

    updateBrainNodes(tok);
    renderGoldilocksCurve();
    renderBandpassPanel(tok);
    renderTrajectoryCanvas();
  }

  function setActiveWord(index, triggerAudio, suppressHaptic = false) {
    if (state.tokens.length === 0) return;
    state.currentIndex = Math.max(0, Math.min(state.tokens.length - 1, index));
    renderPoemStage();
    updateTelemetryUI();
    if (triggerAudio && isResonanceVisible()) {
      const tok = state.tokens[state.currentIndex];
      playTokenChime(tok);
      speakWordIfEnabled(tok.raw);
      if (!suppressHaptic && tok && typeof window.azaHaptic === "function") {
        window.azaHaptic(tok.isChillPeak ? "chill" : "tick");
      }
    }
  }

  // =========================================================================
  // 8. PACER, BEAT-TAP & STRICT RESOURCE TEARDOWN
  // =========================================================================
  function isResonanceVisible() {
    return state.inZoeMode && state.activeSubtab === "resonance" && !document.hidden;
  }

  function stopPacer() {
    state.isPlaying = false;
    if (state.playTimer) {
      clearTimeout(state.playTimer);
      state.playTimer = null;
    }
    if ($("res-label-play-pause")) $("res-label-play-pause").textContent = "▶ Start Live Pacer";
  }

  function stepPacerLoop() {
    if (!state.isPlaying || !isResonanceVisible()) {
      stopPacer();
      return;
    }
    const tok = state.tokens[state.currentIndex];
    const baseMs = Math.round(60000 / state.wpm);
    const pauseBonus = tok && tok.isLineEnd ? 260 : (tok && tok.hasClauseBreak ? 150 : 0);

    state.playTimer = setTimeout(() => {
      if (!state.isPlaying || !isResonanceVisible()) {
        stopPacer();
        return;
      }
      if (state.currentIndex < state.tokens.length - 1) {
        setActiveWord(state.currentIndex + 1, true);
        stepPacerLoop();
      } else {
        stopPacer();
      }
    }, baseMs + pauseBonus);
  }

  function togglePacer() {
    ensureAudioContext();
    if (state.isPlaying) {
      stopPacer();
      return;
    }
    if (state.currentIndex >= state.tokens.length - 1) {
      state.currentIndex = 0;
    }
    state.isPlaying = true;
    if ($("res-label-play-pause")) $("res-label-play-pause").textContent = "❚❚ Pause Pacer";
    setActiveWord(state.currentIndex, true);
    stepPacerLoop();
  }

  function handleBeatTap() {
    ensureAudioContext();
    stopPacer();
    const now = performance.now();
    state.tapTimestamps.push(now);
    if (state.tapTimestamps.length > 7) state.tapTimestamps.shift();

    if (state.tapTimestamps.length >= 3) {
      const intervals = [];
      for (let i = 1; i < state.tapTimestamps.length; i++) {
        const dt = state.tapTimestamps[i] - state.tapTimestamps[i - 1];
        if (dt < 2500) intervals.push(dt);
      }
      if (intervals.length >= 2) {
        const mean = intervals.reduce((a, b) => a + b, 0) / intervals.length;
        const variance = intervals.reduce((acc, v) => acc + Math.pow(v - mean, 2), 0) / intervals.length;
        const cv = Math.sqrt(variance) / Math.max(1, mean);
        state.liveMeterMultiplier = Math.max(0.75, Math.min(1.16, 1.14 - cv * 0.7));
        recomputeScores();
      }
    }

    const nextIdx = state.currentIndex < state.tokens.length - 1 ? state.currentIndex + 1 : 0;
    const nextTok = state.tokens[nextIdx];
    state.pulseWaveformSpike = 1.0;
    if (typeof window.azaHaptic === "function") {
      window.azaHaptic(nextTok && nextTok.isChillPeak ? "chill" : "beat");
    }
    setActiveWord(nextIdx, true, true);
  }

  // =========================================================================
  // 9. LIVE WAVEFORM LOOP (AUTO-PAUSES WHEN HIDDEN OR SUBTAB INACTIVE)
  // =========================================================================
  function stopWaveformLoop() {
    if (state.waveAnimFrame !== null) {
      cancelAnimationFrame(state.waveAnimFrame);
      state.waveAnimFrame = null;
    }
  }

  function drawWaveformLoop() {
    if (!isResonanceVisible()) {
      state.waveAnimFrame = null;
      return;
    }
    const skipFrames = Math.max(0, Math.min(6, Number(window.AzaSymbiosis?.getPlan?.()?.phone_to_app?.waveform_skip_frames || 0)));
    if (skipFrames > 0) {
      state.waveSkipCounter = (state.waveSkipCounter + 1) % (skipFrames + 1);
      if (state.waveSkipCounter !== 0) {
        state.waveAnimFrame = requestAnimationFrame(drawWaveformLoop);
        return;
      }
    }
    const canvas = $("res-waveform-canvas");
    if (!canvas) {
      state.waveAnimFrame = null;
      return;
    }
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    if (rect.width > 0 && (canvas.width !== Math.floor(rect.width * dpr) || canvas.height !== Math.floor(rect.height * dpr))) {
      canvas.width = Math.floor(rect.width * dpr);
      canvas.height = Math.floor(rect.height * dpr);
    }
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    if (ctx && W > 0 && H > 0) {
      ctx.clearRect(0, 0, W, H);
      ctx.strokeStyle = "rgba(51, 65, 85, 0.45)";
      ctx.lineWidth = 1 * dpr;
      ctx.beginPath();
      ctx.moveTo(0, H / 2);
      ctx.lineTo(W, H / 2);
      ctx.stroke();

      if (state.micActive && state.analyser) {
        const bufLen = state.analyser.frequencyBinCount;
        const data = new Uint8Array(bufLen);
        state.analyser.getByteTimeDomainData(data);

        let sumSq = 0;
        ctx.strokeStyle = "#34d399";
        ctx.lineWidth = 2 * dpr;
        ctx.beginPath();
        const sliceW = W / bufLen;
        for (let i = 0; i < bufLen; i++) {
          const v = (data[i] - 128) / 128;
          sumSq += v * v;
          const y = (H / 2) + v * (H * 0.44);
          if (i === 0) ctx.moveTo(0, y);
          else ctx.lineTo(i * sliceW, y);
        }
        ctx.stroke();
        state.liveVoiceRms = Math.sqrt(sumSq / bufLen);
      } else {
        const t = performance.now() * 0.004;
        const tok = state.tokens[state.currentIndex];
        const activeAmp = (state.isPlaying ? 0.48 : 0.18) + state.pulseWaveformSpike * 0.42;
        state.pulseWaveformSpike = Math.max(0, state.pulseWaveformSpike * 0.91);

        ctx.strokeStyle = tok && tok.isChillPeak ? "#fbbf24" : "#22d3ee";
        ctx.lineWidth = 2 * dpr;
        ctx.beginPath();
        const pts = 120;
        for (let i = 0; i <= pts; i++) {
          const u = i / pts;
          const env = Math.sin(u * Math.PI);
          const wave = Math.sin(u * 22 - t * 2.2) * 0.6 + Math.sin(u * 9 + t * 1.4) * 0.4;
          const y = (H / 2) + wave * env * activeAmp * (H * 0.42);
          if (i === 0) ctx.moveTo(0, y);
          else ctx.lineTo(u * W, y);
        }
        ctx.stroke();
      }
    }

    state.waveAnimFrame = requestAnimationFrame(drawWaveformLoop);
  }

  function startWaveformLoop() {
    if (isResonanceVisible() && state.waveAnimFrame === null) {
      state.waveAnimFrame = requestAnimationFrame(drawWaveformLoop);
    }
  }

  // =========================================================================
  // 10. LIVE MICROPHONE + WEB SPEECH RECOGNITION
  // =========================================================================
  function stopMicrophone(silentUi = false) {
    const wasActive = state.micActive || state.mediaStream || state.recognition;
    state.micActive = false;
    if (state.recognition) {
      try {
        state.recognition.onend = null;
        state.recognition.stop();
      } catch (_) {}
      state.recognition = null;
    }
    if (state.mediaStream) {
      try {
        state.mediaStream.getTracks().forEach((t) => t.stop());
      } catch (_) {}
      state.mediaStream = null;
    }
    state.analyser = null;
    state.liveVoiceRms = 0;

    if (wasActive && !silentUi) {
      recomputeScores();
      updateTelemetryUI();
    }
    const statusBadge = $("res-mic-status");
    const labelMic = $("res-label-mic");
    if (statusBadge && wasActive) {
      statusBadge.textContent = "Mic stopped";
      statusBadge.className = "chip";
    }
    if (labelMic) {
      labelMic.textContent = "🎙 Start Mic & Read Aloud";
    }
    if ($("res-waveform-label")) {
      $("res-waveform-label").textContent = "Live Prosodic Cadence & Stress Envelope";
    }
    if ($("res-mic-notice")) {
      $("res-mic-notice").textContent = "Speak the poem aloud (or enable Free-Speak for any physical book). Even if browser speech transcription is unavailable offline, tap Space per word while your mic drives the live waveform.";
    }
  }

  function matchSpokenWordsToPoem(transcript) {
    const spokenList = transcript.trim().split(/\s+/).map(cleanAlpha).filter(Boolean);
    if (spokenList.length === 0) return;

    if (state.freeSpeak) {
      state.title = "Live Unscripted Voice Poem";
      state.subtitle = "Transcribed & analyzed live from your spoken voice";
      state.rawText = transcript.trim();
      parseAndAnalyzePoem(state.rawText, true);
      state.currentIndex = Math.max(0, state.tokens.length - 1);
      renderPoemStage();
      updateTelemetryUI();
      return;
    }

    const recentWords = spokenList.slice(-4);
    let bestIdx = state.currentIndex;
    for (const sw of recentWords) {
      if (sw.length < 2) continue;
      const maxLook = Math.min(state.tokens.length - 1, bestIdx + 8);
      for (let k = bestIdx; k <= maxLook; k++) {
        const target = state.tokens[k].clean;
        if (!target) continue;
        if (target === sw || (sw.length >= 4 && target.startsWith(sw.slice(0, 4))) || (target.length >= 4 && sw.startsWith(target.slice(0, 4)))) {
          bestIdx = k;
          break;
        }
      }
    }
    if (bestIdx !== state.currentIndex) {
      recomputeScores();
      setActiveWord(bestIdx, false);
    }
  }

  async function toggleMicrophone() {
    const statusBadge = $("res-mic-status");
    const labelMic = $("res-label-mic");

    if (state.micActive) {
      stopMicrophone(false);
      return;
    }

    stopPacer();
    ensureAudioContext();

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (statusBadge) {
        statusBadge.textContent = "Mic unavailable — use Spacebar Beat-Tap!";
        statusBadge.className = "chip warn";
      }
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.mediaStream = stream;
      state.micActive = true;

      if (state.audioCtx) {
        const src = state.audioCtx.createMediaStreamSource(stream);
        const analyser = state.audioCtx.createAnalyser();
        analyser.fftSize = 256;
        src.connect(analyser);
        state.analyser = analyser;
      }

      if ($("res-live-transcript-bar")) $("res-live-transcript-bar").hidden = false;
      if ($("res-waveform-label")) $("res-waveform-label").textContent = "Live Microphone Acoustic Waveform";
      if (labelMic) labelMic.textContent = "■ Stop Microphone";

      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (SpeechRec) {
        const rec = new SpeechRec();
        rec.continuous = true;
        rec.interimResults = true;
        rec.lang = "en-US";
        rec.onresult = (ev) => {
          let fullText = "";
          for (let i = 0; i < ev.results.length; i++) {
            fullText += ev.results[i][0].transcript + " ";
          }
          if ($("res-live-transcript-text")) {
            $("res-live-transcript-text").textContent = fullText.trim() || "Listening…";
          }
          matchSpokenWordsToPoem(fullText);
        };
        rec.onerror = () => {
          if (statusBadge) statusBadge.textContent = "Mic waveform live · Tap Space per word";
        };
        rec.onend = () => {
          if (state.micActive && isResonanceVisible()) {
            try { rec.start(); } catch (_) {}
          }
        };
        try {
          rec.start();
          state.recognition = rec;
          if (statusBadge) {
            statusBadge.textContent = "Listening live (Waveform + Speech Follow)";
            statusBadge.className = "chip ok";
          }
        } catch (_) {
          if (statusBadge) statusBadge.textContent = "Waveform live · Tap Space as you speak";
        }
      } else {
        if (statusBadge) {
          statusBadge.textContent = "Voice waveform live · Tap Space per word";
          statusBadge.className = "chip ok";
        }
        if ($("res-mic-notice")) {
          $("res-mic-notice").textContent = "Live voice waveform is active; browser SpeechRecognition is unavailable here, so tap Space per word to advance the stage.";
        }
      }
    } catch (_) {
      if (statusBadge) {
        statusBadge.textContent = "Mic permission blocked — use Pace / Beat-Tap!";
        statusBadge.className = "chip warn";
      }
    }
  }

  function teardown() {
    stopWaveformLoop();
    stopPacer();
    if ("speechSynthesis" in window) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    stopMicrophone(true);
  }

  function syncLifecycle() {
    if (isResonanceVisible()) {
      startWaveformLoop();
      renderTrajectoryCanvas();
      if (state.tokens.length) renderBandpassPanel(state.tokens[state.currentIndex]);
    } else {
      teardown();
    }
  }

  // =========================================================================
  // 11. OPTIONAL ON-DEMAND WEBGPU / WASM NEURAL LOGIT ENGINE
  // =========================================================================
  async function checkWebGpuSupport() {
    const badge = $("res-webgpu-cap-badge");
    if (!("gpu" in navigator)) {
      state.webgpuInfo = { supported: false, hasF16: false, vendor: "", arch: "", device: "", description: "", maxBufferMb: null };
      if (badge) {
        badge.textContent = "No WebGPU · WASM Ready";
        badge.className = "chip";
      }
      return state.webgpuInfo;
    }
    try {
      const adapter = await navigator.gpu.requestAdapter();
      if (!adapter) {
        state.webgpuInfo = { supported: false, hasF16: false, vendor: "", arch: "", device: "", description: "", maxBufferMb: null };
        if (badge) badge.textContent = "No GPU Adapter · WASM Ready";
        return state.webgpuInfo;
      }
      const hasF16 = Boolean(adapter.features && adapter.features.has("shader-f16"));
      let info = adapter.info || null;
      if ((!info || (!info.vendor && !info.architecture && !info.device && !info.description)) && typeof adapter.requestAdapterInfo === "function") {
        try {
          info = await adapter.requestAdapterInfo();
        } catch (_) {}
      }
      const maxBuf = adapter.limits && typeof adapter.limits.maxBufferSize === "number" && Number.isFinite(adapter.limits.maxBufferSize)
        ? Math.round((adapter.limits.maxBufferSize / (1024 * 1024)) * 10) / 10
        : null;
      state.webgpuInfo = {
        supported: true,
        hasF16,
        vendor: String(info?.vendor || "").trim().slice(0, 80),
        arch: String(info?.architecture || "").trim().slice(0, 80),
        device: String(info?.device || "").trim().slice(0, 80),
        description: String(info?.description || "").trim().slice(0, 80),
        maxBufferMb: maxBuf,
      };
      if (badge) {
        badge.textContent = hasF16 ? "WebGPU + f16 Ready" : "WebGPU Ready (q4)";
        badge.className = "chip ok";
      }
      return state.webgpuInfo;
    } catch (_) {
      state.webgpuInfo = { supported: false, hasF16: false, vendor: "", arch: "", device: "", description: "", maxBufferMb: null };
      if (badge) badge.textContent = "WASM Fallback Ready";
      return state.webgpuInfo;
    }
  }

  function setNeuralProgress(visible, text, pct) {
    const wrap = $("res-neural-progress-wrap");
    if (!wrap) return;
    wrap.hidden = !visible;
    if (!visible) return;
    if ($("res-neural-progress-text")) $("res-neural-progress-text").textContent = text;
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    if ($("res-neural-progress-pct")) $("res-neural-progress-pct").textContent = clamped + "%";
    if ($("res-neural-progress-bar")) $("res-neural-progress-bar").style.width = clamped + "%";
  }

  async function loadAndRunNeuralModel() {
    if (state.neuralBusy) return;
    const modelId = $("res-neural-model-select")?.value || "onnx-community/SmolLM2-135M-ONNX";
    const deviceChoice = $("res-neural-device-select")?.value || "auto";
    const statusPill = $("res-neural-status-pill");
    const substatus = $("res-neural-substatus");
    const btn = $("res-btn-load-neural");
    const labelBtn = $("res-label-load-neural");

    // Check online status BEFORE any CDN import
    if (!navigator.onLine) {
      if (statusPill) {
        statusPill.textContent = "Offline — Heuristic Active";
        statusPill.className = "chip warn";
      }
      if (substatus) {
        substatus.textContent = "Offline — Heuristic + Bandpass KKT mode is active locally. Reconnect to download ONNX weights.";
      }
      setNeuralProgress(false, "", 0);
      return;
    }

    const symPolicy = window.AzaSymbiosis?.getPlan?.()?.phone_to_app || {};
    const guardMetered = Boolean(symPolicy.block_metered_model_download);
    const guardHeuristic = symPolicy.neural_backend_policy === "heuristic_only";
    if ((guardMetered || guardHeuristic) && !state.neuralOverrideOnce) {
      state.neuralOverrideOnce = true;
      if (statusPill) {
        statusPill.textContent = guardMetered ? "Metered Guard — Tap Again" : "Thermal/Eco Guard — Tap Again";
        statusPill.className = "chip warn";
      }
      if (substatus) {
        substatus.textContent = guardMetered
          ? "Silicon Peace Treaty paused the ~118–125 MB ONNX download on a metered connection. Tap Override & Load Once to download anyway."
          : "Silicon Peace Treaty recommends Heuristic + Bandpass KKT mode due to thermal/battery state. Tap Override & Load Once to force neural weights.";
      }
      if (labelBtn) labelBtn.textContent = "Override & Load Once";
      setNeuralProgress(false, "", 0);
      return;
    }
    state.neuralOverrideOnce = false;

    if (state.neuralActive && state.causalLM && state.neuralModelId === modelId) {
      await computeNeuralLogitsForCurrentPoem();
      return;
    }

    state.neuralBusy = true;
    if (btn) btn.disabled = true;
    if (labelBtn) labelBtn.textContent = "Loading ONNX Weights…";
    setNeuralProgress(true, "Importing @huggingface/transformers@3.8.1…", 4);

    try {
      if (!state.tfModule) {
        state.tfModule = await import("https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.8.1");
        if (state.tfModule.env) {
          state.tfModule.env.allowLocalModels = false;
        }
      }
      const { AutoTokenizer, AutoModelForCausalLM } = state.tfModule;

      if (state.causalLM && typeof state.causalLM.dispose === "function") {
        try { await state.causalLM.dispose(); } catch (_) {}
      }

      const gpuInfo = await checkWebGpuSupport();
      let targetDevice = "wasm";
      let targetDtype = "q8";
      const preferWasmByTreaty = deviceChoice === "auto" && symPolicy.neural_backend_policy === "wasm";
      if (!preferWasmByTreaty && (deviceChoice === "webgpu" || (deviceChoice === "auto" && gpuInfo.supported))) {
        targetDevice = "webgpu";
        targetDtype = modelId.includes("gpt2") ? "fp32" : (gpuInfo.hasF16 ? "q4f16" : "q4");
      }

      const fileProgress = {};
      const onProgress = (info) => {
        if (!info) return;
        if (info.file && typeof info.progress === "number") {
          fileProgress[info.file] = info.progress;
          const vals = Object.values(fileProgress);
          const avg = vals.reduce((a, b) => a + b, 0) / Math.max(1, vals.length);
          const shortFile = info.file.split("/").pop();
          setNeuralProgress(true, `Downloading ${shortFile} (${targetDevice.toUpperCase()} ${targetDtype})…`, avg);
        } else if (info.status) {
          setNeuralProgress(true, info.status + (info.file ? `: ${info.file}` : ""), 18);
        }
      };

      setNeuralProgress(true, `Loading BPE tokenizer (${modelId})…`, 10);
      const tokenizer = await AutoTokenizer.from_pretrained(modelId, { progress_callback: onProgress });

      let model = null;
      let usedBackendLabel = `${targetDevice.toUpperCase()} · ${targetDtype}`;
      try {
        model = await AutoModelForCausalLM.from_pretrained(modelId, {
          device: targetDevice,
          dtype: targetDtype,
          progress_callback: onProgress,
        });
      } catch (gpuErr) {
        if (targetDevice === "webgpu") {
          targetDevice = "wasm";
          targetDtype = "q8";
          usedBackendLabel = "WASM · q8 (GPU fallback)";
          setNeuralProgress(true, "WebGPU unavailable for model; falling back to WASM q8…", 35);
          model = await AutoModelForCausalLM.from_pretrained(modelId, {
            device: "wasm",
            dtype: "q8",
            progress_callback: onProgress,
          });
        } else {
          throw gpuErr;
        }
      }

      state.tokenizer = tokenizer;
      state.causalLM = model;
      state.neuralModelId = modelId;
      state.neuralBackendUsed = usedBackendLabel;
      state.neuralActive = true;

      if (Math.abs(state.sweetSpot - 6.8) < 0.05) {
        state.sweetSpot = 8.4;
        if ($("res-slider-sweet-spot")) $("res-slider-sweet-spot").value = "8.4";
        if ($("res-val-sweet-spot")) $("res-val-sweet-spot").textContent = "8.4b";
      }

      if (statusPill) {
        statusPill.textContent = `LIVE NEURAL LOGITS · ${usedBackendLabel}`;
        statusPill.className = "chip ok";
      }
      if (labelBtn) labelBtn.textContent = "Re-score Poem Logits";
      state.neuralBusy = false;
      if (btn) btn.disabled = false;

      await computeNeuralLogitsForCurrentPoem();
    } catch (err) {
      state.neuralBusy = false;
      if (btn) btn.disabled = false;
      if (labelBtn) labelBtn.textContent = "Retry Neural Model Load";
      if (statusPill) {
        statusPill.textContent = "Load Failed — Heuristic Active";
        statusPill.className = "chip hole";
      }
      if (substatus) {
        substatus.textContent = `Could not fetch model weights (${err && err.message ? err.message.slice(0, 90) : "network/WebGPU error"}). Heuristic + Bandpass KKT mode remains active.`;
      }
      setNeuralProgress(false, "", 0);
    }
  }

  function scheduleNeuralScoring() {
    if (state.neuralDebounceTimer) clearTimeout(state.neuralDebounceTimer);
    state.neuralDebounceTimer = setTimeout(() => {
      computeNeuralLogitsForCurrentPoem();
    }, 120);
  }

  async function computeNeuralLogitsForCurrentPoem() {
    if (!state.neuralActive || !state.tokenizer || !state.causalLM || state.tokens.length === 0) return;
    const runId = ++state.neuralRunSeq;
    const { Tensor } = state.tfModule;
    const tokenizer = state.tokenizer;
    const model = state.causalLM;
    const substatus = $("res-neural-substatus");

    try {
      setNeuralProgress(true, "Running causal forward pass over stanza tokens…", 92);
      const t0 = performance.now();

      let prefixIds = tokenizer.encode("\n", { add_special_tokens: true });
      if (!prefixIds || prefixIds.length === 0) {
        prefixIds = tokenizer.encode("Poem:\n");
      }
      const allIds = Array.from(prefixIds);
      const wordSpans = [];

      for (let i = 0; i < state.tokens.length; i++) {
        const tok = state.tokens[i];
        const sep = i === 0 ? "" : (tok.wordIdxInLine === 0 ? "\n" : " ");
        let chunkIds = tokenizer.encode(sep + tok.raw, { add_special_tokens: false });
        if (!chunkIds || chunkIds.length === 0) {
          chunkIds = tokenizer.encode(tok.clean || tok.raw, { add_special_tokens: false });
        }
        const startPos = allIds.length;
        for (let k = 0; k < chunkIds.length; k++) allIds.push(chunkIds[k]);
        const endPos = allIds.length;
        wordSpans.push({ startPos, endPos, chunkIds: Array.from(chunkIds) });
      }

      const tailIds = tokenizer.encode("\n", { add_special_tokens: false });
      if (tailIds && tailIds.length > 0) allIds.push(tailIds[0]);

      const seqLen = allIds.length;
      const input_ids = new Tensor("int64", BigInt64Array.from(allIds, (x) => BigInt(x)), [1, seqLen]);
      const attention_mask = new Tensor("int64", new BigInt64Array(seqLen).fill(1n), [1, seqLen]);

      const outputs = await model({ input_ids, attention_mask });
      if (runId !== state.neuralRunSeq) return;

      const rawLogits = outputs.logits;
      const floatLogits = rawLogits.type === "float32" ? rawLogits : rawLogits.to("float32");
      const data = floatLogits.data;
      const vocabSize = floatLogits.dims[2];
      const LN2 = Math.LN2;

      function analyzeSlot(slotIdx, targetTokenId, needTop3) {
        const base = slotIdx * vocabSize;
        let maxL = -Infinity;
        let top1L = -Infinity, top2L = -Infinity, top3L = -Infinity;
        let top1Id = 0, top2Id = 0, top3Id = 0;

        for (let v = 0; v < vocabSize; v++) {
          const val = data[base + v];
          if (val > maxL) maxL = val;
          if (needTop3) {
            if (val > top1L) {
              top3L = top2L; top3Id = top2Id;
              top2L = top1L; top2Id = top1Id;
              top1L = val; top1Id = v;
            } else if (val > top2L) {
              top3L = top2L; top3Id = top2Id;
              top2L = val; top2Id = v;
            } else if (val > top3L) {
              top3L = val; top3Id = v;
            }
          }
        }

        let sumExp = 0;
        let weightedZ = 0;
        for (let v = 0; v < vocabSize; v++) {
          const z = data[base + v] - maxL;
          const e = Math.exp(z);
          sumExp += e;
          weightedZ += e * z;
        }

        const logZ = Math.log(sumExp);
        const targetZ = (targetTokenId >= 0 && targetTokenId < vocabSize) ? (data[base + targetTokenId] - maxL) : -20;
        const surprisalBits = Math.max(0.05, (logZ - targetZ) / LN2);
        const entropyBits = Math.max(0.05, (logZ - (weightedZ / sumExp)) / LN2);

        let top3 = null;
        if (needTop3) {
          top3 = [
            { id: top1Id, prob: Math.exp(top1L - maxL - logZ) },
            { id: top2Id, prob: Math.exp(top2L - maxL - logZ) },
            { id: top3Id, prob: Math.exp(top3L - maxL - logZ) },
          ];
        }

        const sortedSample = Float64Array.from(data.subarray(base, base + vocabSize));
        sortedSample.sort();
        const topK = Math.min(64, vocabSize);
        const topLogitsDesc = new Float64Array(topK);
        const topTokenIds = new Int32Array(topK);
        for (let k = 0; k < topK; k++) {
          topLogitsDesc[k] = sortedSample[vocabSize - 1 - k];
        }
        const used = new Set();
        for (let k = 0; k < Math.min(12, topK); k++) {
          const targetVal = topLogitsDesc[k];
          for (let v = 0; v < vocabSize; v++) {
            if (!used.has(v) && Math.abs(data[base + v] - targetVal) < 1e-6) {
              topTokenIds[k] = v;
              used.add(v);
              break;
            }
          }
        }
        return { surprisalBits, entropyBits, top3, topLogitsDesc, topTokenIds };
      }

      for (let i = 0; i < state.tokens.length; i++) {
        const tok = state.tokens[i];
        const span = wordSpans[i];
        const subPieces = [];
        const subBits = [];
        let totalWordBits = 0;
        let firstEntropy = 0;
        let lastSubEntropy = 0;
        let top3AtOnset = null;

        for (let pos = span.startPos; pos < span.endPos; pos++) {
          const slotIdx = Math.max(0, pos - 1);
          const targetId = allIds[pos];
          const isFirst = pos === span.startPos;
          const res = analyzeSlot(slotIdx, targetId, isFirst);
          totalWordBits += res.surprisalBits;
          subBits.push(res.surprisalBits);

          const decodedPiece = tokenizer.decode([targetId]).replace(/\n/g, "↵").trim() || tok.clean;
          subPieces.push(decodedPiece);

          if (isFirst) {
            firstEntropy = res.entropyBits;
            top3AtOnset = res.top3;
            tok.topLogitsDesc = res.topLogitsDesc;
            tok.topTokenIds = res.topTokenIds;
          }
          lastSubEntropy = res.entropyBits;
        }

        const postSlot = Math.min(seqLen - 1, span.endPos - 1);
        const isLastWord = i === state.tokens.length - 1;
        const postRes = analyzeSlot(postSlot, allIds[Math.min(seqLen - 1, span.endPos)] || 0, isLastWord);
        if (isLastWord) {
          tok.nextLogitsDesc = postRes.topLogitsDesc;
          tok.nextTokenIds = postRes.topTokenIds;
        }
        const postEntropy = postRes.entropyBits;

        tok.subwords = subPieces;
        tok.neuralSubwordLabel = subPieces.map((p, idx) => `${p} (${subBits[idx].toFixed(1)}b)`).join(" + ");
        tok.surprisal = +Math.min(26.0, totalWordBits).toFixed(2);
        tok.hPrior = +firstEntropy.toFixed(2);
        tok.hPost = +postEntropy.toFixed(2);

        if (!FUNCTION_WORDS.has(tok.clean) && (subPieces.length >= 2 && totalWordBits >= 10.5)) {
          tok.category = "novel";
        } else if (!FUNCTION_WORDS.has(tok.clean) && totalWordBits >= 5.5) {
          tok.category = "literary";
        } else {
          tok.category = "ventral";
        }

        const externalDrop = firstEntropy - postEntropy;
        const internalDrop = subPieces.length > 1 ? (firstEntropy - lastSubEntropy) : 0;
        const bestDrop = Math.max(externalDrop, internalDrop * 0.85);
        const mappedDeltaH = 0.62 + Math.tanh(bestDrop / 2.6) * 0.58 + (tok.rhymeMatch ? 0.12 : 0);
        tok.fastMap = +Math.max(0.22, Math.min(1.38, mappedDeltaH)).toFixed(2);

        if (top3AtOnset) {
          tok.topPredsText = top3AtOnset.map((item) => {
            const label = tokenizer.decode([item.id]).replace(/\s+/g, " ").trim() || "⟨newline⟩";
            return `"${label}" (${(item.prob * 100).toFixed(1)}%)`;
          }).join(" · ");
        }
      }

      const elapsed = Math.round(performance.now() - t0);
      state.neuralLatencyMs = elapsed;
      state.neuralVocabSize = vocabSize;

      if (substatus) {
        substatus.textContent = `Exact logits active (${state.neuralModelId}) · Forward pass: ${elapsed} ms across ${seqLen} BPE tokens × ${vocabSize.toLocaleString()} vocab.`;
      }
      setNeuralProgress(false, "", 100);

      recomputeScores();
      renderPoemStage();
      updateTelemetryUI();
    } catch (err) {
      setNeuralProgress(false, "", 0);
      if (substatus) {
        substatus.textContent = "Forward pass error: " + (err && err.message ? err.message : String(err));
      }
    }
  }

  // =========================================================================
  // 12. ATELIER INTEGRATION (1-TAP LOAD & SAVE WITH OFFLINE FALLBACK)
  // =========================================================================
  async function api(url, opts = {}) {
    if (state.bridge && state.bridge.apiFetch) {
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

  function showSaveStatus(text, kind = "ok") {
    const el = $("res-save-status");
    if (!el) return;
    el.hidden = false;
    el.className = `res-save-status${kind === "offline" ? " offline" : (kind === "error" ? " error" : "")}`;
    el.textContent = text;
  }

  function populateAtelierSelect(poems) {
    const sel = $("res-atelier-select");
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = `<option value="">Load from Atelier…</option>`;
    for (const p of poems || []) {
      const opt = document.createElement("option");
      opt.value = p.file;
      opt.textContent = `${p.title || p.file} (${p.words || 0}w)`;
      sel.appendChild(opt);
    }
    if (prev && [...sel.options].some((o) => o.value === prev)) {
      sel.value = prev;
    }
  }

  async function refreshAtelier() {
    const loadLocalList = () => {
      try {
        const cached = JSON.parse(localStorage.getItem(LOCAL_ATELIER_LIST_KEY) || "[]");
        const list = Array.isArray(cached) ? [...cached] : [];
        const byFile = new Map(list.map((p) => [p.file, p]));
        let offlineArr = [];
        try {
          const rawLs = JSON.parse(localStorage.getItem("aza_offline_poems_v1") || "[]");
          if (Array.isArray(rawLs)) offlineArr.push(...rawLs);
        } catch (_) {}
        try {
          if (window.ZoeAndroid && typeof window.ZoeAndroid.getOfflineSyncStore === "function") {
            const rawBr = JSON.parse(window.ZoeAndroid.getOfflineSyncStore("aza_offline_poems_v1") || "[]");
            if (Array.isArray(rawBr)) offlineArr.push(...rawBr);
          }
        } catch (_) {}
        for (const op of offlineArr) {
          if (op && op.file && (op.synced === false || !byFile.has(op.file))) {
            const words = (String(op.body || "").match(/[A-Za-z0-9']+/g) || []).length;
            byFile.set(op.file, { file: op.file, title: op.title, date: op.date, words });
          }
        }
        state.atelierPoems = Array.from(byFile.values());
        populateAtelierSelect(state.atelierPoems);
      } catch (_) {}
    };

    if (isLocalOffline()) {
      loadLocalList();
      return;
    }

    try {
      const data = await api("/api/poems");
      state.atelierPoems = data.poems || [];
      try {
        localStorage.setItem(LOCAL_ATELIER_LIST_KEY, JSON.stringify(state.atelierPoems));
      } catch (_) {}
      populateAtelierSelect(state.atelierPoems);
    } catch (_) {
      loadLocalList();
    }
  }

  async function loadPoemFromAtelier(file) {
    if (!file) return;
    let poem = null;
    if (isLocalOffline()) {
      try {
        poem = JSON.parse(localStorage.getItem(LOCAL_ATELIER_POEM_PREFIX + file) || "null");
      } catch (_) {
        poem = null;
      }
      if (!poem) {
        try {
          const rawLs = JSON.parse(localStorage.getItem("aza_offline_poems_v1") || "[]");
          if (Array.isArray(rawLs)) poem = rawLs.find((p) => p && p.file === file) || null;
        } catch (_) {}
      }
    } else {
      try {
        poem = await api(`/api/poems/${encodeURIComponent(file)}`);
        try {
          localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + file, JSON.stringify(poem));
        } catch (_) {}
      } catch (_) {
        try {
          poem = JSON.parse(localStorage.getItem(LOCAL_ATELIER_POEM_PREFIX + file) || "null");
        } catch (_) {
          poem = null;
        }
      }
    }
    if (!poem || !poem.body) {
      showSaveStatus("Offline — this Atelier poem is not cached locally yet.", "offline");
      return;
    }
    stopPacer();
    state.presetKey = "atelier";
    state.activeFile = poem.file || file;
    state.title = poem.title || file;
    state.subtitle = isLocalOffline()
      ? `Loaded from local Atelier (${file})`
      : `Loaded from /home/droid/poems (${file})`;
    state.rawText = poem.body;
    state.isMeteredHint = poem.body.split(/\r?\n/).filter((l) => l.trim()).length >= 2;
    state.tapTimestamps = [];
    state.liveMeterMultiplier = 1.0;
    parseAndAnalyzePoem(state.rawText, state.isMeteredHint);
    setActiveWord(0, false);
  }

  function saveDraftLocally(title, body) {
    if (window.CreativeStudio && typeof window.CreativeStudio.recordOfflinePoem === "function") {
      const saved = window.CreativeStudio.recordOfflinePoem({
        title,
        body,
        file: state.activeFile || null,
        synced: false,
      });
      if (saved && saved.file) state.activeFile = saved.file;
      return;
    }
    const cleanTitle = String(title || "").trim() || "Resonance Poem";
    const cleanBody = String(body || "");
    const date = new Date().toISOString().slice(0, 10);
    const slug = cleanTitle
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 36) || "resonance-poem";
    const file = state.activeFile || `${date}-${slug}.md`;
    state.activeFile = file;
    const words = (cleanBody.match(/[A-Za-z0-9']+/g) || []).length;
    const poemDetail = { file, title: cleanTitle, body: cleanBody, date, words };
    try {
      localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + file, JSON.stringify(poemDetail));
      const existingList = JSON.parse(localStorage.getItem(LOCAL_ATELIER_LIST_KEY) || "[]");
      const list = (Array.isArray(existingList) ? existingList : []).filter((p) => p.file !== file);
      list.unshift({ file, title: cleanTitle, date, words });
      localStorage.setItem(LOCAL_ATELIER_LIST_KEY, JSON.stringify(list.slice(0, 100)));
      const existing = JSON.parse(localStorage.getItem(LOCAL_DRAFTS_KEY) || "[]");
      const drafts = Array.isArray(existing) ? existing : [];
      drafts.unshift({ title: cleanTitle, body: cleanBody, file, savedAt: new Date().toISOString() });
      localStorage.setItem(LOCAL_DRAFTS_KEY, JSON.stringify(drafts.slice(0, 20)));
      const offlinePoems = JSON.parse(localStorage.getItem("aza_offline_poems_v1") || "[]");
      const arr = (Array.isArray(offlinePoems) ? offlinePoems : []).filter((p) => p && p.file !== file);
      arr.unshift({
        client_id: `poem-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
        file,
        title: cleanTitle,
        body: cleanBody,
        date,
        synced: false,
        updated_at: Date.now(),
      });
      const json = JSON.stringify(arr.slice(0, 100));
      localStorage.setItem("aza_offline_poems_v1", json);
      if (window.ZoeAndroid && typeof window.ZoeAndroid.setOfflineSyncStore === "function") {
        window.ZoeAndroid.setOfflineSyncStore("aza_offline_poems_v1", json);
      }
    } catch (_) {}
  }

  async function saveToAtelier() {
    const title = (state.title || "").trim() || "Resonance Poem";
    const body = (state.rawText || "").trim();
    if (!body) return;

    if (isLocalOffline()) {
      saveDraftLocally(title, body);
      await refreshAtelier();
      if (window.CreativeStudio && typeof window.CreativeStudio.refreshPoems === "function") {
        window.CreativeStudio.refreshPoems();
      }
      showSaveStatus(
        state.bridge?.isOfflineApk?.()
          ? `Saved "${title}" locally on device; tap ⚡ Connect VM to sync to /home/droid/poems`
          : "Offline — saved locally in browser; reconnect to save to /home/droid/poems",
        "offline"
      );
      return;
    }

    const btn = $("res-btn-save-atelier");
    if (btn) btn.disabled = true;
    try {
      const payload = { title, body };
      if (state.activeFile) payload.file = state.activeFile;
      const res = await api("/api/poems", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const savedFile = res.poem?.file || "";
      if (res.poem && savedFile) {
        state.activeFile = savedFile;
        if (window.CreativeStudio && typeof window.CreativeStudio.recordOfflinePoem === "function") {
          window.CreativeStudio.recordOfflinePoem({
            title: res.poem.title || title,
            body: res.poem.body ?? body,
            file: savedFile,
            date: res.poem.date,
            synced: true,
          });
        } else {
          try {
            localStorage.setItem(LOCAL_ATELIER_POEM_PREFIX + savedFile, JSON.stringify(res.poem));
          } catch (_) {}
        }
      }
      showSaveStatus(`Saved "${title}" to /home/droid/poems${savedFile ? ` (${savedFile})` : ""} ✓`, "ok");
      await refreshAtelier();
      if (window.CreativeStudio && typeof window.CreativeStudio.refreshPoems === "function") {
        window.CreativeStudio.refreshPoems();
      }
    } catch (err) {
      const msg = String(err && err.message ? err.message : "");
      const looksNetwork = !navigator.onLine || err instanceof TypeError || /network|failed to fetch|offline/i.test(msg);
      if (looksNetwork) {
        saveDraftLocally(title, body);
        await refreshAtelier();
        if (window.CreativeStudio && typeof window.CreativeStudio.refreshPoems === "function") {
          window.CreativeStudio.refreshPoems();
        }
        showSaveStatus("Offline — saved locally in browser; reconnect to save to /home/droid/poems", "offline");
      } else {
        showSaveStatus(`Save failed: ${msg || "server error"}`, "error");
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // =========================================================================
  // 12B. POETIC FINGERPRINT CARD EXPORT & SHARE-SHEET LOADER
  // =========================================================================
  function escapeXml(val) {
    return String(val == null ? "" : val)
      .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function buildClientFingerprintSvg() {
    const tokens = state.tokens || [];
    const displayTitle = escapeXml((state.title || "Poetic Fingerprint").trim() || "Poetic Fingerprint");
    const linesMap = new Map();
    for (const tok of tokens) {
      if (!linesMap.has(tok.lineIdx)) linesMap.set(tok.lineIdx, []);
      linesMap.get(tok.lineIdx).push(tok);
    }
    const lineCount = linesMap.size;
    const totalWords = tokens.length;
    const totalSyllables = tokens.reduce((acc, t) => acc + (t.syllables || 1), 0);
    const chillCount = tokens.filter((t) => t.isChillPeak).length;
    const novelCount = tokens.filter((t) => t.category === "novel").length;
    const meanR = totalWords ? tokens.reduce((acc, t) => acc + t.resonance, 0) / totalWords : 0;
    const maxR = totalWords ? Math.max(...tokens.map((t) => t.resonance)) : 0;
    const meanA0 = totalWords ? tokens.reduce((acc, t) => acc + (t.bandpass ? t.bandpass.a0 : 0), 0) / totalWords : 0;
    const meanKBand = totalWords ? tokens.reduce((acc, t) => acc + (t.bandpass ? t.bandpass.kBand : 0), 0) / totalWords : 0;

    const refTok = tokens[tokens.length - 1] || tokens[0];
    const bp = refTok && refTok.bandpass ? refTok.bandpass : { pStar: [1], pSoftmax: [1], a0: 1, tauMin: 0.02 };
    const phi = getActiveKlosterPhi();
    const kl = computeKlosterOverProbs(bp.pStar, phi);
    const nProbs = Math.max(1, (bp.pStar || []).filter((v) => v > 1e-7).length);
    const kMax = nProbs > 1 ? nProbs * klosterPhiEval(1 / nProbs, phi) : 0;
    const klNorm = kMax > 0 ? Math.max(0, Math.min(1, kl.value / kMax)) : 0;
    const aTau = (bp.pStar || []).filter((v) => v > 0.15).length;
    let decision = "EXPLORE";
    let decColor = "#c084fc";
    if (aTau === 0 || (aTau === 1 && klNorm > 0.72)) {
      decision = "RECALIBRATE";
      decColor = "#f87171";
    } else if ((aTau === 1 && klNorm <= 0.72) || (aTau >= 2 && klNorm <= 0.55)) {
      decision = "ACT";
      decColor = "#34d399";
    }

    // Build highlighted stanza lines (up to 6 lines)
    let stanzaSvg = "";
    const lineEntries = Array.from(linesMap.entries()).slice(0, 6);
    lineEntries.forEach(([, lineTokens], rowIdx) => {
      let cx = 36;
      const cy = 114 + rowIdx * 31;
      for (const tok of lineTokens) {
        const rawTxt = String(tok.raw || "");
        const wChip = Math.min(140, Math.max(22, rawTxt.length * 7.1 + 14));
        if (cx + wChip > 466) break;
        let fill = "#111a2b";
        let stroke = "#334155";
        let txtFill = "#cbd5e1";
        let dash = "";
        if (tok.isChillPeak) {
          fill = "#422006";
          stroke = "#fbbf24";
          txtFill = "#fef3c7";
        } else if (tok.category === "novel") {
          fill = "#2e1065";
          stroke = "#c084fc";
          txtFill = "#f3e8ff";
          dash = ' stroke-dasharray="3 2"';
        } else if (tok.resonance >= 52) {
          fill = "#172554";
          stroke = "#60a5fa";
          txtFill = "#dbeafe";
        }
        stanzaSvg += `<rect x="${cx.toFixed(1)}" y="${(cy - 14).toFixed(1)}" width="${wChip.toFixed(1)}" height="21" rx="6" fill="${fill}" stroke="${stroke}" stroke-width="1.1"${dash}/>`;
        stanzaSvg += `<text x="${(cx + wChip / 2).toFixed(1)}" y="${cy.toFixed(1)}" fill="${txtFill}" font-family="Georgia,serif" font-size="11.5" text-anchor="middle">${escapeXml(rawTxt)}</text>`;
        cx += wChip + 5;
      }
    });
    if (lineCount > 6) {
      stanzaSvg += `<text x="36" y="302" fill="#8ea0b8" font-family="monospace" font-size="10">+${lineCount - 6} more line(s)</text>`;
    }

    // Inline Goldilocks curve (x: 42..374, y: 472..354)
    const S_star = state.sweetSpot || 6.8;
    const gx0 = 42, gx1 = 374, gy0 = 472, gh = 112;
    const maxS = 11.5;
    let goldPath = "";
    for (let i = 0; i <= 40; i++) {
      const s = (i / 40) * maxS;
      const ratio = s / S_star;
      const g = ratio * Math.exp(1 - ratio);
      const x = gx0 + (s / maxS) * (gx1 - gx0);
      const y = gy0 - g * gh;
      goldPath += `${i === 0 ? "M" : " L"} ${x.toFixed(1)} ${y.toFixed(1)}`;
    }
    const sweetX = gx0 + (Math.min(maxS, S_star) / maxS) * (gx1 - gx0);
    let goldDots = "";
    for (const tok of tokens) {
      const s = Math.min(maxS, tok.surprisal || 0);
      const ratio = s / S_star;
      const g = ratio * Math.exp(1 - ratio);
      const dx = gx0 + (s / maxS) * (gx1 - gx0);
      const dy = gy0 - g * gh;
      const col = tok.isChillPeak ? "#fbbf24" : (tok.category === "novel" ? "#c084fc" : "#60a5fa");
      const rad = tok.isChillPeak ? 4.2 : 2.8;
      goldDots += `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="${rad}" fill="${col}" fill-opacity="0.9"/>`;
    }

    // Inline Bandpass Staircase A_tau(p*) vs Softmax (x: 430..758, y: 472..354)
    const sx0 = 430, sx1 = 758, sy0 = 472, sh = 112;
    const pStar = Array.from(bp.pStar || [1]);
    const pSm = Array.from(bp.pSoftmax || [1]);
    const maxCnt = Math.max(6, Math.round(bp.a0 || 6) + 2);
    const maxP = Math.max(0.32, state.tauMax * 1.15, pSm[0] || 0.3, pStar[0] || 0.3);
    const mkStair = (arr) => {
      const nz = arr.filter((v) => v > 1e-4).sort((a, b) => a - b);
      if (!nz.length) return { line: `M ${sx0} ${sy0} L ${sx1} ${sy0}`, area: "" };
      let cnt = Math.min(maxCnt, nz.length);
      let cy = sy0 - (cnt / maxCnt) * sh;
      let d = `M ${sx0.toFixed(1)} ${cy.toFixed(1)}`;
      for (let i = 0; i < nz.length; i++) {
        const tx = Math.min(sx1, sx0 + (nz[i] / maxP) * (sx1 - sx0));
        d += ` L ${tx.toFixed(1)} ${cy.toFixed(1)}`;
        cnt = Math.min(maxCnt, nz.length - 1 - i);
        cy = sy0 - (cnt / maxCnt) * sh;
        d += ` L ${tx.toFixed(1)} ${cy.toFixed(1)}`;
      }
      d += ` L ${sx1} ${sy0}`;
      return { line: d, area: `M ${sx0} ${sy0} ${d.slice(2)} Z` };
    };
    const stStar = mkStair(pStar);
    const stSm = mkStair(pSm);

    const subText = escapeXml(`${lineCount} lines · ${totalWords} words · ${totalSyllables} syllables`);
    const footerText = escapeXml(`ZOE · AZA POETIC RESONANCE · α=${state.alpha.toFixed(2)} · λ=${state.lambda.toFixed(2)} · τ_max=${state.tauMax.toFixed(2)} · S*=${S_star.toFixed(1)}b`);

    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 520" width="800" height="520" role="img" aria-label="Poetic Fingerprint Card for ${displayTitle}">
  <defs>
    <linearGradient id="fp-bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#05080d"/>
      <stop offset="100%" stop-color="#0b1220"/>
    </linearGradient>
    <linearGradient id="fp-accent" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#22d3ee"/>
      <stop offset="50%" stop-color="#c084fc"/>
      <stop offset="100%" stop-color="#fbbf24"/>
    </linearGradient>
  </defs>
  <rect width="800" height="520" rx="18" fill="url(#fp-bg)" stroke="#1e293b" stroke-width="2"/>
  <rect x="24" y="20" width="752" height="3" rx="1.5" fill="url(#fp-accent)"/>
  <text x="24" y="42" fill="#22d3ee" font-family="monospace" font-size="11" font-weight="bold" letter-spacing="2">POETIC FINGERPRINT</text>
  <text x="24" y="64" fill="#f8fafc" font-family="Georgia,serif" font-size="20" font-weight="bold">${displayTitle}</text>
  <text x="776" y="62" fill="#94a3b8" font-family="monospace" font-size="11" text-anchor="end">${subText}</text>

  <rect x="24" y="80" width="454" height="228" rx="12" fill="#070c16" stroke="#1e293b"/>
  <text x="36" y="96" fill="#94a3b8" font-family="monospace" font-size="10">STANZA RESONANCE · Gold = Chill Peak · Purple = Novel Fast-Map</text>
  ${stanzaSvg}

  <rect x="492" y="80" width="284" height="228" rx="12" fill="#070c16" stroke="#1e293b"/>
  <rect x="506" y="94" width="122" height="58" rx="8" fill="#0d1526" stroke="#1e293b"/>
  <text x="516" y="111" fill="#8ea0b8" font-family="monospace" font-size="10">PEAK R_t</text>
  <text x="516" y="136" fill="#fbbf24" font-family="monospace" font-size="20" font-weight="bold">${maxR.toFixed(1)}</text>
  <rect x="640" y="94" width="122" height="58" rx="8" fill="#0d1526" stroke="#1e293b"/>
  <text x="650" y="111" fill="#8ea0b8" font-family="monospace" font-size="10">CHILL PEAKS</text>
  <text x="650" y="136" fill="#34d399" font-family="monospace" font-size="20" font-weight="bold">${chillCount}</text>

  <rect x="506" y="164" width="122" height="58" rx="8" fill="#0d1526" stroke="#1e293b"/>
  <text x="516" y="181" fill="#8ea0b8" font-family="monospace" font-size="10">A0(p*) / K_band</text>
  <text x="516" y="206" fill="#38bdf8" font-family="monospace" font-size="15" font-weight="bold">${meanA0.toFixed(1)} · ${meanKBand.toFixed(2)}</text>
  <rect x="640" y="164" width="122" height="58" rx="8" fill="#0d1526" stroke="#1e293b"/>
  <text x="650" y="181" fill="#8ea0b8" font-family="monospace" font-size="10">MEAN R_t / NOVEL</text>
  <text x="650" y="206" fill="#c084fc" font-family="monospace" font-size="15" font-weight="bold">${meanR.toFixed(1)} · ${novelCount}</text>

  <rect x="506" y="234" width="256" height="60" rx="8" fill="#0d1526" stroke="#1e293b"/>
  <text x="516" y="252" fill="#8ea0b8" font-family="monospace" font-size="10">KLOSTER K_${escapeXml(phi)}(p*) · AUTONOMY</text>
  <text x="516" y="276" fill="#22d3ee" font-family="monospace" font-size="16" font-weight="bold">${kl.value.toFixed(3)}</text>
  <text x="750" y="276" fill="${decColor}" font-family="monospace" font-size="13" font-weight="bold" text-anchor="end">${escapeXml(decision)}</text>

  <rect x="24" y="320" width="368" height="172" rx="12" fill="#070c16" stroke="#1e293b"/>
  <text x="36" y="338" fill="#94a3b8" font-family="monospace" font-size="10">GOLDILOCKS N400 CURVE (S* = ${S_star.toFixed(1)}b)</text>
  <path d="M ${gx0} 352 L ${gx0} ${gy0} L ${gx1} ${gy0}" fill="none" stroke="#334155" stroke-width="1.2"/>
  <line x1="${sweetX.toFixed(1)}" y1="354" x2="${sweetX.toFixed(1)}" y2="${gy0}" stroke="#60a5fa" stroke-width="1" stroke-dasharray="3 3"/>
  <path d="${goldPath}" fill="none" stroke="#3b82f6" stroke-width="2.2"/>
  ${goldDots}

  <rect x="408" y="320" width="368" height="172" rx="12" fill="#070c16" stroke="#1e293b"/>
  <text x="420" y="338" fill="#94a3b8" font-family="monospace" font-size="10">BANDPASS STAIRCASE A_τ(p*) vs SOFTMAX</text>
  <path d="M ${sx0} 352 L ${sx0} ${sy0} L ${sx1} ${sy0}" fill="none" stroke="#334155" stroke-width="1.2"/>
  <path d="${stSm.line}" fill="none" stroke="#64748b" stroke-width="1.4" stroke-dasharray="3 3"/>
  <path d="${stStar.area}" fill="#22d3ee" fill-opacity="0.16"/>
  <path d="${stStar.line}" fill="none" stroke="#38bdf8" stroke-width="2.1"/>

  <text x="24" y="508" fill="#64748b" font-family="monospace" font-size="10">${footerText}</text>
</svg>`;
  }

  function showFingerprintModal(svg, filename, metaText) {
    const modal = $("res-fingerprint-modal");
    const preview = $("res-fingerprint-preview");
    const meta = $("res-fingerprint-meta");
    const dl = $("res-fingerprint-download");
    if (preview) preview.innerHTML = svg;
    if (meta) meta.textContent = metaText || "800×520 Dark AMOLED SVG";
    if (dl) {
      if (state.fingerprintBlobUrl) {
        try { URL.revokeObjectURL(state.fingerprintBlobUrl); } catch (_) {}
        state.fingerprintBlobUrl = null;
      }
      dl.setAttribute("download", filename || "poetic-fingerprint.svg");
      try {
        const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
        state.fingerprintBlobUrl = URL.createObjectURL(blob);
        dl.href = state.fingerprintBlobUrl;
      } catch (_) {
        dl.href = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
      }
    }
    if (modal) modal.classList.add("open");
  }

  async function exportFingerprintCard() {
    const slug = (state.title || "poetic-fingerprint")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 40) || "poetic-fingerprint";
    const fallbackName = `${slug}-fingerprint.svg`;

    if (isLocalOffline()) {
      const svg = buildClientFingerprintSvg();
      showFingerprintModal(svg, fallbackName, "Offline Card (800×520 SVG) · Ready to download");
      return;
    }

    const btn = $("res-btn-export-fingerprint");
    if (btn) btn.disabled = true;
    try {
      const res = await api("/api/zoe/resonance/fingerprint", {
        method: "POST",
        body: JSON.stringify({
          text: state.rawText,
          title: state.title,
          alpha: state.alpha,
          lam: state.lambda,
          tau_max: state.tauMax,
          phi: getActiveKlosterPhi(),
          sweet_spot: state.sweetSpot,
          voice_gain: state.voiceGain,
          tau_min_rho: state.tauMinRho,
          closed_loop: state.closedLoopTrajectory,
          is_metered: state.isMeteredHint,
          save_to_pictures: true,
        }),
      });
      const svg = res?.svg || buildClientFingerprintSvg();
      const fname = res?.filename || fallbackName;
      let metaMsg = "800×520 Dark AMOLED SVG";
      if (res?.saved_pictures_path) {
        metaMsg = `Saved to Pictures: ${res.saved_pictures_path}`;
        if (typeof window.azaToast === "function") {
          window.azaToast(`Fingerprint saved to ${res.saved_pictures_path}`, { kind: "ok" });
        }
      } else if (res?.saved_path) {
        metaMsg = `Saved on VM: ${res.saved_path}`;
        if (typeof window.azaToast === "function") {
          window.azaToast(`Fingerprint saved to ${res.saved_path}`, { kind: "ok" });
        }
      }
      showFingerprintModal(svg, fname, metaMsg);
    } catch (_) {
      const svg = buildClientFingerprintSvg();
      showFingerprintModal(svg, fallbackName, "Local SVG fallback · Ready to download");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function loadSharedText(text, title = "Shared Poem") {
    const cleanBody = String(text || "").trim();
    if (!cleanBody) return;
    stopPacer();
    state.presetKey = "shared";
    state.activeFile = null;
    state.title = String(title || "").trim() || "Shared Poem";
    state.subtitle = "Shared text · Live subword, N400 surprisal & Bandpass p*";
    state.rawText = cleanBody;
    state.isMeteredHint = cleanBody.split(/\r?\n/).filter((l) => l.trim()).length >= 2;
    state.tapTimestamps = [];
    state.liveMeterMultiplier = 1.0;
    parseAndAnalyzePoem(state.rawText, state.isMeteredHint);
    setActiveWord(0, false);
    showSaveStatus("Shared text loaded — tap ✍ Save to Atelier to keep it.", "ok");
  }

  // =========================================================================
  // 13. MODE SWITCHING, PRESETS & EVENT BINDINGS
  // =========================================================================
  function switchMode(newMode) {
    state.mode = newMode;
    const tabPacer = $("res-tab-pacer");
    const tabMic = $("res-tab-mic");
    const ctrlPacer = $("res-controls-pacer");
    const ctrlMic = $("res-controls-mic");

    if (newMode === "pacer") {
      if (tabPacer) tabPacer.className = "res-mode-btn active";
      if (tabMic) tabMic.className = "res-mode-btn";
      if (ctrlPacer) ctrlPacer.hidden = false;
      if (ctrlMic) ctrlMic.hidden = true;
    } else {
      stopPacer();
      if (tabMic) tabMic.className = "res-mode-btn active-mic";
      if (tabPacer) tabPacer.className = "res-mode-btn";
      if (ctrlMic) ctrlMic.hidden = false;
      if (ctrlPacer) ctrlPacer.hidden = true;
    }
  }

  function loadPreset(key) {
    const p = PRESETS[key];
    if (!p) return;
    stopPacer();
    state.presetKey = key;
    state.activeFile = null;
    state.title = p.title;
    state.subtitle = p.subtitle;
    state.rawText = p.text;
    state.isMeteredHint = p.isMetered;
    state.tapTimestamps = [];
    state.liveMeterMultiplier = 1.0;
    parseAndAnalyzePoem(state.rawText, state.isMeteredHint);
    setActiveWord(0, false);
  }

  function bindEvents() {
    $("res-btn-load-neural")?.addEventListener("click", loadAndRunNeuralModel);
    $("res-neural-model-select")?.addEventListener("change", () => {
      if (state.neuralActive && $("res-label-load-neural")) {
        $("res-label-load-neural").textContent = "Switch & Load Model";
      }
    });

    $("res-tab-pacer")?.addEventListener("click", () => switchMode("pacer"));
    $("res-tab-mic")?.addEventListener("click", () => switchMode("mic"));

    $("res-preset-select")?.addEventListener("change", (e) => {
      loadPreset(e.target.value);
    });

    $("res-atelier-select")?.addEventListener("change", (e) => {
      const file = e.target.value;
      if (file) {
        loadPoemFromAtelier(file);
        e.target.value = "";
      }
    });

    $("res-btn-save-atelier")?.addEventListener("click", saveToAtelier);
    $("res-btn-export-fingerprint")?.addEventListener("click", exportFingerprintCard);
    const fpModal = $("res-fingerprint-modal");
    $("res-fingerprint-close")?.addEventListener("click", () => fpModal?.classList.remove("open"));
    fpModal?.addEventListener("click", (e) => {
      if (e.target === fpModal) fpModal.classList.remove("open");
    });
    $("res-btn-play-pause")?.addEventListener("click", togglePacer);
    $("res-btn-tap-beat")?.addEventListener("click", handleBeatTap);

    $("res-btn-prev")?.addEventListener("click", () => {
      stopPacer();
      setActiveWord(state.currentIndex - 1, true);
    });
    $("res-btn-next")?.addEventListener("click", () => {
      stopPacer();
      setActiveWord(state.currentIndex + 1, true);
    });
    $("res-btn-reset")?.addEventListener("click", () => {
      stopPacer();
      state.tapTimestamps = [];
      state.liveMeterMultiplier = 1.0;
      recomputeScores();
      setActiveWord(0, false);
    });

    $("res-btn-toggle-chime")?.addEventListener("click", () => {
      state.chimeEnabled = !state.chimeEnabled;
      if ($("res-label-chime")) $("res-label-chime").textContent = state.chimeEnabled ? "Chime On" : "Muted";
      const btn = $("res-btn-toggle-chime");
      if (btn) btn.className = state.chimeEnabled ? "pill-btn green" : "pill-btn";
      const icon = $("res-icon-chime");
      if (icon) {
        icon.innerHTML = state.chimeEnabled
          ? `<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><path d="M15.54 8.46a5 5 0 0 1 0 7.07"></path><path d="M19.07 4.93a10 10 0 0 1 0 14.14"></path>`
          : `<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><line x1="23" y1="9" x2="17" y2="15"></line><line x1="17" y1="9" x2="23" y2="15"></line>`;
      }
    });

    $("res-chk-speak")?.addEventListener("change", (e) => {
      state.speakAloud = e.target.checked;
      if (!state.speakAloud && "speechSynthesis" in window) {
        try { window.speechSynthesis.cancel(); } catch (_) {}
      }
    });

    $("res-slider-wpm")?.addEventListener("input", (e) => {
      state.wpm = Number(e.target.value);
      if ($("res-val-wpm")) $("res-val-wpm").textContent = state.wpm + " wpm";
    });

    $("res-slider-sweet-spot")?.addEventListener("input", (e) => {
      state.sweetSpot = Number(e.target.value);
      if ($("res-val-sweet-spot")) $("res-val-sweet-spot").textContent = state.sweetSpot.toFixed(1) + "b";
      recomputeScores();
      renderPoemStage();
      updateTelemetryUI();
    });

    $("res-slider-voice-gain")?.addEventListener("input", (e) => {
      state.voiceGain = Number(e.target.value);
      if ($("res-val-voice-gain")) $("res-val-voice-gain").textContent = state.voiceGain.toFixed(2);
      recomputeScores();
      renderPoemStage();
      updateTelemetryUI();
    });

    $("res-slider-alpha")?.addEventListener("input", (e) => {
      state.alpha = Number(e.target.value);
      if ($("res-val-alpha")) $("res-val-alpha").textContent = state.alpha.toFixed(2);
      recomputeScores();
      updateTelemetryUI();
    });

    $("res-slider-lambda")?.addEventListener("input", (e) => {
      state.lambda = Number(e.target.value);
      if ($("res-val-lambda")) $("res-val-lambda").textContent = state.lambda.toFixed(2);
      recomputeScores();
      updateTelemetryUI();
    });

    $("res-slider-tau-max")?.addEventListener("input", (e) => {
      state.tauMax = Number(e.target.value);
      if ($("res-val-tau-max")) $("res-val-tau-max").textContent = state.tauMax.toFixed(2);
      recomputeScores();
      updateTelemetryUI();
    });

    $("res-chk-closed-loop")?.addEventListener("change", (e) => {
      state.closedLoopTrajectory = e.target.checked;
      recomputeScores();
      updateTelemetryUI();
    });

    $("res-btn-sample-bandpass")?.addEventListener("click", () => {
      ensureAudioContext();
      stopPacer();
      const lastTok = state.tokens[state.tokens.length - 1];
      let sampledWord = "";

      if (state.neuralActive && state.tokenizer && lastTok && lastTok.nextLogitsDesc && lastTok.nextTokenIds) {
        const bpNext = solveBandpassKKT(lastTok.nextLogitsDesc, state.alpha, state.lambda, state.tauMax);
        let r = Math.random();
        let chosenSlot = 0;
        for (let k = 0; k < Math.min(12, bpNext.pStar.length); k++) {
          r -= bpNext.pStar[k];
          if (r <= 0) {
            chosenSlot = k;
            break;
          }
        }
        const rawPiece = state.tokenizer.decode([lastTok.nextTokenIds[chosenSlot] || lastTok.nextTokenIds[0]]).trim();
        sampledWord = rawPiece.replace(/^[^a-zA-Z']+/, "") || CURATED_BANDPASS_BANK[state.tokens.length % CURATED_BANDPASS_BANK.length];
      } else {
        const qSynth = buildSyntheticZipfLogits(lastTok || { surprisal: 6.2, category: "literary" });
        const bpSynth = solveBandpassKKT(qSynth, state.alpha, state.lambda, state.tauMax);
        let r = Math.random();
        let idxPick = 0;
        for (let k = 0; k < Math.min(CURATED_BANDPASS_BANK.length, bpSynth.pStar.length); k++) {
          r -= bpSynth.pStar[k];
          if (r <= 0) {
            idxPick = k;
            break;
          }
        }
        sampledWord = CURATED_BANDPASS_BANK[(idxPick + state.tokens.length) % CURATED_BANDPASS_BANK.length];
      }

      const lines = state.rawText.trim().split(/\r?\n/);
      const lastLineWords = lines[lines.length - 1].trim().split(/\s+/).length;
      if (lastLineWords >= 6) {
        lines.push(sampledWord.charAt(0).toUpperCase() + sampledWord.slice(1));
      } else {
        lines[lines.length - 1] = lines[lines.length - 1].replace(/[.]+$/, ",") + " " + sampledWord;
      }
      state.rawText = lines.join("\n");
      parseAndAnalyzePoem(state.rawText, true);
      setActiveWord(state.tokens.length - 1, true);
    });

    $("res-btn-toggle-mic")?.addEventListener("click", toggleMicrophone);
    $("res-chk-freespeak")?.addEventListener("change", (e) => {
      state.freeSpeak = e.target.checked;
    });

    // Trajectory canvas interactive tap/click token selection
    $("res-trajectory-canvas")?.addEventListener("click", (e) => {
      if (!state.trajPoints.length) return;
      const canvas = $("res-trajectory-canvas");
      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      let bestIdx = 0;
      let bestDist = Infinity;
      for (const pt of state.trajPoints) {
        const d = Math.abs(pt.x - px);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = pt.idx;
        }
      }
      stopPacer();
      setActiveWord(bestIdx, true);
    });

    // Custom Poem Editor Modal
    const modal = $("res-editor-modal");
    const openModal = () => {
      stopPacer();
      if ($("res-input-custom-title")) $("res-input-custom-title").value = state.title;
      if ($("res-input-custom-body")) $("res-input-custom-body").value = state.rawText;
      if (modal) modal.classList.add("open");
    };
    const closeModal = () => {
      if (modal) modal.classList.remove("open");
    };

    $("res-btn-open-editor")?.addEventListener("click", openModal);
    $("res-btn-close-editor")?.addEventListener("click", closeModal);
    $("res-btn-cancel-editor")?.addEventListener("click", closeModal);
    modal?.addEventListener("click", (e) => {
      if (e.target === modal) closeModal();
    });
    $("res-btn-apply-custom-poem")?.addEventListener("click", () => {
      const titleVal = ($("res-input-custom-title")?.value || "").trim() || "Custom Poem";
      const bodyVal = ($("res-input-custom-body")?.value || "").trim();
      if (bodyVal) {
        state.activeFile = null;
        state.title = titleVal;
        state.subtitle = "Custom poem · Live subword, N400 surprisal & prosody tracking";
        state.rawText = bodyVal;
        state.isMeteredHint = bodyVal.split(/\r?\n/).filter((l) => l.trim()).length >= 2;
        parseAndAnalyzePoem(state.rawText, state.isMeteredHint);
        setActiveWord(0, false);
      }
      closeModal();
    });

    // Keyboard shortcuts (strictly gated to Resonance view)
    window.addEventListener("keydown", (e) => {
      if (!state.inZoeMode || state.activeSubtab !== "resonance") return;
      if (modal && modal.classList.contains("open")) return;
      const fpModalEl = $("res-fingerprint-modal");
      if (fpModalEl && fpModalEl.classList.contains("open")) {
        if (e.key === "Escape") fpModalEl.classList.remove("open");
        return;
      }
      const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : "";
      if (tag === "input" || tag === "textarea" || tag === "select") return;

      if (e.code === "Space") {
        e.preventDefault();
        handleBeatTap();
      } else if (e.code === "ArrowRight") {
        e.preventDefault();
        stopPacer();
        setActiveWord(state.currentIndex + 1, true);
      } else if (e.code === "ArrowLeft") {
        e.preventDefault();
        stopPacer();
        setActiveWord(state.currentIndex - 1, true);
      }
    });

    window.addEventListener("resize", () => {
      if (isResonanceVisible()) renderTrajectoryCanvas();
    });
    document.addEventListener("visibilitychange", syncLifecycle);
  }

  // =========================================================================
  // 14. LIFECYCLE BRIDGE FOR CreativeStudio
  // =========================================================================
  function init(bridge) {
    if (state.initialized) return;
    state.initialized = true;
    state.bridge = bridge || {};
    bindEvents();
    loadPreset("coined");
    checkWebGpuSupport();
    refreshAtelier();
    syncLifecycle();
  }

  function onModeChange(mode) {
    state.inZoeMode = mode === "zoe";
    if (state.inZoeMode && state.activeSubtab === "resonance") {
      refreshAtelier();
    }
    syncLifecycle();
  }

  function onSubtabChange(tab) {
    state.activeSubtab = tab;
    if (state.inZoeMode && tab === "resonance") {
      refreshAtelier();
    }
    syncLifecycle();
  }

  function refreshKloster() {
    if (state.tokens.length) {
      renderBandpassPanel(state.tokens[state.currentIndex]);
    }
  }

  window.ResonanceStudio = {
    init,
    onModeChange,
    onSubtabChange,
    onVisibilityChange: syncLifecycle,
    refreshKloster,
    refreshAtelier,
    loadSharedText,
    buildClientFingerprintSvg,
    teardown,
    solveBandpassKKT,
    computeKlosterOverProbs,
    getWebGpuInfo: () => ({ ...state.webgpuInfo }),
  };
})();
