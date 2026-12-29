/* VIDEO EDITOR GUY — Interactive Web NLE Studio Controller */

(() => {
  const state = {
    catalog: null,
    media: [],
    projects: [],
    project: null,
    selectedClipId: null,
    monitorMode: "live", // 'live' | 'master' | 'compare'
    masterVideoUrl: null,
    contactSheetUrl: null,
    comparisonUrl: null,
    playheadSec: 0,
    pxPerSec: 76,
    saveTimer: null,
    undoStack: [],
    redoStack: [],
    dragClipIdx: null,
  };

  function pushHistory() {
    if (!state.project) return;
    state.undoStack.push(JSON.stringify(state.project));
    if (state.undoStack.length > 40) state.undoStack.shift();
    state.redoStack = [];
  }

  function undoEdit() {
    if (!state.undoStack.length || !state.project) return toast("Nothing to undo", "info");
    state.redoStack.push(JSON.stringify(state.project));
    state.project = JSON.parse(state.undoStack.pop());
    syncUIFromProject();
    scheduleSaveProject();
    toast("Undid last edit", "info");
  }

  function redoEdit() {
    if (!state.redoStack.length || !state.project) return toast("Nothing to redo", "info");
    state.undoStack.push(JSON.stringify(state.project));
    state.project = JSON.parse(state.redoStack.pop());
    syncUIFromProject();
    scheduleSaveProject();
    toast("Redid edit", "info");
  }

  const $ = (id) => document.getElementById(id);

  // --- Utilities ---
  function toast(msg, kind = "info") {
    const box = $("toast-container");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  function formatSMPTE(sec, fps = 30) {
    sec = Math.max(0, Number(sec) || 0);
    const hrs = Math.floor(sec / 3600);
    const mins = Math.floor((sec % 3600) / 60);
    const s = Math.floor(sec % 60);
    const f = Math.floor((sec % 1) * fps);
    return [hrs, mins, s, f].map((v) => String(v).padStart(2, "0")).join(":");
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const err = await res.json();
        msg = err.detail || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  function scheduleSaveProject() {
    if (!state.project) return;
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(async () => {
      try {
        const data = await api(`/api/projects/${state.project.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(state.project),
        });
        renderEditorialHealth(data.editorial_health || []);
      } catch (e) {
        console.error("Save failed", e);
      }
    }, 350);
  }

  function totalTimelineDuration() {
    if (!state.project || !state.project.video_clips.length) return 0;
    return state.project.video_clips.reduce((acc, c, idx) => {
      const d = clipEffectiveDuration(c);
      const overlap = idx > 0 && c.transition_in && c.transition_in !== "none" ? Math.min(c.transition_duration || 0.35, d * 0.4) : 0;
      return acc + Math.max(0.2, d - overlap);
    }, 0);
  }

  function clipEffectiveDuration(c) {
    const raw = c.trim_end != null ? Math.max(0.2, c.trim_end - (c.trim_start || 0)) : Math.max(0.5, c.duration || 3.0);
    return raw / Math.max(0.2, c.speed || 1.0);
  }

  // --- Initial Boot ---
  async function boot() {
    try {
      const health = await api("/api/health");
      state.catalog = health.catalog;
      populateStaticCatalogs();
      await refreshMedia();
      await refreshProjects();

      if (!state.projects.length) {
        await loadDemoAndCreateStarter();
      } else {
        await openProject(state.projects[0].id);
      }

      appendChat(
        "assistant",
        "Kiran online. Load footage or tell me your creative brief — I handle Premiere Pro timelines, J/L cuts, Lumetri grades, CapCut viral captions, silence cuts, beat-sync edits, and Forensic EBU R128 QC."
      );
    } catch (err) {
      toast(`Studio init error: ${err.message}`, "err");
    }
  }

  async function loadDemoAndCreateStarter() {
    await api("/api/media/demo-pack", { method: "POST" });
    await refreshMedia();
    const created = await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ template: "viral_short_9x16", name: "Viral 9:16 Showcase" }),
    });
    await refreshProjects();
    applyLoadedProject(created.project, created.editorial_health);
    toast("Demo Media Pack & Viral 9:16 Template ready!", "ok");
  }

  // --- Static Catalog Builders ---
  function populateStaticCatalogs() {
    // Templates
    const tList = $("templates-list");
    tList.innerHTML = "";
    state.catalog.templates.forEach((tpl) => {
      const card = document.createElement("button");
      card.className = "studio-card";
      card.innerHTML = `
        <div class="studio-card-top">
          <span class="studio-card-title">${tpl.name}</span>
          <span class="tag-badge">${tpl.aspect_ratio}</span>
        </div>
        <div class="studio-card-desc">${tpl.description}</div>
      `;
      card.onclick = async () => {
        try {
          const res = await api("/api/projects", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ template: tpl.key, name: tpl.name }),
          });
          await refreshMedia();
          await refreshProjects();
          applyLoadedProject(res.project, res.editorial_health);
          toast(`Loaded template: ${tpl.name}`, "ok");
        } catch (e) {
          toast(e.message, "err");
        }
      };
      tList.appendChild(card);
    });

    // LUTs
    const lList = $("luts-list");
    lList.innerHTML = "";
    state.catalog.color_presets.forEach((lut) => {
      const card = document.createElement("div");
      card.className = "lut-card";
      card.dataset.lutKey = lut.key;
      card.innerHTML = `
        <div class="lut-swatch" style="filter:${lut.css === "none" ? "none" : lut.css}"></div>
        <div class="lut-name">${lut.label}</div>
        <div class="lut-cat">${lut.category}</div>
      `;
      card.onclick = () => {
        if (!state.project) return;
        state.project.global_color.preset = lut.key;
        syncUIFromProject();
        scheduleSaveProject();
        toast(`Applied LUT: ${lut.label}`, "ok");
      };
      lList.appendChild(card);
    });

    // Transitions (Dock + Inspector select)
    const trList = $("transitions-list");
    const trSel = $("insp-transition");
    trList.innerHTML = "";
    trSel.innerHTML = `<option value="none">None (Hard Cut)</option>`;
    state.catalog.transitions.forEach((tr) => {
      const opt = document.createElement("option");
      opt.value = tr;
      opt.textContent = tr;
      trSel.appendChild(opt);

      const chip = document.createElement("button");
      chip.className = "trans-chip";
      chip.textContent = tr;
      chip.onclick = () => {
        const clip = getSelectedClip();
        if (!clip) return toast("Select a V1 clip first.", "err");
        clip.transition_in = tr;
        clip.transition_duration = clip.transition_duration || 0.35;
        syncUIFromProject();
        scheduleSaveProject();
        toast(`Transition '${tr}' set on ${clip.name}`, "ok");
      };
      trList.appendChild(chip);
    });

    // Caption Fonts & Kinetic Effects dropdowns
    const fSel = $("cap-font-select");
    if (fSel) {
      fSel.innerHTML = `<option value="">Style Default Font</option>`;
      (state.catalog.caption_fonts || []).forEach((f) => {
        const opt = document.createElement("option");
        opt.value = f.family;
        opt.textContent = `${f.label} [${f.category}]`;
        fSel.appendChild(opt);
      });
    }
    const eSel = $("cap-effect-select");
    if (eSel) {
      eSel.innerHTML = `<option value="">Style Default Effect</option>`;
      (state.catalog.caption_effects || []).forEach((fx) => {
        const opt = document.createElement("option");
        opt.value = fx.key;
        opt.textContent = fx.label;
        eSel.appendChild(opt);
      });
    }

    // Caption Styles (13 Trendy Presets)
    const cList = $("caption-styles-list");
    cList.innerHTML = "";
    state.catalog.caption_styles.forEach((st) => {
      const card = document.createElement("button");
      card.className = "studio-card";
      card.dataset.capStyle = st.key;
      card.innerHTML = `
        <div class="studio-card-top">
          <span class="studio-card-title">${st.label}</span>
          <span class="tag-badge" style="color:${st.highlight}">${st.font}</span>
        </div>
        <div class="studio-card-desc">${st.description}</div>
      `;
      card.onclick = () => {
        if (!state.project) return;
        pushHistory();
        state.project.captions.enabled = true;
        state.project.captions.style = st.key;
        state.project.captions.font_family = st.font;
        state.project.captions.highlight_color = st.highlight;
        state.project.captions.primary_color = st.primary;
        state.project.captions.outline_color = st.outline;
        state.project.captions.animation = st.animation;
        state.project.captions.uppercase = st.uppercase;
        syncUIFromProject();
        scheduleSaveProject();
        toast(`Caption style: ${st.label} (${st.font})`, "ok");
      };
      cList.appendChild(card);
    });
  }

  // --- Media Bin ---
  async function refreshMedia() {
    const data = await api("/api/media");
    state.media = data.items || [];
    const grid = $("media-bin-grid");
    grid.innerHTML = "";
    if (!state.media.length) {
      grid.innerHTML = `<div class="pane-hint" style="grid-column:span 2">No media yet. Upload files or click <b>Demo Pack</b>.</div>`;
      return;
    }
    state.media.forEach((m) => {
      const card = document.createElement("div");
      card.className = "media-card";
      const btns = m.kind === "audio"
        ? `<button class="media-add-btn" data-act="a2">+ Add to A2 Music</button>`
        : `<div style="display:flex;gap:4px;"><button class="media-add-btn" data-act="v1">+ V1</button><button class="media-add-btn" data-act="broll" style="color:var(--amber);">+ B-Roll</button></div>`;
      card.innerHTML = `
        <img class="media-thumb" src="/api/media/thumb/${m.id}" alt="${m.name}" />
        <div class="media-info">
          <div class="media-title" title="${m.name}">${m.name}</div>
          <div class="media-meta"><span>${m.kind.toUpperCase()}</span><span>${m.duration.toFixed(1)}s</span></div>
          ${btns}
        </div>
      `;
      card.querySelectorAll(".media-add-btn").forEach((b) => {
        b.onclick = () => {
          if (b.dataset.act === "broll") addBRollToTimeline(m);
          else addMediaToTimeline(m);
        };
      });
      grid.appendChild(card);
    });
  }

  function addBRollToTimeline(m) {
    if (!state.project) return;
    pushHistory();
    const st = Number(Math.max(0.2, state.playheadSec).toFixed(2));
    const en = Number((st + Math.min(3.2, Math.max(1.5, m.duration || 3.0))).toFixed(2));
    state.project.overlays.push({
      id: `ov_${Math.random().toString(16).slice(2, 10)}`,
      kind: "broll",
      content: m.name.replace(/\.[^.]+$/, ""),
      subtext: "Full-Frame Cutaway",
      source: m.path,
      start: st,
      end: en,
      position: "center",
      scale: 1.0,
      opacity: 1.0,
      font_size: 36,
      text_color: "#FFFFFF",
      box_color: "#0D1117",
      accent_color: "#F59E0B",
      border_width: 0,
      fade_duration: 0.25,
      animation: "fade",
    });
    syncUIFromProject();
    scheduleSaveProject();
    toast(`Added Full-Frame V2 B-Roll '${m.name}' (${st}s–${en}s) over A1 dialogue!`, "ok");
  }

  function addMediaToTimeline(m) {
    if (!state.project) return;
    if (m.kind === "audio") {
      state.project.audio_tracks.push({
        id: `aud_${Math.random().toString(16).slice(2, 10)}`,
        name: m.name,
        role: "music",
        source: m.path,
        start_offset: 0,
        trim_start: 0,
        trim_end: null,
        volume: 0.3,
        loop: true,
        fade_in: 0.4,
        fade_out: 1.0,
        duck_under_dialogue: true,
        mute: false,
      });
      toast(`Added ${m.name} to A2 Music`, "ok");
    } else {
      const clip = {
        id: `clip_${Math.random().toString(16).slice(2, 10)}`,
        name: m.name.replace(/\.[^.]+$/, ""),
        source: m.path,
        clip_type: m.kind === "image" ? "image" : "video",
        trim_start: 0,
        trim_end: m.kind === "image" ? 3.0 : Math.min(m.duration || 3.5, 6.0),
        duration: m.kind === "image" ? 3.0 : Math.min(m.duration || 3.5, 6.0),
        speed: 1.0,
        reverse: false,
        speed_ramps: [],
        transition_in: state.project.video_clips.length ? "smoothleft" : "none",
        transition_duration: 0.35,
        transform: { scale: 1, pos_x: 0, pos_y: 0, rotation: 0, opacity: 1, ken_burns: "none", ken_burns_amount: 0.12, scale_keyframes: [], x_keyframes: [], y_keyframes: [], opacity_keyframes: [] },
        color: { preset: "none", exposure: 0, contrast: 1, saturation: 1, temperature: 0, tint: 0, gamma: 1, highlights: 0, shadows: 0, vignette: 0, sharpen: 0, grain: 0 },
        chroma_key: { enabled: false, color: "#00FF00", similarity: 0.28, blend: 0.12, background_color: "#11161D" },
        audio: { volume: 1, mute: false, fade_in: 0, fade_out: 0, j_cut_offset: 0, l_cut_offset: 0, denoise: false, eq_low_db: 0, eq_mid_db: 0, eq_high_db: 0 },
      };
      state.project.video_clips.push(clip);
      state.selectedClipId = clip.id;
      toast(`Added ${m.name} to V1`, "ok");
    }
    syncUIFromProject();
    scheduleSaveProject();
  }

  // --- Projects ---
  async function refreshProjects() {
    const data = await api("/api/projects");
    state.projects = data.projects || [];
    const sel = $("project-select");
    sel.innerHTML = "";
    state.projects.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = `${p.name} (${p.aspect_ratio})`;
      if (state.project && state.project.id === p.id) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  async function openProject(id) {
    const data = await api(`/api/projects/${id}`);
    applyLoadedProject(data.project, data.editorial_health);
  }

  function applyLoadedProject(proj, health = []) {
    state.project = proj;
    const firstVid = proj.video_clips.find((c) => c.clip_type === "video");
    state.selectedClipId = firstVid ? firstVid.id : (proj.video_clips[0]?.id || null);
    if (proj.last_render_path) {
      const fname = proj.last_render_path.split("/").pop();
      state.masterVideoUrl = `/api/renders/${fname}`;
    } else {
      state.masterVideoUrl = null;
    }
    syncUIFromProject();
    renderEditorialHealth(health);
    if (proj.last_qc_report) renderQCReport(proj.last_qc_report);
    refreshProjects();
  }

  function getSelectedClip() {
    if (!state.project || !state.selectedClipId) return null;
    return state.project.video_clips.find((c) => c.id === state.selectedClipId) || null;
  }

  // --- Master UI Sync ---
  function syncUIFromProject() {
    const p = state.project;
    if (!p) return;

    $("project-name-input").value = p.name;
    document.querySelectorAll(".aspect-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.aspect === p.aspect_ratio);
    });

    // Viewport aspect class
    const frame = $("viewport-frame");
    frame.className = "viewport-frame ratio-" + p.aspect_ratio.replace(":", "-");
    $("monitor-res-badge").textContent = `${p.width}×${p.height} • ${p.fps}fps • ${p.aspect_ratio}`;

    // LUT active highlight
    document.querySelectorAll(".lut-card").forEach((el) => {
      el.classList.toggle("active", el.dataset.lutKey === (p.global_color?.preset || "none"));
    });

    // Captions controls
    $("cap-enabled-toggle").checked = !!p.captions?.enabled;
    document.querySelectorAll("#caption-styles-list .studio-card").forEach((el) => {
      el.classList.toggle("active", el.dataset.capStyle === p.captions?.style);
    });

    // Global Color sliders
    const gc = p.global_color || {};
    const bindVal = (id, v) => {
      $(`col-${id}`).value = v;
      $(`val-${id}`).textContent = Number(v).toFixed(2);
    };
    bindVal("exposure", gc.exposure ?? 0);
    bindVal("contrast", gc.contrast ?? 1);
    bindVal("saturation", gc.saturation ?? 1);
    bindVal("temperature", gc.temperature ?? 0);
    bindVal("vignette", gc.vignette ?? 0);
    bindVal("sharpen", gc.sharpen ?? 0);
    bindVal("grain", gc.grain ?? 0);

    // Master Audio controls
    $("aud-standard").value = p.audio_master?.standard || "youtube";
    $("aud-norm-toggle").checked = p.audio_master?.normalize_lufs !== false;
    $("aud-duck-toggle").checked = p.audio_master?.auto_duck_music !== false;

    // QC Header Badge
    const qc = p.last_qc_report;
    const badge = $("header-qc-badge");
    if (qc) {
      badge.textContent = `QC ${qc.total_score}/100 • ${qc.grade}`;
      badge.className = `qc-pill ${qc.total_score >= 90 ? "pass" : "warn"}`;
    } else {
      badge.textContent = "QC --";
      badge.className = "qc-pill";
    }

    syncClipInspector();
    renderTimeline();
    syncMonitorVideo();
  }

  function syncClipInspector() {
    const clip = getSelectedClip();
    $("insp-clip-name").textContent = clip ? clip.name : "None";
    const box = $("clip-inspector-controls");
    box.style.opacity = clip ? "1" : "0.45";
    box.style.pointerEvents = clip ? "auto" : "none";
    if (!clip) return;

    $("insp-trim-start").value = clip.trim_start ?? 0;
    $("insp-trim-end").value = clip.trim_end ?? clip.duration ?? 3.0;
    $("insp-speed").value = clip.speed ?? 1.0;
    $("insp-trans-dur").value = clip.transition_duration ?? 0.35;
    $("insp-jcut").value = clip.audio?.j_cut_offset ?? 0;
    $("insp-lcut").value = clip.audio?.l_cut_offset ?? 0;
    $("insp-ken-burns").value = clip.transform?.ken_burns || "none";
    $("insp-transition").value = clip.transition_in || "none";
    $("insp-reverse").checked = !!clip.reverse;
    $("insp-chroma").checked = !!clip.chroma_key?.enabled;
    $("insp-denoise").checked = !!clip.audio?.denoise;
    $("insp-volume").value = clip.audio?.volume ?? 1.0;
  }

  function computeLiveCssFilter() {
    const gc = state.project?.global_color || {};
    const parts = [];
    const presetObj = state.catalog?.color_presets?.find((l) => l.key === gc.preset);
    if (presetObj && presetObj.css && presetObj.css !== "none") parts.push(presetObj.css);
    const br = Math.max(0.3, 1 + (gc.exposure || 0) * 0.35);
    if (Math.abs(br - 1) > 0.01) parts.push(`brightness(${br.toFixed(2)})`);
    if (Math.abs((gc.contrast ?? 1) - 1) > 0.01) parts.push(`contrast(${(gc.contrast ?? 1).toFixed(2)})`);
    if (Math.abs((gc.saturation ?? 1) - 1) > 0.01) parts.push(`saturate(${(gc.saturation ?? 1).toFixed(2)})`);
    if ((gc.temperature || 0) > 0.05) parts.push(`sepia(${(gc.temperature * 0.35).toFixed(2)})`);
    if ((gc.temperature || 0) < -0.05) parts.push(`hue-rotate(${(gc.temperature * 20).toFixed(0)}deg)`);
    return parts.join(" ") || "none";
  }

  function syncMonitorVideo() {
    const video = $("program-video");
    const empty = $("viewport-empty");
    const tcCard = $("viewport-titlecard");
    const capPrev = $("live-caption-preview");
    const dlBtn = $("btn-download-master");

    $("mode-live-btn").classList.toggle("active", state.monitorMode === "live");
    $("mode-master-btn").classList.toggle("active", state.monitorMode === "master");

    if (state.masterVideoUrl) {
      dlBtn.href = state.masterVideoUrl;
      dlBtn.classList.remove("hidden");
    } else {
      dlBtn.classList.add("hidden");
    }
    $("btn-view-sheet").classList.toggle("hidden", !state.contactSheetUrl);

    if (state.monitorMode === "master" && state.masterVideoUrl) {
      empty.classList.add("hidden");
      tcCard.classList.add("hidden");
      video.style.filter = "none";
      capPrev.classList.add("hidden");
      if (!video.src.endsWith(state.masterVideoUrl)) {
        video.src = state.masterVideoUrl + "?t=" + Date.now();
      }
      return;
    }

    // Live monitor plays selected clip (or renders crisp Title Card preview)
    const clip = getSelectedClip();
    const asset = clip ? state.media.find((m) => m.path === clip.source) : null;
    let hasPreview = false;

    if (clip && clip.clip_type === "title_card") {
      empty.classList.add("hidden");
      tcCard.classList.remove("hidden");
      $("tc-preview-title").textContent = clip.title_text || clip.name;
      $("tc-preview-sub").textContent = clip.subtitle_text || "VIDEO EDITOR GUY";
      video.removeAttribute("src");
      video.load();
      hasPreview = true;
    } else if (asset && asset.kind === "video") {
      empty.classList.add("hidden");
      tcCard.classList.add("hidden");
      const targetUrl = `/api/media/file/${asset.id}`;
      if (!video.src.includes(targetUrl)) {
        video.src = targetUrl;
      }
      video.style.filter = computeLiveCssFilter();
      hasPreview = true;
    } else if (state.masterVideoUrl) {
      empty.classList.add("hidden");
      tcCard.classList.add("hidden");
      video.style.filter = "none";
      if (!video.src.includes(state.masterVideoUrl)) video.src = state.masterVideoUrl;
      hasPreview = true;
    } else {
      video.removeAttribute("src");
      video.load();
      tcCard.classList.add("hidden");
      empty.classList.remove("hidden");
    }

    // Live word-by-word active caption overlay synced to playhead with live font & colors!
    const caps = state.project?.captions;
    if (hasPreview && state.monitorMode === "live" && caps?.enabled && caps.segments?.length) {
      const stMeta = (state.catalog?.caption_styles || []).find((s) => s.key === caps.style) || {};
      const hlCol = caps.highlight_color || stMeta.highlight || "#FACC15";
      const prCol = caps.primary_color || stMeta.primary || "#FFFFFF";
      const fam = caps.font_family || stMeta.font || "Inter";
      const upper = caps.uppercase != null ? caps.uppercase : !!stMeta.uppercase;
      capPrev.style.fontFamily = `"${fam}", sans-serif`;
      capPrev.style.color = prCol;
      capPrev.style.background = stMeta.box_bg ? "rgba(11,15,23,0.82)" : "transparent";
      capPrev.style.padding = stMeta.box_bg ? "6px 12px" : "0";
      capPrev.style.borderRadius = stMeta.box_bg ? "8px" : "0";
      const seg = caps.segments.find((s) => state.playheadSec >= s.start && state.playheadSec <= s.end) || caps.segments[0];
      const words = (seg.text || "").split(/\s+/).filter(Boolean);
      const frac = Math.max(0, Math.min(0.99, (state.playheadSec - seg.start) / Math.max(0.1, seg.end - seg.start)));
      const activeIdx = Math.floor(frac * words.length);
      capPrev.innerHTML = words
        .map((w, i) => {
          const txt = upper ? w.toUpperCase() : w;
          return i === activeIdx ? `<span style="color:${hlCol};">${txt}</span>` : txt;
        })
        .join(" ");
      capPrev.classList.remove("hidden");
    } else {
      capPrev.classList.add("hidden");
    }
  }

  // --- Multi-Track NLE Timeline Renderer ---
  function renderTimeline() {
    const p = state.project;
    if (!p) return;

    const px = state.pxPerSec;
    const totalDur = Math.max(12, totalTimelineDuration() + 2);
    const widthPx = Math.max($("timeline-scroll").clientWidth, Math.ceil(totalDur * px));
    $("timeline-canvas").style.width = `${widthPx}px`;

    // Ruler ticks + Beat-Sync markers
    const ruler = $("timeline-ruler");
    ruler.innerHTML = "";
    for (let s = 0; s <= Math.ceil(totalDur); s++) {
      const tick = document.createElement("div");
      tick.className = "ruler-tick";
      tick.style.left = `${s * px}px`;
      tick.textContent = `${s}s`;
      ruler.appendChild(tick);
    }
    (p.beat_markers || []).forEach((b) => {
      const m = document.createElement("div");
      m.className = "beat-marker";
      m.style.left = `${b * px}px`;
      m.title = `Beat @ ${b.toFixed(2)}s`;
      ruler.appendChild(m);
    });

    // V1 Video & A1 Dialogue lanes (non-overlapping clean visual blocks)
    const vLane = $("track-video");
    const aLane = $("track-dialogue");
    vLane.innerHTML = "";
    aLane.innerHTML = "";

    let cursor = 0;
    p.video_clips.forEach((c, idx) => {
      const dur = clipEffectiveDuration(c);
      const overlapIn = idx > 0 && c.transition_in && c.transition_in !== "none" ? Math.min(c.transition_duration || 0.35, dur * 0.4) : 0;
      const visibleDur = Math.max(0.35, dur - overlapIn);
      const startX = Math.round(cursor * px);
      const wPx = Math.max(44, Math.round(visibleDur * px) - 3);

      if (idx > 0 && c.transition_in && c.transition_in !== "none") {
        const dia = document.createElement("div");
        dia.className = "trans-diamond";
        dia.style.left = `${startX}px`;
        dia.title = `Transition: ${c.transition_in} (${c.transition_duration}s)`;
        vLane.appendChild(dia);
      }

      const badges = [];
      if (c.speed && Math.abs(c.speed - 1) > 0.02) badges.push(`${c.speed}x`);
      if (c.transform?.ken_burns && c.transform.ken_burns !== "none") badges.push(c.transform.ken_burns);
      if (c.audio?.j_cut_offset > 0) badges.push(`J+${c.audio.j_cut_offset}s`);

      const el = document.createElement("div");
      el.className = `tl-clip ${c.clip_type === "title_card" ? "title_card" : "vid"} ${c.id === state.selectedClipId ? "selected" : ""}`;
      el.style.left = `${startX}px`;
      el.style.width = `${wPx}px`;
      el.draggable = true;
      el.innerHTML = `<span class="tl-clip-name">${c.name}</span><span class="tl-clip-meta">${badges.join(" • ") || dur.toFixed(1) + "s"}</span><span class="clip-trim-handle" title="Drag edge to trim clip"></span>`;
      el.onclick = () => {
        state.selectedClipId = c.id;
        state.playheadSec = cursor;
        syncUIFromProject();
      };
      // Drag-to-reorder clips on V1
      el.ondragstart = (ev) => {
        state.dragClipIdx = idx;
        ev.dataTransfer.effectAllowed = "move";
      };
      el.ondragover = (ev) => {
        ev.preventDefault();
        el.classList.add("drag-over");
      };
      el.ondragleave = () => el.classList.remove("drag-over");
      el.ondrop = (ev) => {
        ev.preventDefault();
        el.classList.remove("drag-over");
        if (state.dragClipIdx === null || state.dragClipIdx === idx) return;
        pushHistory();
        const [moved] = p.video_clips.splice(state.dragClipIdx, 1);
        p.video_clips.splice(idx, 0, moved);
        state.dragClipIdx = null;
        syncUIFromProject();
        scheduleSaveProject();
        toast(`Reordered '${moved.name}' to slot ${idx + 1}`, "ok");
      };
      // Visual drag-edge trim handle
      const trimHandle = el.querySelector(".clip-trim-handle");
      trimHandle.onmousedown = (ev) => {
        ev.stopPropagation();
        ev.preventDefault();
        pushHistory();
        const startClientX = ev.clientX;
        const origEnd = c.trim_end ?? ((c.trim_start || 0) + (c.duration || 3));
        const onMove = (me) => {
          const deltaSec = (me.clientX - startClientX) / state.pxPerSec;
          const newEnd = Math.max((c.trim_start || 0) + 0.35, Number((origEnd + deltaSec).toFixed(2)));
          c.trim_end = newEnd;
          c.duration = Number((newEnd - (c.trim_start || 0)).toFixed(2));
          renderTimeline();
          syncClipInspector();
        };
        const onUp = () => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          scheduleSaveProject();
          toast(`Trimmed '${c.name}' to ${c.duration}s`, "info");
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      };
      vLane.appendChild(el);

      if (c.clip_type === "video") {
        const aEl = document.createElement("div");
        aEl.className = "tl-clip aud";
        aEl.style.left = `${startX}px`;
        aEl.style.width = `${wPx}px`;
        aEl.innerHTML = `<span class="tl-clip-name">${c.audio?.mute ? "MUTED" : "Audio • " + c.name}</span><span class="tl-clip-meta">${Math.round((c.audio?.volume ?? 1) * 100)}%</span>`;
        aLane.appendChild(aEl);
      }

      cursor += visibleDur;
    });

    // T1 Captions
    const capLane = $("track-captions");
    capLane.innerHTML = "";
    if (p.captions?.enabled) {
      (p.captions.segments || []).forEach((s) => {
        const el = document.createElement("div");
        el.className = "tl-clip cap";
        el.style.left = `${s.start * px}px`;
        el.style.width = `${Math.max(36, (s.end - s.start) * px)}px`;
        el.innerHTML = `<span class="tl-clip-name">${s.text}</span>`;
        capLane.appendChild(el);
      });
    }

    // V2 Overlays (render progress_bar as slim amber strip at bottom so it never overlaps lower-thirds)
    const ovLane = $("track-overlays");
    ovLane.innerHTML = "";
    (p.overlays || []).forEach((ov, i) => {
      const en = Math.min(totalDur, ov.end || totalDur);
      const el = document.createElement("div");
      if (ov.kind === "progress_bar") {
        el.className = "tl-clip ov";
        el.style.left = `${(ov.start || 0) * px}px`;
        el.style.width = `${Math.max(60, (en - (ov.start || 0)) * px)}px`;
        el.style.top = "27px";
        el.style.height = "7px";
        el.style.padding = "0 6px";
        el.style.background = "rgba(245, 158, 11, 0.75)";
        el.style.borderColor = "#f59e0b";
        el.title = "Retention Progress Bar (click to remove)";
      } else {
        el.className = "tl-clip ov";
        el.style.left = `${(ov.start || 0) * px}px`;
        el.style.width = `${Math.max(42, (en - (ov.start || 0)) * px)}px`;
        el.style.height = "22px";
        el.style.top = "2px";
        el.innerHTML = `<span class="tl-clip-name">${ov.kind}: ${ov.content || "Active"}</span><span class="tl-clip-meta">&times;</span>`;
        el.title = "Click to remove overlay";
      }
      el.onclick = () => {
        p.overlays.splice(i, 1);
        syncUIFromProject();
        scheduleSaveProject();
        toast("Removed overlay", "info");
      };
      ovLane.appendChild(el);
    });

    // A2 Music/SFX
    const mLane = $("track-music");
    mLane.innerHTML = "";
    (p.audio_tracks || []).forEach((trk, i) => {
      const el = document.createElement("div");
      el.className = "tl-clip mus";
      el.style.left = `${(trk.start_offset || 0) * px}px`;
      el.style.width = `${Math.max(80, (cursor || 8) * px)}px`;
      el.innerHTML = `<span class="tl-clip-name">${trk.role.toUpperCase()} • ${trk.name}</span><span class="tl-clip-meta">${trk.duck_under_dialogue ? "DUCK" : ""} ${Math.round(trk.volume * 100)}% &times;</span>`;
      el.title = "Click to remove audio track";
      el.onclick = () => {
        p.audio_tracks.splice(i, 1);
        syncUIFromProject();
        scheduleSaveProject();
      };
      mLane.appendChild(el);
    });

    $("tl-stats-label").textContent = `${p.video_clips.length} clips • ${cursor.toFixed(1)}s`;
    $("duration-display").textContent = `/ ${formatSMPTE(cursor, p.fps || 30)}`;
    updatePlayheadUI();
  }

  function updatePlayheadUI() {
    $("playhead").style.left = `${state.playheadSec * state.pxPerSec}px`;
    $("timecode-display").textContent = formatSMPTE(state.playheadSec, state.project?.fps || 30);
  }

  // --- Editorial Health & QC Rendering ---
  function renderEditorialHealth(items) {
    const box = $("editorial-health-box");
    box.innerHTML = "";
    (items || []).slice(0, 3).forEach((t) => {
      const el = document.createElement("div");
      el.className = `health-item sev-${t.severity}`;
      el.innerHTML = `<strong>${t.title}:</strong> ${t.advice}`;
      box.appendChild(el);
    });
  }

  function renderQCReport(qc, passes = null) {
    if (!qc) return;
    $("qc-total-score").textContent = `${qc.total_score}`;
    $("qc-total-score").style.color = qc.total_score >= 90 ? "var(--emerald)" : "var(--amber)";
    $("qc-grade-label").textContent = `Grade ${qc.grade} — ${qc.passed ? "Broadcast & Viral Ready" : "Needs Polish"}`;

    const pillars = $("qc-pillars");
    pillars.innerHTML = "";
    Object.entries(qc.breakdown || {}).forEach(([k, v]) => {
      const pct = Math.min(100, (v / 25) * 100);
      const row = document.createElement("div");
      row.className = "qc-bar-row";
      row.innerHTML = `
        <div class="qc-bar-top"><span>${k.replace(/_/g, " ")}</span><span class="mono-dim">${v}/25</span></div>
        <div class="qc-bar-track"><div class="qc-bar-fill" style="width:${pct}%"></div></div>
      `;
      pillars.appendChild(row);
    });

    const m = qc.metrics || {};
    const a = m.audio || {};
    const v = m.visual || {};
    $("qc-metrics-box").innerHTML = `
      RES: ${m.resolution || "--"} @ ${m.fps || "--"}fps (${(m.codec || "").toUpperCase()} / ${m.pix_fmt || ""})<br>
      DUR: ${m.duration || 0}s  |  BITRATE: ${m.bitrate_kbps || 0} kbps<br>
      AUDIO: ${a.measured_lufs ?? "--"} LUFS (Target ${a.target_lufs ?? "--"}) | TP: ${a.true_peak_dbtp ?? "--"} dBTP<br>
      LUMA: ${v.mean_luma ?? "--"} | CONTRAST: ${v.contrast_std ?? "--"} | BLACKS: ${(m.black_segments || []).length}
    `;

    const pBox = $("qc-passes-box");
    if (passes && passes.length) {
      pBox.innerHTML = passes
        .map((p) => `Pass ${p.pass}: ${p.score}/100 (${p.grade})${p.remediations?.length ? " -> " + p.remediations.join("; ") : ""}`)
        .join("<br>");
    } else {
      pBox.innerHTML = qc.flaws?.length ? `Flaws: ${qc.flaws.join(", ")}` : "Zero defects detected.";
    }
  }

  function appendChat(role, text) {
    const log = $("agent-chat-log");
    const div = document.createElement("div");
    div.className = `chat-msg ${role}`;
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  // --- Core Studio Actions ---
  async function runMasterRender() {
    if (!state.project) return;
    const overlay = $("render-spinner-overlay");
    overlay.classList.remove("hidden");
    $("render-status-text").textContent = "Compiling Multi-Track FFmpeg Timeline & Self-Tuning QC Loop...";
    try {
      // Save latest edits before rendering
      await api(`/api/projects/${state.project.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state.project),
      });
      const res = await api(`/api/projects/${state.project.id}/render`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ auto_qc: true, target_score: 90, max_passes: 3 }),
      });
      state.project = res.project;
      state.masterVideoUrl = res.video_url;
      state.contactSheetUrl = res.contact_sheet_url;
      state.monitorMode = "master";
      syncUIFromProject();
      renderQCReport(res.result.qc_report, res.result.qc_passes);
      const vid = $("program-video");
      vid.currentTime = 0;
      vid.play().catch(() => {});
      toast(`Master Rendered! QC Score: ${res.result.qc_report.total_score}/100 (${res.result.qc_report.grade})`, "ok");
    } catch (e) {
      toast(`Render error: ${e.message}`, "err");
    } finally {
      overlay.classList.add("hidden");
    }
  }

  async function sendAgentPrompt(promptText) {
    if (!promptText.trim()) return;
    appendChat("user", promptText);
    const autoRender = $("agent-autorender-toggle").checked || /render|export/i.test(promptText);
    if (autoRender) {
      $("render-spinner-overlay").classList.remove("hidden");
      $("render-status-text").textContent = "Kiran is editing timeline & rendering QC-tuned master...";
    }
    try {
      const res = await api("/api/agent/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: promptText,
          project_id: state.project?.id || null,
          auto_render: autoRender,
        }),
      });
      state.project = res.project;
      if (res.project.video_clips?.length && !getSelectedClip()) {
        state.selectedClipId = res.project.video_clips[0].id;
      }
      if (res.video_url) {
        state.masterVideoUrl = res.video_url;
        state.contactSheetUrl = res.contact_sheet_url;
        state.monitorMode = "master";
      }
      appendChat("assistant", res.summary.replace(/\*\*/g, ""));
      renderEditorialHealth(res.editorial_health || []);
      if (res.render?.qc_report) renderQCReport(res.render.qc_report, res.render.qc_passes);
      syncUIFromProject();
      toast(`Kiran applied ${res.actions.length} edit action(s)`, "ok");
    } catch (e) {
      appendChat("assistant", `Error: ${e.message}`);
      toast(e.message, "err");
    } finally {
      $("render-spinner-overlay").classList.add("hidden");
    }
  }

  // --- Wire Event Listeners ---
  function bindEvents() {
    // Dock Tabs
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll("[data-left-tab]").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".dock-left .dock-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`left-${btn.dataset.leftTab}`).classList.add("active");
      };
    });
    document.querySelectorAll("[data-right-tab]").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll("[data-right-tab]").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".dock-right .dock-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`right-${btn.dataset.rightTab}`).classList.add("active");
      };
    });

    // Header actions
    $("project-select").onchange = (e) => openProject(e.target.value);
    $("project-name-input").oninput = (e) => {
      if (!state.project) return;
      state.project.name = e.target.value;
      scheduleSaveProject();
    };
    $("btn-new-project").onclick = async () => {
      const res = await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: `Studio Edit ${state.projects.length + 1}`, aspect_ratio: "16:9" }),
      });
      await refreshProjects();
      applyLoadedProject(res.project, res.editorial_health);
      toast("Created blank project", "ok");
    };
    $("btn-demo-pack").onclick = async () => {
      await api("/api/media/demo-pack", { method: "POST" });
      await refreshMedia();
      toast("Loaded 5-asset Studio Demo Pack!", "ok");
    };
    $("btn-refresh-media").onclick = refreshMedia;
    $("btn-render-master").onclick = runMasterRender;
    $("btn-run-qc-render").onclick = runMasterRender;

    // Aspect ratio switcher
    document.querySelectorAll(".aspect-pill").forEach((btn) => {
      btn.onclick = () => {
        if (!state.project) return;
        const a = btn.dataset.aspect;
        const dims = { "16:9": [1280, 720], "9:16": [720, 1280], "1:1": [1080, 1080], "4:5": [1080, 1350], "21:9": [1280, 540] }[a] || [1280, 720];
        state.project.aspect_ratio = a;
        state.project.width = dims[0];
        state.project.height = dims[1];
        syncUIFromProject();
        scheduleSaveProject();
        toast(`Canvas switched to ${a} (${dims[0]}×${dims[1]})`, "ok");
      };
    });

    // Media Upload
    $("media-upload-input").onchange = async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        await api("/api/media/upload", { method: "POST", body: fd });
        await refreshMedia();
        toast(`Imported ${file.name}`, "ok");
      } catch (err) {
        toast(`Upload failed: ${err.message}`, "err");
      }
      e.target.value = "";
    };

    // Monitor controls
    $("mode-live-btn").onclick = () => { state.monitorMode = "live"; syncMonitorVideo(); };
    $("mode-master-btn").onclick = () => {
      if (!state.masterVideoUrl) return toast("Render the timeline first to view Master Render.", "info");
      state.monitorMode = "master";
      syncMonitorVideo();
    };
    $("safe-guides-toggle").onchange = (e) => $("safe-guides-overlay").classList.toggle("hidden", !e.target.checked);

    const vid = $("program-video");
    let liveRafId = null;
    let liveLastTs = 0;

    function stopLiveClock() {
      if (liveRafId) cancelAnimationFrame(liveRafId);
      liveRafId = null;
    }

    function stepLiveClock(ts) {
      if (!liveLastTs) liveLastTs = ts;
      const dt = Math.min(0.1, (ts - liveLastTs) / 1000);
      liveLastTs = ts;
      const maxDur = Math.max(1, totalTimelineDuration());
      state.playheadSec += dt;
      if (state.playheadSec >= maxDur) {
        state.playheadSec = 0;
        vid.pause();
        stopLiveClock();
        $("btn-play-pause").innerHTML = "&#9654;";
        updatePlayheadUI();
        syncMonitorVideo();
        return;
      }
      // Automatically switch active V1 clip when playhead crosses cut boundary!
      let acc = 0;
      for (const c of state.project?.video_clips || []) {
        const d = clipEffectiveDuration(c);
        if (state.playheadSec >= acc && state.playheadSec < acc + d) {
          if (state.selectedClipId !== c.id) {
            state.selectedClipId = c.id;
            syncClipInspector();
            renderTimeline();
          }
          break;
        }
        acc += d;
      }
      updatePlayheadUI();
      syncMonitorVideo();
      liveRafId = requestAnimationFrame(stepLiveClock);
    }

    $("btn-play-pause").onclick = () => {
      if (state.monitorMode === "master") {
        if (!vid.src) return;
        if (vid.paused) vid.play().catch(() => {});
        else vid.pause();
        return;
      }
      // Live Multi-Track continuous playback across all V1 clips!
      if (liveRafId) {
        stopLiveClock();
        vid.pause();
        $("btn-play-pause").innerHTML = "&#9654;";
      } else {
        liveLastTs = 0;
        $("btn-play-pause").innerHTML = "&#10074;&#10074;";
        if (vid.src) vid.play().catch(() => {});
        liveRafId = requestAnimationFrame(stepLiveClock);
      }
    };
    vid.onplay = () => { $("btn-play-pause").innerHTML = "&#10074;&#10074;"; };
    vid.onpause = () => { if (!liveRafId) $("btn-play-pause").innerHTML = "&#9654;"; };
    vid.ontimeupdate = () => {
      if (state.monitorMode === "master") {
        state.playheadSec = vid.currentTime;
        updatePlayheadUI();
      }
    };

    // Inside Self-Tuner & Next-Version Upgrader panel loaders
    async function refreshTunerAndUpgrader() {
      try {
        const [tData, uData] = await Promise.all([api("/api/system/tuner"), api("/api/system/upgrade-plan")]);
        const prof = tData.profile || {};
        if ($("tuner-cycle-badge")) $("tuner-cycle-badge").textContent = `Cycle ${prof.tune_cycles_completed || 0}`;
        if ($("tuner-profile-box")) {
          $("tuner-profile-box").innerHTML = `
            VERSION: v${prof.version || "4.0.0"} | WHISPER: ${prof.whisper_model} (beam=${prof.whisper_beam_size})<br>
            LUMA FLOOR: ${prof.luma_floor} | CONTRAST FLOOR: ${prof.contrast_floor}<br>
            BGM VOL: ${prof.bgm_default_volume} | TRUE PEAK: ${prof.true_peak_ceiling_db} dBTP<br>
            AUTO B-ROLL: ${prof.auto_broll_enabled ? "ON" : "OFF"} | AI DEPTH: ${prof.ai_depth_enabled ? "ON" : "OFF"}
          `;
        }
        if ($("upgrade-score-badge")) $("upgrade-score-badge").textContent = `${uData.system_readiness_10 || "--"}/10`;
        if ($("upgrade-manifest-box")) {
          const rows = (uData.components || []).slice(0, 6).map((c) => `• ${c.component}: <b>${c.score}/10</b> (${c.status})`).join("<br>");
          $("upgrade-manifest-box").innerHTML = `ENCODER: ${uData.encoder} | FONTS: ${uData.installed_font_families}<br>${rows}`;
        }
      } catch (_) {}
    }

    if ($("btn-run-inside-tuner")) {
      $("btn-run-inside-tuner").onclick = async () => {
        toast("Running Inside Self-Tuner across rendered masters...", "info");
        try {
          const res = await api(`/api/system/tune${state.project ? `?project_id=${state.project.id}` : ""}`, { method: "POST" });
          await refreshTunerAndUpgrader();
          toast(`Inside Tuner Cycle #${res.cycle || 1} complete! Mean: ${res.mean_overall_10 || "--"}/10`, "ok");
        } catch (e) { toast(e.message, "err"); }
      };
    }
    if ($("btn-apply-upgrades")) {
      $("btn-apply-upgrades").onclick = async () => {
        try {
          const res = await api("/api/system/upgrade-apply", { method: "POST" });
          await refreshTunerAndUpgrader();
          toast(`Upgrader synced v${res.version} (${res.actions.length} actions)!`, "ok");
        } catch (e) { toast(e.message, "err"); }
      };
    }
    refreshTunerAndUpgrader();
    $("btn-step-back").onclick = () => { vid.currentTime = Math.max(0, vid.currentTime - 0.5); };
    $("btn-step-fwd").onclick = () => { vid.currentTime = vid.currentTime + 0.5; };

    // Contact Sheet modal
    $("btn-view-sheet").onclick = () => {
      if (!state.contactSheetUrl) return;
      $("sheet-modal-img").src = state.contactSheetUrl + "?t=" + Date.now();
      $("sheet-modal").classList.remove("hidden");
    };
    $("btn-close-modal").onclick = () => $("sheet-modal").classList.add("hidden");

    // Captions Designer bindings
    $("cap-enabled-toggle").onchange = (e) => {
      if (!state.project) return;
      state.project.captions.enabled = e.target.checked;
      syncUIFromProject();
      scheduleSaveProject();
    };
    const bindCap = (id, fn) => {
      const el = $(id);
      if (!el) return;
      el.oninput = el.onchange = () => {
        if (!state.project) return;
        fn(state.project.captions, el);
        syncMonitorVideo();
        scheduleSaveProject();
      };
    };
    bindCap("cap-font-select", (c, el) => { c.font_family = el.value || null; });
    bindCap("cap-effect-select", (c, el) => { c.animation = el.value || null; });
    bindCap("cap-pos-select", (c, el) => { c.position = el.value; });
    bindCap("cap-size-slider", (c, el) => { c.font_size = parseInt(el.value, 10); if ($("cap-size-val")) $("cap-size-val").textContent = el.value; });
    bindCap("cap-hl-color", (c, el) => { c.highlight_color = el.value; });
    bindCap("cap-prim-color", (c, el) => { c.primary_color = el.value; });
    bindCap("cap-out-color", (c, el) => { c.outline_color = el.value; });
    bindCap("cap-upper-toggle", (c, el) => { c.uppercase = el.checked; });

    // Portable Save / Load .veg.json for non-destructive later edits
    if ($("btn-export-veg")) {
      $("btn-export-veg").onclick = async () => {
        if (!state.project) return;
        const data = await api(`/api/projects/${state.project.id}/export`);
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${(state.project.name || "project").replace(/[^a-z0-9_-]/gi, "_")}.veg.json`;
        a.click();
        toast("Exported editable .veg.json project!", "ok");
      };
    }
    if ($("import-veg-input")) {
      $("import-veg-input").onchange = async (e) => {
        const f = e.target.files?.[0];
        if (!f) return;
        try {
          const parsed = JSON.parse(await f.text());
          const res = await api("/api/projects/import", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(parsed),
          });
          await refreshProjects();
          applyLoadedProject(res.project, res.editorial_health);
          toast(`Loaded .veg.json project '${res.project.name}'!`, "ok");
        } catch (err) {
          toast(`Import failed: ${err.message}`, "err");
        }
        e.target.value = "";
      };
    }
    $("btn-gen-captions").onclick = async () => {
      if (!state.project) return;
      try {
        const res = await api(`/api/projects/${state.project.id}/auto-captions`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            script: $("cap-script-input").value || null,
            style: state.project.captions?.style || "hormozi_bold",
          }),
        });
        state.project = res.project;
        syncUIFromProject();
        toast(`Generated ${res.segments_count} word-by-word caption cues!`, "ok");
      } catch (e) {
        toast(e.message, "err");
      }
    };

    // AI Editor Agent Form & Quick Chips
    $("agent-chat-form").onsubmit = (e) => {
      e.preventDefault();
      const inp = $("agent-prompt-input");
      const txt = inp.value.trim();
      if (!txt) return;
      inp.value = "";
      sendAgentPrompt(txt);
    };
    document.querySelectorAll(".quick-chip").forEach((chip) => {
      chip.onclick = () => sendAgentPrompt(chip.dataset.prompt);
    });

    // Clip Inspector Bindings
    const bindClip = (id, fn) => {
      $(id).onchange = (e) => {
        const c = getSelectedClip();
        if (!c) return;
        fn(c, e.target);
        syncUIFromProject();
        scheduleSaveProject();
      };
    };
    bindClip("insp-trim-start", (c, el) => { c.trim_start = Math.max(0, parseFloat(el.value) || 0); });
    bindClip("insp-trim-end", (c, el) => { c.trim_end = Math.max((c.trim_start || 0) + 0.2, parseFloat(el.value) || 3); c.duration = c.trim_end - (c.trim_start || 0); });
    bindClip("insp-speed", (c, el) => { c.speed = Math.max(0.2, Math.min(4, parseFloat(el.value) || 1)); });
    bindClip("insp-trans-dur", (c, el) => { c.transition_duration = Math.max(0.05, parseFloat(el.value) || 0.35); });
    bindClip("insp-jcut", (c, el) => { c.audio.j_cut_offset = Math.max(0, parseFloat(el.value) || 0); });
    bindClip("insp-lcut", (c, el) => { c.audio.l_cut_offset = Math.max(0, parseFloat(el.value) || 0); });
    bindClip("insp-ken-burns", (c, el) => { c.transform.ken_burns = el.value; });
    bindClip("insp-transition", (c, el) => { c.transition_in = el.value; });
    bindClip("insp-reverse", (c, el) => { c.reverse = el.checked; });
    if ($("insp-optical-flow")) bindClip("insp-optical-flow", (c, el) => { c.optical_flow = el.checked; });
    if ($("insp-bokeh")) bindClip("insp-bokeh", (c, el) => { c.studio_bokeh = el.checked; });
    if ($("insp-depth-headline")) bindClip("insp-depth-headline", (c, el) => { c.depth_headline = el.value.trim() || null; });
    bindClip("insp-chroma", (c, el) => { c.chroma_key.enabled = el.checked; });
    bindClip("insp-denoise", (c, el) => { c.audio.denoise = el.checked; });
    bindClip("insp-volume", (c, el) => { c.audio.volume = parseFloat(el.value); });

    if ($("btn-add-kf")) {
      $("btn-add-kf").onclick = () => {
        const c = getSelectedClip();
        if (!c) return toast("Select a V1 clip first.", "err");
        pushHistory();
        c.transform.scale_keyframes = c.transform.scale_keyframes || [];
        c.transform.scale_keyframes.push({
          time: Number(Math.max(0, state.playheadSec).toFixed(2)),
          value: Math.max(1.0, Math.min(2.5, parseFloat($("kf-scale-val").value) || 1.15)),
          easing: $("kf-easing").value || "ease_in_out",
        });
        c.transform.scale_keyframes.sort((a, b) => a.time - b.time);
        renderKeyframeChips(c);
        scheduleSaveProject();
        toast(`Added scale keyframe at ${state.playheadSec.toFixed(1)}s`, "ok");
      };
    }

    // Lumetri Color Sliders
    ["exposure", "contrast", "saturation", "temperature", "vignette", "sharpen", "grain"].forEach((key) => {
      $(`col-${key}`).oninput = (e) => {
        if (!state.project) return;
        const val = parseFloat(e.target.value);
        state.project.global_color[key] = val;
        $(`val-${key}`).textContent = val.toFixed(2);
        $("program-video").style.filter = state.monitorMode === "live" ? computeLiveCssFilter() : "none";
        scheduleSaveProject();
      };
    });
    $("btn-reset-color").onclick = () => {
      if (!state.project) return;
      state.project.global_color = { preset: "none", exposure: 0, contrast: 1, saturation: 1, temperature: 0, tint: 0, gamma: 1, highlights: 0, shadows: 0, vignette: 0, sharpen: 0, grain: 0 };
      syncUIFromProject();
      scheduleSaveProject();
    };

    // Audio Master Controls
    $("aud-standard").onchange = (e) => {
      if (!state.project) return;
      state.project.audio_master.standard = e.target.value;
      const std = state.catalog.audio_standards[e.target.value];
      if (std) {
        state.project.audio_master.target_lufs = std.lufs;
        state.project.audio_master.true_peak_db = std.true_peak;
      }
      scheduleSaveProject();
    };
    $("aud-norm-toggle").onchange = (e) => { if (state.project) { state.project.audio_master.normalize_lufs = e.target.checked; scheduleSaveProject(); } };
    $("aud-duck-toggle").onchange = (e) => { if (state.project) { state.project.audio_master.auto_duck_music = e.target.checked; scheduleSaveProject(); } };

    // Timeline Toolbar
    $("tl-zoom-slider").oninput = (e) => { state.pxPerSec = parseInt(e.target.value, 10); renderTimeline(); };
    $("timeline-ruler").onclick = (e) => {
      const rect = e.currentTarget.getBoundingClientRect();
      state.playheadSec = Math.max(0, (e.clientX - rect.left) / state.pxPerSec);
      updatePlayheadUI();
      if (state.monitorMode === "master" && vid.src) vid.currentTime = state.playheadSec;
      syncMonitorVideo();
    };

    $("tl-btn-split").onclick = () => {
      const c = getSelectedClip();
      if (!c) return toast("Select a clip to split.", "err");
      const idx = state.project.video_clips.indexOf(c);
      const start = c.trim_start || 0;
      const end = c.trim_end ?? (start + (c.duration || 3));
      const mid = Number(((start + end) / 2).toFixed(2));
      if (mid - start < 0.25) return toast("Clip is too short to split.", "err");
      const clone = JSON.parse(JSON.stringify(c));
      clone.id = `clip_${Math.random().toString(16).slice(2, 10)}`;
      clone.name = `${c.name} (Pt 2)`;
      clone.trim_start = mid;
      clone.trim_end = end;
      clone.duration = Number((end - mid).toFixed(2));
      c.trim_end = mid;
      c.duration = Number((mid - start).toFixed(2));
      state.project.video_clips.splice(idx + 1, 0, clone);
      syncUIFromProject();
      scheduleSaveProject();
      toast(`Split '${c.name}' at ${mid}s`, "ok");
    };

    $("tl-btn-dup").onclick = () => {
      const c = getSelectedClip();
      if (!c) return;
      const idx = state.project.video_clips.indexOf(c);
      const clone = JSON.parse(JSON.stringify(c));
      clone.id = `clip_${Math.random().toString(16).slice(2, 10)}`;
      clone.name = `${c.name} Copy`;
      state.project.video_clips.splice(idx + 1, 0, clone);
      state.selectedClipId = clone.id;
      syncUIFromProject();
      scheduleSaveProject();
    };

    $("tl-btn-del").onclick = () => {
      const c = getSelectedClip();
      if (!c) return;
      const idx = state.project.video_clips.indexOf(c);
      state.project.video_clips.splice(idx, 1);
      state.selectedClipId = state.project.video_clips[0]?.id || null;
      syncUIFromProject();
      scheduleSaveProject();
      toast("Deleted clip", "info");
    };

    $("tl-btn-silence").onclick = async () => {
      if (!state.project) return;
      try {
        const talkAsset = state.media.find((m) => m.name.includes("silences"));
        const res = await api(`/api/projects/${state.project.id}/silence-cut`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ media_id: talkAsset?.id || null, punch_in_zoom: true }),
        });
        state.project = res.project;
        state.selectedClipId = res.project.video_clips[0]?.id || null;
        syncUIFromProject();
        toast(`Removed ${res.analysis.removed_seconds}s of dead air -> ${res.project.video_clips.length} jump cuts!`, "ok");
      } catch (e) {
        toast(e.message, "err");
      }
    };

    $("tl-btn-beatsync").onclick = async () => {
      if (!state.project) return;
      try {
        const res = await api(`/api/projects/${state.project.id}/beat-sync`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ beats_per_cut: 2, transition: "zoomin" }),
        });
        state.project = res.project;
        state.selectedClipId = res.project.video_clips[0]?.id || null;
        syncUIFromProject();
        toast(`Beat-Synced at ${res.beat_info.bpm} BPM (${res.beat_info.beat_count} beats detected)!`, "ok");
      } catch (e) {
        toast(e.message, "err");
      }
    };

    $("tl-btn-title").onclick = () => {
      if (!state.project) return;
      const card = {
        id: `clip_${Math.random().toString(16).slice(2, 10)}`,
        name: "Title Card",
        source: "title:card",
        clip_type: "title_card",
        trim_start: 0,
        duration: 2.2,
        speed: 1,
        reverse: false,
        speed_ramps: [],
        transition_in: "none",
        transition_duration: 0.35,
        title_text: state.project.name,
        subtitle_text: "VIDEO EDITOR GUY",
        bg_color: "#0D1117",
        accent_color: "#F59E0B",
        transform: { scale: 1, pos_x: 0, pos_y: 0, rotation: 0, opacity: 1, ken_burns: "none", ken_burns_amount: 0.12, scale_keyframes: [], x_keyframes: [], y_keyframes: [], opacity_keyframes: [] },
        color: { preset: "none", exposure: 0, contrast: 1, saturation: 1, temperature: 0, tint: 0, gamma: 1, highlights: 0, shadows: 0, vignette: 0, sharpen: 0, grain: 0 },
        chroma_key: { enabled: false, color: "#00FF00", similarity: 0.28, blend: 0.12, background_color: "#11161D" },
        audio: { volume: 1, mute: false, fade_in: 0, fade_out: 0, j_cut_offset: 0, l_cut_offset: 0, denoise: false, eq_low_db: 0, eq_mid_db: 0, eq_high_db: 0 },
      };
      state.project.video_clips.unshift(card);
      state.selectedClipId = card.id;
      syncUIFromProject();
      scheduleSaveProject();
      toast("Inserted Title Card at 00:00", "ok");
    };

    $("tl-btn-lower3").onclick = () => {
      if (!state.project) return;
      state.project.overlays.push({
        id: `ov_${Math.random().toString(16).slice(2, 10)}`,
        kind: "lower_third",
        content: "VIDEO EDITOR GUY",
        subtext: "FREE PREMIERE + CAPCUT AI",
        start: 0.5,
        end: 3.8,
        position: "bottom-left",
        scale: 0.25,
        opacity: 1,
        font_size: 40,
        text_color: "#FFFFFF",
        box_color: "#0D1117",
        accent_color: "#F59E0B",
        border_width: 3,
        animation: "fade",
      });
      syncUIFromProject();
      scheduleSaveProject();
      toast("Added Lower-Third graphic on V2", "ok");
    };

    $("tl-btn-progbar").onclick = () => {
      if (!state.project) return;
      state.project.overlays.push({
        id: `ov_${Math.random().toString(16).slice(2, 10)}`,
        kind: "progress_bar",
        content: "",
        start: 0,
        end: 60,
        position: "bottom-center",
        scale: 1,
        opacity: 1,
        font_size: 24,
        text_color: "#FFFFFF",
        box_color: "#0D1117",
        accent_color: "#F59E0B",
        border_width: 0,
        animation: "none",
      });
      syncUIFromProject();
      scheduleSaveProject();
      toast("Added CapCut Retention Progress Bar", "ok");
    };

    // Auto-Edit Raw Footage (One-Click Whisper STT + Filler Cut + Face-Track + SFX/BGM + Grade + QC)
    $("btn-auto-edit-raw").onclick = async () => {
      if (!state.project) return;
      const overlay = $("render-spinner-overlay");
      overlay.classList.remove("hidden");
      $("render-status-text").textContent = "Kiran v2.0: Whisper STT -> Filler/Silence Cut -> Face-Track -> SFX/BGM -> QC Loop...";
      try {
        // Ensure a raw clip exists (generate realistic raw sample if none uploaded)
        let rawAsset = state.media.find((m) => m.name.includes("raw") && m.kind === "video");
        if (!rawAsset) {
          const gen = await api("/api/media/raw-sample", { method: "POST" });
          await refreshMedia();
          rawAsset = gen.asset;
        }
        pushHistory();
        const res = await api(`/api/projects/${state.project.id}/auto-edit-raw`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ media_id: rawAsset.id, style: "viral_short", reframe_strategy: "face_track", run_render: true }),
        });
        state.project = res.project;
        state.masterVideoUrl = res.video_url;
        state.contactSheetUrl = res.contact_sheet_url;
        state.comparisonUrl = res.comparison_url;
        state.monitorMode = "master";
        $("btn-view-compare").classList.toggle("hidden", !state.comparisonUrl);
        appendChat("assistant", "Kiran v2.0 Auto-Edit Raw Complete:\n" + res.director_log.map((l) => "• " + l).join("\n"));
        if (res.render?.qc_report) renderQCReport(res.render.qc_report, res.render.qc_passes);
        syncUIFromProject();
        const vid = $("program-video");
        vid.currentTime = 0;
        vid.play().catch(() => {});
        toast(`Raw -> Master Done! QC ${res.render.qc_report.total_score}/100 (${res.render.qc_report.grade})`, "ok");
      } catch (e) {
        toast(`Auto-Edit failed: ${e.message}`, "err");
      } finally {
        overlay.classList.add("hidden");
      }
    };

    $("btn-view-compare").onclick = () => {
      if (!state.comparisonUrl) return;
      const vid = $("program-video");
      vid.style.filter = "none";
      $("live-caption-preview").classList.add("hidden");
      $("viewport-frame").className = "viewport-frame ratio-16-9";
      vid.src = state.comparisonUrl + "?t=" + Date.now();
      vid.play().catch(() => {});
      toast("Playing Side-by-Side Before (Raw) vs After (Edited Master)", "info");
    };

    $("tl-btn-undo").onclick = undoEdit;
    $("tl-btn-redo").onclick = redoEdit;

    // Keyboard Shortcuts (Space play/pause, S split, Ctrl+Z undo, Ctrl+Shift+Z redo)
    document.addEventListener("keydown", (e) => {
      if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redoEdit();
        else undoEdit();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redoEdit();
      } else if (e.code === "Space") {
        e.preventDefault();
        $("btn-play-pause").click();
      } else if (e.key.toLowerCase() === "s") {
        $("tl-btn-split").click();
      }
    });
  }

  // --- v5.0 Live Stereo VU Meter (Web Audio API) & Bezier Easing Curve Visualizer ---
  function initStudioV5Monitors() {
    const vid = $("program-video");
    const barL = $("vu-bar-l");
    const barR = $("vu-bar-r");
    const dbLbl = $("vu-db-label");
    let audioCtx = null;
    let analyserL = null;
    let analyserR = null;

    function ensureAudioMeter() {
      if (audioCtx || !vid) return;
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        audioCtx = new AC();
        const src = audioCtx.createMediaElementSource(vid);
        const splitter = audioCtx.createChannelSplitter(2);
        analyserL = audioCtx.createAnalyser();
        analyserR = audioCtx.createAnalyser();
        analyserL.fftSize = 256;
        analyserR.fftSize = 256;
        src.connect(splitter);
        splitter.connect(analyserL, 0);
        splitter.connect(analyserR, 1);
        src.connect(audioCtx.destination);
      } catch (_) {
        audioCtx = null;
      }
    }

    if (vid) {
      vid.addEventListener("play", () => {
        ensureAudioMeter();
        if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
      });
    }

    const bufL = new Uint8Array(128);
    const bufR = new Uint8Array(128);
    function tickVU() {
      if (barL && barR && dbLbl) {
        if (analyserL && analyserR && vid && !vid.paused && !vid.ended) {
          analyserL.getByteTimeDomainData(bufL);
          analyserR.getByteTimeDomainData(bufR);
          const rms = (arr) => {
            let s = 0;
            for (let i = 0; i < arr.length; i++) {
              const v = (arr[i] - 128) / 128;
              s += v * v;
            }
            return Math.sqrt(s / arr.length);
          };
          const l = Math.min(1, rms(bufL) * 2.8);
          const r = Math.min(1, rms(bufR) * 2.8);
          barL.style.height = `${Math.max(6, Math.round(l * 100))}%`;
          barR.style.height = `${Math.max(6, Math.round(r * 100))}%`;
          const peak = Math.max(l, r, 0.0001);
          const db = Math.max(-48, Math.round(20 * Math.log10(peak)));
          dbLbl.textContent = `${db}dB`;
        } else {
          barL.style.height = "6%";
          barR.style.height = "6%";
          dbLbl.textContent = "-∞";
        }
      }
      requestAnimationFrame(tickVU);
    }
    requestAnimationFrame(tickVU);

    // Interactive Bezier Easing Curve visualizer
    const drawBezier = () => {
      const cvs = $("bezier-curve-canvas");
      const sel = $("kf-easing");
      if (!cvs || !sel) return;
      const ctx = cvs.getContext("2d");
      const W = cvs.width;
      const H = cvs.height;
      ctx.clearRect(0, 0, W, H);
      // Grid
      ctx.strokeStyle = "rgba(148,163,184,0.14)";
      ctx.lineWidth = 1;
      for (let g = 1; g < 4; g++) {
        ctx.beginPath();
        ctx.moveTo(0, (H * g) / 4);
        ctx.lineTo(W, (H * g) / 4);
        ctx.stroke();
      }
      const mode = sel.value || "ease_in_out";
      const pts = {
        linear: [0.25, 0.25, 0.75, 0.75],
        ease_in: [0.55, 0.05, 0.85, 0.25],
        ease_out: [0.15, 0.75, 0.45, 0.95],
        ease_in_out: [0.42, 0.0, 0.58, 1.0],
      }[mode] || [0.42, 0.0, 0.58, 1.0];
      const pad = 10;
      const x0 = pad, y0 = H - pad, x3 = W - pad, y3 = pad;
      const x1 = x0 + pts[0] * (x3 - x0), y1 = y0 - pts[1] * (y0 - y3);
      const x2 = x0 + pts[2] * (x3 - x0), y2 = y0 - pts[3] * (y0 - y3);
      // Control handles
      ctx.strokeStyle = "rgba(6,182,212,0.45)";
      ctx.beginPath();
      ctx.moveTo(x0, y0); ctx.lineTo(x1, y1);
      ctx.moveTo(x3, y3); ctx.lineTo(x2, y2);
      ctx.stroke();
      // Curve
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.bezierCurveTo(x1, y1, x2, y2, x3, y3);
      ctx.stroke();
      // Control dots
      ctx.fillStyle = "#06b6d4";
      [[x1, y1], [x2, y2]].forEach(([px, py]) => {
        ctx.beginPath();
        ctx.arc(px, py, 3.5, 0, Math.PI * 2);
        ctx.fill();
      });
    };
    const eSel = $("kf-easing");
    if (eSel) eSel.addEventListener("change", drawBezier);
    setTimeout(drawBezier, 120);
  }

  bindEvents();
  initStudioV5Monitors();
  boot();
})();
