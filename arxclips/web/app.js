/* Arx Clips Local: review screen. Plain JS, no build step. */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const view = $("#view");
  const TOPIC_COLORS = ["#ffe14a", "#3df58a", "#4ab8ff", "#ff8a1f", "#ff6bd6", "#b18cff", "#ff2e3a", "#7ef0e6"];
  const STAGE_DONE = new Set(["done", "failed"]);
  let pollTimer = null;
  let pageToken = 0;

  // ---------- helpers ----------
  function el(tag, attrs = {}, ...kids) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
      else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
      else if (k === "text") node.textContent = v;
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return node;
  }

  async function api(path, opts = {}) {
    const init = { ...opts };
    if (init.json !== undefined) {
      init.body = JSON.stringify(init.json);
      init.headers = { "Content-Type": "application/json", ...(init.headers || {}) };
      delete init.json;
    }
    const res = await fetch(path, init);
    let data = null;
    const type = res.headers.get("content-type") || "";
    if (type.includes("application/json")) data = await res.json();
    if (!res.ok) {
      const msg = (data && (data.detail || data.message)) || `${res.status} ${res.statusText}`;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return data;
  }

  let toastTimer = null;
  function toast(msg, bad = false) {
    const t = $("#toast");
    t.textContent = msg;
    t.classList.toggle("bad", !!bad);
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3200);
  }

  function fmtTime(sec) {
    sec = Math.max(0, Number(sec) || 0);
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    const ss = s.toFixed(1).padStart(4, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
  }

  function fmtDur(sec) {
    sec = Math.round(Number(sec) || 0);
    if (sec < 60) return `${sec}s`;
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h ? `${h}h ${m}m` : `${m}m ${String(s).padStart(2, "0")}s`;
  }

  function ago(ts) {
    const d = Date.now() / 1000 - Number(ts || 0);
    if (d < 60) return "just now";
    if (d < 3600) return `${Math.floor(d / 60)} min ago`;
    if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
    return new Date(ts * 1000).toLocaleDateString();
  }

  function scoreColor(score) {
    if (score >= 80) return "var(--green)";
    if (score >= 65) return "var(--yellow)";
    if (score >= 50) return "var(--orange)";
    return "var(--red)";
  }

  function mount(tplId) {
    view.replaceChildren($(tplId).content.cloneNode(true));
  }

  function stopPolling() {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = null;
  }

  // ---------- health pill ----------
  async function refreshHealth() {
    const pill = $("#status-pill");
    try {
      const h = await api("/api/health");
      const gpu = h.cuda_devices > 0 ? (h.gpu || "GPU") : "CPU only";
      const enc = h.nvenc ? "NVENC" : "x264";
      const busy = h.busy ? " · working" : h.queue ? ` · ${h.queue} queued` : "";
      pill.textContent = `${gpu} · ${enc} · ${h.provider}${busy}`;
      pill.className = "status " + (h.cuda_devices > 0 ? "ok" : "warn");
      pill.title = `Whisper ${h.whisper_model} · ffmpeg ${h.ffmpeg || "?"}`;
      return h;
    } catch (e) {
      pill.textContent = "server offline";
      pill.className = "status warn";
      return null;
    }
  }

  // ---------- router ----------
  function route() {
    stopPolling();
    pageToken += 1;
    const hash = location.hash || "#/new";
    const [, page, arg] = hash.match(/^#\/([^/]+)\/?(.*)$/) || [null, "new", ""];
    $$("nav a").forEach(a => a.classList.toggle("active", a.dataset.nav === page || (page === "job" && a.dataset.nav === "library")));
    if (page === "library") return showLibrary();
    if (page === "job" && arg) return showJob(decodeURIComponent(arg));
    if (page === "settings") return showSettings();
    if (page === "about") return showAbout();
    return showNew();
  }

  // ---------- job cards ----------
  function jobCard(job) {
    const thumb = job.thumb_clip ? `url("/api/clips/${encodeURIComponent(job.thumb_clip)}/thumb?v=${Math.round(job.updated)}")` : "none";
    const status = job.status === "running" ? `${job.stage || "Working"} ${Math.round((job.progress || 0) * 100)}%` : job.status;
    const meta = [];
    if (job.duration) meta.push(fmtDur(job.duration));
    if (job.clip_count) meta.push(`${job.ready_count}/${job.clip_count} clips`);
    if (job.best_score) meta.push(`best ${job.best_score}`);
    return el("a", { class: "job-card", href: `#/job/${encodeURIComponent(job.id)}` },
      el("div", { class: "thumb", style: { backgroundImage: thumb } }),
      el("div", { class: "info" },
        el("div", { class: "t", text: job.title || job.source }),
        el("div", {}, el("span", { class: `badge ${job.status}`, text: status })),
        el("div", { class: "m", text: meta.join(" · ") }),
        el("div", { class: "m", text: [job.credit, ago(job.created)].filter(Boolean).join(" · ") }),
      ),
    );
  }

  async function fillJobList(container, limit, token) {
    try {
      const jobs = await api("/api/jobs");
      if (token !== pageToken) return;
      const list = limit ? jobs.slice(0, limit) : jobs;
      container.replaceChildren(...(list.length ? list.map(jobCard) : [el("div", { class: "empty", text: "Nothing yet. Paste a link above." })]));
      if (jobs.some(j => !STAGE_DONE.has(j.status))) {
        pollTimer = setTimeout(() => token === pageToken && fillJobList(container, limit, token), 3000);
      }
    } catch (e) {
      container.replaceChildren(el("div", { class: "empty", text: `Couldn't load jobs: ${e.message}` }));
    }
  }

  // ---------- new job ----------
  async function showNew() {
    mount("#tpl-new");
    const token = pageToken;
    const form = $("#new-form");
    const srcInput = $("#src-input");
    const fileInput = $("#file-input");
    const drop = $("#drop");
    const picked = $("#file-picked");
    let pickedFile = null;
    let settingsCache = null;

    try {
      const s = await api("/api/settings");
      if (token !== pageToken) return;
      form.clip_length.value = s.clip_length || "auto";
      form.max_clips.value = s.max_clips || 8;
      form.framing.value = s.framing || "auto";
      form.captions.checked = !!s.captions_enabled;
      form.emojis.checked = !!s.emojis_enabled;
      settingsCache = s;
    } catch (_) { /* defaults stay */ }
    updateOverlayHint();

    function isLink() {
      if (pickedFile) return false;
      const v = srcInput.value.trim();
      return /^https?:\/\//i.test(v) || (!v);
    }
    function updateOverlayHint() {
      const brandText = form.brand_text, creator = form.creator;
      brandText.hidden = form.brand.value !== "custom";
      creator.hidden = !(form.credit.value === "custom" || (form.credit.value === "on" && !isLink()));
      const s = settingsCache || {};
      const link = isLink();
      const parts = [];
      if (form.brand.value === "auto") {
        const on = link ? (s.brand_on_links ?? true) : (s.brand_on_files ?? false);
        parts.push(`Brand tag: ${on ? (s.brand_text || "on") : "off"}`);
      }
      if (form.credit.value === "auto") {
        parts.push(`Credit: ${link ? ((s.credit_default ?? true) ? "the video's creator" : "off") : "off"}`);
      }
      $("#overlay-hint").textContent = parts.length ? `Auto for ${link ? "a link" : "your own file"}: ${parts.join(", ")}` : "";
    }
    form.brand.addEventListener("change", updateOverlayHint);
    form.credit.addEventListener("change", updateOverlayHint);
    srcInput.addEventListener("input", updateOverlayHint);

    function setFile(f) {
      pickedFile = f || null;
      picked.hidden = !pickedFile;
      picked.textContent = pickedFile ? `${pickedFile.name} (${(pickedFile.size / 1e6).toFixed(0)} MB) will be uploaded` : "";
      if (pickedFile) srcInput.value = "";
      updateOverlayHint();
    }
    fileInput.addEventListener("change", () => setFile(fileInput.files[0]));
    srcInput.addEventListener("input", () => { if (srcInput.value.trim()) { pickedFile = null; picked.hidden = true; fileInput.value = ""; } });
    ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", e => { const f = e.dataTransfer.files[0]; if (f) setFile(f); });

    form.addEventListener("submit", async e => {
      e.preventDefault();
      const btn = $("button.go", form);
      const fields = {
        start: form.start.value.trim(),
        end: form.end.value.trim(),
        clip_length: form.clip_length.value,
        framing: form.framing.value,
        max_clips: form.max_clips.value,
        captions: form.captions.checked,
        emojis: form.emojis.checked,
        brand: form.brand.value,
        brand_text: form.brand.value === "custom" ? form.brand_text.value.trim() : "",
        credit: form.credit.value,
        creator: form.creator.hidden ? "" : form.creator.value.trim(),
      };
      if (fields.brand === "custom" && !fields.brand_text) { toast("Type the brand tag text, or pick Off.", true); return; }
      if (fields.credit === "custom" && !fields.creator) { toast("Type the credit text, or pick Off.", true); return; }
      btn.disabled = true;
      try {
        let res;
        if (pickedFile) {
          const fd = new FormData();
          fd.append("file", pickedFile);
          for (const [k, v] of Object.entries(fields)) fd.append(k, String(v));
          btn.textContent = "Uploading…";
          res = await api("/api/jobs/upload", { method: "POST", body: fd });
        } else {
          const src = srcInput.value.trim();
          if (!src) throw new Error("Paste a link or a file path, or pick a file.");
          res = await api("/api/jobs", { method: "POST", json: { url: src, ...fields } });
        }
        location.hash = `#/job/${encodeURIComponent(res.id)}`;
      } catch (err) {
        toast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "Make clips";
      }
    });

    fillJobList($("#recent-list"), 6, token);
  }

  function showLibrary() {
    mount("#tpl-library");
    fillJobList($("#job-list"), 0, pageToken);
  }

  // ---------- job page ----------
  async function showJob(jobId) {
    mount("#tpl-job");
    const token = pageToken;
    const state = { job: null, cards: new Map(), pending: new Map() };

    $("#btn-delete").addEventListener("click", async () => {
      if (!confirm("Delete this video and all its clips? Exported copies stay.")) return;
      try {
        await api(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
        location.hash = "#/library";
      } catch (e) { toast(e.message, true); }
    });
    $("#btn-retry").addEventListener("click", async () => {
      try {
        await api(`/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST" });
        toast("Started again");
        tick();
      } catch (e) { toast(e.message, true); }
    });
    $("#btn-select-all").addEventListener("click", async () => {
      const clips = (state.job.clips || []).filter(c => c.status === "ready");
      const allOn = clips.every(c => c.selected);
      await Promise.all(clips.map(c => patchClip(c.id, { selected: !allOn }, false)));
      tick();
    });
    $("#btn-export").addEventListener("click", async () => {
      const ids = selectedIds();
      if (!ids.length) return toast("Pick clips first (tap the box on a clip).", true);
      try {
        const res = await api(`/api/jobs/${encodeURIComponent(jobId)}/export`, { method: "POST", json: { clip_ids: ids } });
        state.exportFolder = res.folder;
        toast(`Saved ${res.files.length} clip${res.files.length === 1 ? "" : "s"} to ${res.folder}`);
      } catch (e) { toast(e.message, true); }
    });
    $("#btn-zip").addEventListener("click", () => {
      const ids = selectedIds();
      if (!ids.length) return toast("Pick clips first (tap the box on a clip).", true);
      location.href = `/api/jobs/${encodeURIComponent(jobId)}/export.zip?ids=${encodeURIComponent(ids.join(","))}`;
    });
    $("#btn-open").addEventListener("click", async () => {
      try {
        await api("/api/open-folder", { method: "POST", json: state.exportFolder ? { path: state.exportFolder } : {} });
      } catch (e) { toast(e.message, true); }
    });

    function selectedIds() {
      return (state.job?.clips || []).filter(c => c.selected && c.status === "ready").map(c => c.id);
    }

    async function patchClip(id, body, rerender = true) {
      try {
        const updated = await api(`/api/clips/${encodeURIComponent(id)}`, { method: "PATCH", json: { ...body, render: rerender } });
        const idx = state.job.clips.findIndex(c => c.id === id);
        if (idx >= 0) state.job.clips[idx] = updated;
        renderClips();
        return updated;
      } catch (e) {
        toast(e.message, true);
        return null;
      }
    }

    function renderHead(job) {
      document.title = `${job.title || "Clips"} · Arx Clips`;
      $("#job-title").textContent = job.title || job.source;
      const meta = $("#job-meta");
      const parts = [];
      if (job.duration) parts.push(el("span", { text: fmtDur(job.duration) }));
      if (job.credit) parts.push(el("span", { text: job.credit }));
      if (job.source_kind === "url") parts.push(el("a", { href: job.source, target: "_blank", rel: "noreferrer", text: "source" }));
      const opts = job.options || {};
      if (opts.start || opts.end) parts.push(el("span", { text: `range ${opts.start || "0:00"} to ${opts.end || "end"}` }));
      parts.push(el("span", { text: ago(job.created) }));
      meta.replaceChildren(...parts);

      const running = !STAGE_DONE.has(job.status);
      const prog = $("#job-progress");
      prog.classList.toggle("hidden", !running);
      $(".bar", prog).style.width = `${Math.round((job.progress || 0) * 100)}%`;
      $(".label", prog).textContent = running
        ? `${job.status === "queued" ? "Waiting in line" : job.stage || "Working"} · ${Math.round((job.progress || 0) * 100)}%${job.message ? " · " + job.message : ""}`
        : "";

      const err = $("#job-error");
      err.hidden = job.status !== "failed";
      err.textContent = job.error || "";
      $("#btn-retry").hidden = job.status !== "failed";
      $("#job-summary").textContent = job.summary || "";
      $("#job-notes").replaceChildren(...(job.notes || []).map(n => el("div", { text: n })));
      renderTimeline(job);
    }

    function renderTimeline(job) {
      const tl = $("#timeline");
      const topics = job.topics || [];
      const clips = job.clips || [];
      const span0 = topics.length ? Math.min(...topics.map(t => t.start)) : 0;
      const span1 = topics.length ? Math.max(...topics.map(t => t.end)) : (job.duration || 0);
      const total = Math.max(1, span1 - span0);
      tl.hidden = !topics.length && !clips.length;
      const nodes = topics.map((t, i) => el("div", {
        class: "topic",
        title: `${t.title}\n${fmtTime(t.start)} to ${fmtTime(t.end)}${t.summary ? "\n" + t.summary : ""}`,
        style: {
          left: `${((t.start - span0) / total) * 100}%`,
          width: `${((t.end - t.start) / total) * 100}%`,
          background: TOPIC_COLORS[i % TOPIC_COLORS.length],
        },
        text: t.title,
      }));
      clips.forEach(c => {
        nodes.push(el("div", {
          class: "mark",
          title: `#${c.rank + 1} ${c.title} (${c.score})`,
          style: { left: `${((c.start - span0) / total) * 100}%`, width: `${Math.max(0.6, ((c.end - c.start) / total) * 100)}%` },
          onclick: () => {
            const card = state.cards.get(c.id);
            if (card) {
              card.scrollIntoView({ behavior: "smooth", block: "center" });
              card.classList.remove("flash");
              void card.offsetWidth;
              card.classList.add("flash");
            }
          },
        }));
      });
      tl.replaceChildren(...nodes);
    }

    function subBar(label, value) {
      const v = Number(value) || 0;
      return [
        el("span", { text: label }),
        el("span", { class: "b" }, el("i", { style: { width: `${(v / 25) * 100}%` } })),
        el("span", { class: "v", text: v }),
      ];
    }

    function clipCard(c, topicColor) {
      const vir = c.virality || {};
      const busy = c.status === "queued" || c.status === "rendering" || c.status === "pending";
      const player = el("div", { class: "player" });
      if (c.has_file) {
        player.append(el("video", {
          src: `/api/clips/${encodeURIComponent(c.id)}/video?v=${c.version}`,
          poster: c.thumb ? `/api/clips/${encodeURIComponent(c.id)}/thumb?v=${c.version}` : null,
          controls: true, preload: "metadata", playsinline: true,
        }));
      } else {
        player.append(el("div", { class: "poster" }));
      }
      if (busy || c.status === "failed") {
        player.append(el("div", { class: "overlay" },
          busy ? el("div", { class: "spinner" }) : null,
          el("div", { text: c.status === "failed" ? "Render failed" : c.status === "rendering" ? "Rendering…" : "Waiting to render" }),
        ));
      }
      player.append(el("div", { class: "rank", text: `#${c.rank + 1}` }));
      if (c.status === "ready") {
        player.append(el("div", {
          class: "pick", title: c.selected ? "Selected for export" : "Select for export", text: "✓",
          onclick: () => patchClip(c.id, { selected: !c.selected }, false),
        }));
      }

      const ring = el("div", { class: "ring", style: { "--p": c.score, "--c": scoreColor(c.score) } }, el("span", { text: c.score }));
      const head = el("div", { class: "head" }, ring,
        el("div", {},
          el("div", { class: "title", text: c.title || "Untitled" }),
          el("div", { style: { marginTop: "5px", display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" } },
            c.topic_title ? el("span", { class: "chip", style: { background: topicColor }, text: c.topic_title }) : null,
            el("span", { class: "muted", style: { fontSize: "12px" }, text: `${fmtTime(c.start)} · ${Math.round(c.duration)}s` }),
            vir.hook_type && vir.hook_type !== "none" ? el("span", { class: "muted", style: { fontSize: "12px" }, text: `${vir.hook_type} hook` }) : null,
          ),
        ),
      );

      const subs = el("div", { class: "subs" },
        ...subBar("Hook", vir.hook), ...subBar("Engagement", vir.engagement),
        ...subBar("Value", vir.value), ...subBar("Shareability", vir.shareability));

      const reason = el("div", { class: "reason" },
        c.reasoning || "",
        c.rank_reason ? el("span", { class: "rr", text: c.rank_reason }) : null);

      const pend = state.pending.get(c.id) || {};
      const start = pend.start ?? c.start;
      const end = pend.end ?? c.end;
      const dirty = pend.start !== undefined || pend.end !== undefined;
      const nudge = (field, delta) => {
        const p = state.pending.get(c.id) || {};
        const cur = p[field] ?? c[field];
        p[field] = Math.max(0, Math.round((cur + delta) * 10) / 10);
        state.pending.set(c.id, p);
        renderClips();
      };
      const nudgeBox = (label, field, value) => el("span", { class: "nudge" }, label,
        el("button", { type: "button", title: "1 second earlier", onclick: () => nudge(field, -1), text: "−" }),
        el("b", { text: fmtTime(value) }),
        el("button", { type: "button", title: "1 second later", onclick: () => nudge(field, 1), text: "+" }));

      const framing = el("select", { title: "Framing", onchange: e => patchClip(c.id, { framing: e.target.value }) },
        ...[["auto", "Auto"], ["face", "Follow face"], ["action", "Follow action"], ["split", "Facecam + gameplay"], ["fit", "Full frame"]]
          .map(([v, t]) => el("option", { value: v, selected: c.framing === v, text: t })));

      const tog = (key, label) => el("label", { class: "tog" },
        el("input", { type: "checkbox", checked: !!c[key], onchange: e => patchClip(c.id, { [key]: e.target.checked }) }),
        el("span", { text: label }));

      const controls = el("div", { class: "controls" },
        nudgeBox("Start", "start", start),
        nudgeBox("End", "end", end),
        dirty ? el("button", {
          type: "button", class: "go small",
          onclick: async () => {
            const body = { start, end };
            const ok = await patchClip(c.id, body);
            if (ok) state.pending.delete(c.id);
            renderClips();
          },
          text: "Apply",
        }) : null,
        dirty ? el("button", { type: "button", class: "ghost small", onclick: () => { state.pending.delete(c.id); renderClips(); }, text: "Undo" }) : null,
        dirty ? el("span", { class: "dirty", text: `${Math.round(end - start)}s, not applied` }) : null,
        framing,
        tog("captions", "Captions"),
        tog("emojis", "Emojis"),
        state.job && state.job.credit ? tog("credit", "Credit") : null,
        tog("brand", "Brand tag"),
        el("button", {
          type: "button", class: "ghost small", disabled: busy,
          onclick: async () => {
            try { await api(`/api/clips/${encodeURIComponent(c.id)}/render`, { method: "POST" }); tick(); }
            catch (e) { toast(e.message, true); }
          },
          text: "Re-render",
        }),
      );

      const extra = [];
      if (c.layout_used) extra.push(`framed: ${c.layout_used}`);
      if (c.exported) extra.push("exported");
      if (c.origin && c.origin !== "llm") extra.push(`found by ${c.origin}`);

      return el("article", { class: "clip" + (c.selected ? " selected" : ""), "data-id": c.id },
        player,
        el("div", { class: "body" }, head, subs, reason,
          extra.length ? el("div", { class: "muted", style: { fontSize: "12px" }, text: extra.join(" · ") }) : null,
          c.status === "failed" && c.error ? el("div", { class: "err", text: c.error }) : null,
          controls),
      );
    }

    // Rebuild a card only when its data changed, so playing videos keep playing.
    function renderClips() {
      const job = state.job;
      const box = $("#clips");
      const clips = [...(job.clips || [])].sort((a, b) => b.score - a.score || a.rank - b.rank);
      const topicColor = i => TOPIC_COLORS[(i ?? 0) % TOPIC_COLORS.length];
      const seen = new Set();
      let prev = null;
      for (const c of clips) {
        seen.add(c.id);
        const sig = JSON.stringify([c, state.pending.get(c.id) || null]);
        let card = state.cards.get(c.id);
        if (!card || card.dataset.sig !== sig) {
          const fresh = clipCard(c, topicColor(c.topic_index));
          fresh.dataset.sig = sig;
          if (card) {
            const vid = $("video", card);
            const playing = vid && !vid.paused;
            if (playing && c.has_file && $("video", fresh)?.getAttribute("src") === vid.getAttribute("src")) {
              // Same video file: keep the old player, swap the rest.
              $(".player", fresh).replaceWith($(".player", card));
            }
            card.replaceWith(fresh);
          }
          card = fresh;
          state.cards.set(c.id, card);
        }
        if (prev ? prev.nextSibling !== card : box.firstChild !== card) {
          if (prev) prev.after(card); else box.prepend(card);
        }
        prev = card;
      }
      for (const [id, card] of state.cards) {
        if (!seen.has(id)) { card.remove(); state.cards.delete(id); }
      }
      if (!clips.length && STAGE_DONE.has(job.status)) {
        box.replaceChildren(el("div", { class: "panel empty", text: job.status === "failed" ? "No clips." : "No clips passed the score cut. Lower it in Settings, then Try again." }));
      }
      const ready = clips.filter(c => c.status === "ready");
      const sel = ready.filter(c => c.selected).length;
      $("#exportbar").hidden = !ready.length;
      $("#sel-count").textContent = `${sel} selected`;
      $("#btn-select-all").textContent = ready.length && ready.every(c => c.selected) ? "Clear all" : "Select all";
    }

    async function tick() {
      if (token !== pageToken) return;
      clearTimeout(pollTimer);
      try {
        const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
        if (token !== pageToken) return;
        state.job = job;
        renderHead(job);
        renderClips();
        const busy = !STAGE_DONE.has(job.status) || (job.clips || []).some(c => ["queued", "rendering", "pending"].includes(c.status));
        pollTimer = setTimeout(tick, busy ? 2000 : 8000);
      } catch (e) {
        if (token !== pageToken) return;
        if (/No such job/.test(e.message)) {
          view.replaceChildren(el("section", { class: "panel" }, el("h1", { text: "Not found" }), el("p", { class: "muted", text: "That video was deleted." })));
          return;
        }
        toast(e.message, true);
        pollTimer = setTimeout(tick, 5000);
      }
    }
    tick();
  }

  // ---------- settings ----------
  async function showSettings() {
    mount("#tpl-settings");
    const token = pageToken;
    const form = $("#settings-form");
    let s;
    try { s = await api("/api/settings"); } catch (e) { return toast(e.message, true); }
    if (token !== pageToken) return;
    for (const field of form.elements) {
      if (!field.name || !(field.name in s)) continue;
      if (field.type === "checkbox") field.checked = !!s[field.name];
      else field.value = s[field.name] ?? "";
    }
    const logoPath = $("#logo-path");
    logoPath.textContent = s.brand_logo_path || "none (using brand text)";
    const keys = s.keys || {};
    $("#keys").textContent = `API keys in .env: Claude ${keys.anthropic ? "found" : "missing"}, OpenAI ${keys.openai ? "found" : "missing"}.`;

    form.addEventListener("submit", async e => {
      e.preventDefault();
      const out = {};
      for (const field of form.elements) {
        if (!field.name) continue;
        if (field.type === "checkbox") out[field.name] = field.checked;
        else if (field.type === "number") out[field.name] = field.value === "" ? null : Number(field.value);
        else out[field.name] = field.value;
      }
      Object.keys(out).forEach(k => out[k] === null && delete out[k]);
      try { await api("/api/settings", { method: "PUT", json: out }); toast("Saved"); refreshHealth(); }
      catch (err) { toast(err.message, true); }
    });
    $("#logo-input").addEventListener("change", async e => {
      const f = e.target.files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try { const r = await api("/api/settings/logo", { method: "POST", body: fd }); logoPath.textContent = r.path; toast("Logo saved. New renders use it."); }
      catch (err) { toast(err.message, true); }
    });
    $("#logo-remove").addEventListener("click", async () => {
      try { await api("/api/settings/logo", { method: "DELETE" }); logoPath.textContent = "none (using brand text)"; toast("Logo removed"); }
      catch (err) { toast(err.message, true); }
    });
  }

  // ---------- about ----------
  async function showAbout() {
    mount("#tpl-about");
    const h = await refreshHealth();
    if (h) {
      $("#about-version").textContent = `v${h.version}`;
      $("#about-health").textContent = JSON.stringify(h, null, 2);
    }
  }

  window.addEventListener("hashchange", route);
  refreshHealth();
  setInterval(refreshHealth, 15000);
  route();
})();
