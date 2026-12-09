(() => {
  const BOOKMARK_KEY = "daily_brief_bookmarks_v1";
  const INSTALL_DISMISS_KEY = "daily_brief_install_dismissed";

  const LEVEL_META = {
    3: { label: "重大", dotClass: "dot-red" },
    2: { label: "关注", dotClass: "dot-orange" },
    1: { label: "常规", dotClass: "dot-green" }
  };

  const state = {
    index: [],
    current: null,
    selectedDate: "",
    selectedSlot: "",
    filter: "all",
    expandedIds: new Set(),
    allExpanded: false,
    bookmarks: loadBookmarks(),
    deferredPrompt: null
  };

  const els = {
    updatedMeta: document.getElementById("updatedMeta"),
    dateSelect: document.getElementById("dateSelect"),
    slotTabs: Array.from(document.querySelectorAll(".slot-tab")),
    editionPill: document.getElementById("editionPill"),
    modePill: document.getElementById("modePill"),
    headline: document.getElementById("headline"),
    tldrList: document.getElementById("tldrList"),
    aiOverviewBox: document.getElementById("aiOverviewBox"),
    aiOverviewText: document.getElementById("aiOverviewText"),
    fundStance: document.getElementById("fundStance"),
    fundSummary: document.getElementById("fundSummary"),
    fundWatchPoints: document.getElementById("fundWatchPoints"),
    filterBar: document.getElementById("filterBar"),
    btnToggleAll: document.getElementById("btnToggleAll"),
    newsList: document.getElementById("newsList"),
    bigtechSection: document.getElementById("bigtechSection"),
    bigtechList: document.getElementById("bigtechList"),
    githubSection: document.getElementById("githubSection"),
    githubList: document.getElementById("githubList"),
    deepNoteSection: document.getElementById("deepNoteSection"),
    deepNoteBody: document.getElementById("deepNoteBody"),
    statusSummary: document.getElementById("statusSummary"),
    statusGrid: document.getElementById("statusGrid"),
    btnRefresh: document.getElementById("btnRefresh"),
    btnBookmarks: document.getElementById("btnBookmarks"),
    bookmarkCount: document.getElementById("bookmarkCount"),
    bookmarkDrawer: document.getElementById("bookmarkDrawer"),
    btnCloseDrawer: document.getElementById("btnCloseDrawer"),
    bookmarkList: document.getElementById("bookmarkList"),
    installBanner: document.getElementById("installBanner"),
    btnInstallPwa: document.getElementById("btnInstallPwa"),
    btnDismissInstall: document.getElementById("btnDismissInstall"),
    toast: document.getElementById("toast")
  };

  function loadBookmarks() {
    try {
      const raw = localStorage.getItem(BOOKMARK_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  }

  function saveBookmarks() {
    try {
      localStorage.setItem(BOOKMARK_KEY, JSON.stringify(state.bookmarks));
    } catch {
      // ignore quota errors
    }
    updateBookmarkBadge();
  }

  function updateBookmarkBadge() {
    const n = state.bookmarks.length;
    els.bookmarkCount.textContent = String(n);
    els.bookmarkCount.classList.toggle("hidden", n === 0);
  }

  function isBookmarked(url) {
    return state.bookmarks.some((b) => b.url === url);
  }

  function toggleBookmark(item) {
    const idx = state.bookmarks.findIndex((b) => b.url === item.url);
    if (idx >= 0) {
      state.bookmarks.splice(idx, 1);
      showToast("已取消收藏");
    } else {
      state.bookmarks.unshift({
        title: item.title,
        summary: item.detail || item.summary || "",
        why: item.why_it_matters || "",
        url: item.url,
        source: item.source_name || "",
        tag: item.tag || "",
        savedAt: new Date().toLocaleDateString("zh-CN")
      });
      if (state.bookmarks.length > 80) state.bookmarks.length = 80;
      showToast("已加入收藏");
    }
    saveBookmarks();
    renderNewsList();
    renderBookmarkDrawer();
  }

  let toastTimer = null;
  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.add("hidden"), 1800);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function normalizeLevel(val) {
    const n = Number(val);
    if (n >= 3) return 3;
    if (n === 2) return 2;
    return 1;
  }

  async function fetchJson(path) {
    const sep = path.includes("?") ? "&" : "?";
    const res = await fetch(`${path}${sep}t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  async function init() {
    updateBookmarkBadge();
    bindEvents();
    registerSw();

    try {
      const idxData = await fetchJson("./data/index.json");
      state.index = idxData.editions || [];
      if (state.index.length > 0) {
        buildDateOptions();
        const first = state.index[0];
        await loadEdition(first.date, first.slot, first.file);
      } else {
        const latest = await fetchJson("./data/latest.json");
        renderEdition(latest);
      }
    } catch {
      try {
        const latest = await fetchJson("./data/latest.json");
        renderEdition(latest);
      } catch {
        els.headline.textContent = "暂时无法加载简报数据";
        els.updatedMeta.textContent = "请检查网络或确认 GitHub Actions 已成功运行";
        els.newsList.innerHTML = `<div class="empty-state">尚未生成任何简报数据。</div>`;
      }
    }
  }

  function buildDateOptions() {
    const dates = [...new Set(state.index.map((e) => e.date))];
    els.dateSelect.innerHTML = dates
      .map((d) => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`)
      .join("");
  }

  function updateSlotButtons() {
    const availableSlots = new Set(
      state.index.filter((e) => e.date === state.selectedDate).map((e) => e.slot)
    );
    els.slotTabs.forEach((btn) => {
      const slot = btn.dataset.slot;
      btn.classList.toggle("active", slot === state.selectedSlot);
      btn.classList.toggle("empty", !availableSlots.has(slot));
    });
  }

  async function loadEdition(date, slot, directFile) {
    state.selectedDate = date;
    state.selectedSlot = slot;
    state.expandedIds.clear();
    state.allExpanded = false;
    els.btnToggleAll.textContent = "全部展开";
    if (els.dateSelect.value !== date) els.dateSelect.value = date;
    updateSlotButtons();

    const entry = state.index.find((e) => e.date === date && e.slot === slot);
    if (!entry && !directFile) {
      els.editionPill.textContent = `${date} · 未生成`;
      els.headline.textContent = "该时段暂未同步简报";
      els.tldrList.innerHTML = "";
      els.newsList.innerHTML = `<div class="empty-state">${escapeHtml(date)} 该时段尚未到达定时时间或未生成，可切换其他时段查看。</div>`;
      els.bigtechList.innerHTML = `<div class="empty-state">暂无数据</div>`;
      els.githubList.innerHTML = `<div class="empty-state">暂无数据</div>`;
      els.deepNoteSection.classList.add("hidden");
      return;
    }

    try {
      const data = await fetchJson(`./${directFile || entry.file}`);
      renderEdition(data);
    } catch {
      showToast("加载该期简报失败");
    }
  }

  function renderEdition(data) {
    state.current = data;
    state.selectedDate = data.date || state.selectedDate;
    state.selectedSlot = data.slot || state.selectedSlot;
    updateSlotButtons();

    els.updatedMeta.textContent = `更新于 ${data.generated_at_bj || "--"} 北京时间`;
    els.editionPill.textContent = `${data.date} · ${data.slot_label || ""} ${data.display_time || ""}`;

    const mode = data.llm && data.llm.mode;
    if (mode && mode !== "deepseek") {
      els.modePill.textContent = "原始直出预览";
      els.modePill.classList.remove("hidden");
    } else {
      els.modePill.classList.add("hidden");
    }

    els.headline.textContent = data.headline || "本期要闻";
    els.tldrList.innerHTML = (data.tldr || [])
      .map((line) => `<li>${escapeHtml(line)}</li>`)
      .join("");

    const overview = (data.ai_overview || "").trim();
    if (overview) {
      els.aiOverviewText.textContent = overview;
      els.aiOverviewBox.classList.remove("hidden");
    } else {
      els.aiOverviewBox.classList.add("hidden");
    }

    const radar = data.fund_radar || {};
    const stance = radar.stance || "中性观望";
    els.fundStance.textContent = stance;
    els.fundStance.className = "stance-pill " + (
      stance.includes("暖") ? "warm" : stance.includes("谨") ? "caution" : "neutral"
    );
    els.fundSummary.textContent = radar.summary || "";
    els.fundWatchPoints.innerHTML = (radar.watch_points || [])
      .map((pt) => `<span class="watch-chip">${escapeHtml(pt)}</span>`)
      .join("");

    renderNewsList();
    renderBigTech(data.bigtech_watch || []);
    renderGithub(data.github_hot || []);
    renderDeepNote(data.deep_note);
    renderStatus(data);
  }

  function getFilteredItems() {
    if (!state.current) return [];
    const items = [...(state.current.items || [])];
    // Sort by importance descending (Red -> Orange -> Green) so top priorities sit first
    items.sort((a, b) => normalizeLevel(b.importance) - normalizeLevel(a.importance));
    return items.filter((it) => {
      if (state.filter === "all") return true;
      if (state.filter === "imp-3") return normalizeLevel(it.importance) === 3;
      if (state.filter === "imp-2") return normalizeLevel(it.importance) === 2;
      if (state.filter === "imp-1") return normalizeLevel(it.importance) === 1;
      return it.category === state.filter;
    });
  }

  function renderNewsList() {
    const filtered = getFilteredItems();

    if (filtered.length === 0) {
      els.newsList.innerHTML = `<div class="empty-state">当前筛选条件下暂无卡片，可切换到「全部」。</div>`;
      return;
    }

    els.newsList.innerHTML = filtered
      .map((it) => {
        const level = normalizeLevel(it.importance);
        const meta = LEVEL_META[level];
        const expanded = state.expandedIds.has(it.id);
        const saved = isBookmarked(it.url);
        const fullText = (it.detail && it.detail.trim()) ? it.detail.trim() : (it.summary || "");
        return `
          <article class="news-card level-${level} ${expanded ? "expanded" : ""}" data-card-id="${escapeHtml(it.id)}">
            <button class="card-trigger" data-toggle-card="${escapeHtml(it.id)}" type="button" aria-expanded="${expanded}">
              <div class="news-meta">
                <div class="news-tags">
                  <span class="level-badge level-${level}"><span class="dot ${meta.dotClass}"></span>${meta.label}</span>
                  <span class="tag-pill">${escapeHtml(it.tag || it.category_label)}</span>
                </div>
                <span class="meta-right">
                  <span class="source-label">${escapeHtml(it.source_name || "")}</span>
                  <svg class="icon chevron" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"></polyline></svg>
                </span>
              </div>
              <h4 class="news-title">${escapeHtml(it.title)}</h4>
              <p class="news-brief">${escapeHtml(it.summary || fullText)}</p>
            </button>
            <div class="card-body">
              <div class="detail-block">
                <div class="fact-label">事实精读</div>
                <div>${escapeHtml(fullText)}</div>
              </div>
              ${it.ai_analysis ? `
                <div class="ai-analysis-box">
                  <div class="ai-label-row">
                    <svg class="icon" viewBox="0 0 24 24"><path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2L12 3z"></path></svg>
                    <span>AI 解析与看法</span>
                  </div>
                  <p class="ai-analysis-text">${escapeHtml(it.ai_analysis)}</p>
                </div>
              ` : ""}
              ${it.why_it_matters ? `<p class="news-why"><strong>核心结论</strong>${escapeHtml(it.why_it_matters)}</p>` : ""}
              <div class="news-actions">
                <a class="link-btn" href="${escapeHtml(it.url)}" target="_blank" rel="noopener noreferrer">
                  <span>源链接</span>
                  <svg class="icon" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>
                </a>
                <div class="action-group">
                  <button class="mini-btn" data-copy-id="${escapeHtml(it.id)}" type="button">复制</button>
                  <button class="mini-btn ${saved ? "saved" : ""}" data-save-id="${escapeHtml(it.id)}" type="button">
                    <svg class="icon" viewBox="0 0 24 24"><path d="M6 4h12v16l-6-4-6 4V4z"></path></svg>
                    <span>${saved ? "已藏" : "收藏"}</span>
                  </button>
                </div>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderBigTech(list) {
    if (!list.length) {
      els.bigtechList.innerHTML = `<div class="empty-state">本时段未检测到显著的大厂 CEO 发言、定价调整或额度重置消息。</div>`;
      return;
    }
    els.bigtechList.innerHTML = list
      .map(
        (x, i) => `
        <div class="compact-card" data-compact-card="bt-${i}">
          <button class="compact-trigger" type="button">
            <div class="compact-top">
              <span class="compact-kicker">${escapeHtml(x.company)} · ${escapeHtml(x.kind)}</span>
              <span class="meta-right">
                <span class="source-label">${escapeHtml(x.source_name || "")}</span>
                <svg class="icon chevron" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"></polyline></svg>
              </span>
            </div>
            <h4 class="compact-title">${escapeHtml(x.title)}</h4>
            <p class="compact-desc compact-desc-preview">${escapeHtml(x.detail)}</p>
          </button>
          <div class="card-body">
            <p class="compact-desc">${escapeHtml(x.detail)}</p>
            ${x.ai_take ? `<p class="ai-take-inline"><strong>AI 看法</strong>${escapeHtml(x.ai_take)}</p>` : ""}
            <div class="news-actions">
              <a class="link-btn" href="${escapeHtml(x.url)}" target="_blank" rel="noopener noreferrer">
                <span>源链接</span>
                <svg class="icon" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>
              </a>
              <button class="mini-btn" data-copy-text="${escapeHtml(`${x.company} · ${x.title}\n${x.detail}`)}" type="button">复制</button>
            </div>
          </div>
        </div>
      `
      )
      .join("");
  }

  function renderGithub(list) {
    if (!list.length) {
      els.githubList.innerHTML = `<div class="empty-state">本时段暂无 GitHub 热门项目数据。</div>`;
      return;
    }
    els.githubList.innerHTML = list
      .map(
        (g, i) => `
        <div class="compact-card" data-compact-card="gh-${i}">
          <button class="compact-trigger" type="button">
            <div class="compact-top">
              <span class="compact-kicker repo">${escapeHtml(g.repo)}</span>
              <span class="meta-right">
                <span class="compact-stat">${escapeHtml([g.language, g.stars_today].filter(Boolean).join(" · "))}</span>
                <svg class="icon chevron" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"></polyline></svg>
              </span>
            </div>
            <p class="compact-desc compact-desc-preview">${escapeHtml(g.pitch)}</p>
          </button>
          <div class="card-body">
            <p class="compact-desc">${escapeHtml(g.pitch)}</p>
            ${g.ai_take ? `<p class="ai-take-inline"><strong>AI 锐评</strong>${escapeHtml(g.ai_take)}</p>` : ""}
            <div class="news-actions">
              <a class="link-btn" href="${escapeHtml(g.url)}" target="_blank" rel="noopener noreferrer">
                <span>打开 GitHub</span>
                <svg class="icon" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>
              </a>
              <button class="mini-btn" data-copy-text="${escapeHtml(`${g.repo} (${g.url})\n${g.pitch}`)}" type="button">复制</button>
            </div>
          </div>
        </div>
      `
      )
      .join("");
  }

  function renderDeepNote(note) {
    if (!note || !note.title) {
      els.deepNoteSection.classList.add("hidden");
      return;
    }
    els.deepNoteSection.classList.remove("hidden");
    els.deepNoteBody.innerHTML = `
      <div class="compact-card expanded">
        <button class="compact-trigger" type="button">
          <div class="compact-top">
            <span class="compact-kicker">慢读 / 排雷视角</span>
            <span class="meta-right">
              <span class="source-label">${escapeHtml(note.source_name || "")}</span>
              <svg class="icon chevron" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"></polyline></svg>
            </span>
          </div>
          <h4 class="compact-title">${escapeHtml(note.title)}</h4>
          <p class="compact-desc compact-desc-preview">${escapeHtml(note.takeaway)}</p>
        </button>
        <div class="card-body">
          <p class="compact-desc">${escapeHtml(note.takeaway)}</p>
          <div class="news-actions">
            <a class="link-btn" href="${escapeHtml(note.url)}" target="_blank" rel="noopener noreferrer">
              <span>源链接</span>
              <svg class="icon" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>
            </a>
            <button class="mini-btn" data-copy-text="${escapeHtml(`${note.title}\n${note.takeaway}`)}" type="button">复制</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderStatus(data) {
    const stats = data.source_stats || {};
    const llm = data.llm || {};
    els.statusSummary.textContent = `信源 ${stats.ok_sources || 0}/${stats.total_sources || 0} 正常 · 模型 ${llm.model || "--"} · ${data.generated_at_bj || ""}`;
    els.statusGrid.innerHTML = (data.source_status || [])
      .map(
        (s) => `<span class="src-chip ${s.ok ? "" : "fail"}" title="${escapeHtml(s.error || "OK")}">${escapeHtml(s.name)} (${s.kept})</span>`
      )
      .join("");
  }

  function renderBookmarkDrawer() {
    if (!state.bookmarks.length) {
      els.bookmarkList.innerHTML = `<div class="empty-state">还没有收藏条目，展开任意小卡片点「收藏」即可离线回看。</div>`;
      return;
    }
    els.bookmarkList.innerHTML = state.bookmarks
      .map(
        (b, i) => `
        <div class="bm-item">
          <div class="compact-top">
            <span class="compact-kicker">${escapeHtml(b.tag || b.source || "收藏")} · ${escapeHtml(b.savedAt || "")}</span>
            <button class="mini-btn" data-remove-bm="${i}" type="button">移除</button>
          </div>
          <h4 class="compact-title">${escapeHtml(b.title)}</h4>
          ${b.summary ? `<p class="compact-desc">${escapeHtml(b.summary)}</p>` : ""}
          ${b.why ? `<p class="news-why"><strong>关注点</strong>${escapeHtml(b.why)}</p>` : ""}
          <div class="news-actions">
            <a class="link-btn" href="${escapeHtml(b.url)}" target="_blank" rel="noopener noreferrer">源链接</a>
            <span class="source-label">${escapeHtml(b.source || "")}</span>
          </div>
        </div>
      `
      )
      .join("");
  }

  function copyText(txt) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(() => showToast("已复制到剪贴板"));
    } else {
      showToast("当前浏览器不支持自动复制");
    }
  }

  function bindEvents() {
    els.slotTabs.forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.selectedDate) return;
        loadEdition(state.selectedDate, btn.dataset.slot);
      });
    });

    els.dateSelect.addEventListener("change", () => {
      const date = els.dateSelect.value;
      const matchSameSlot = state.index.find((e) => e.date === date && e.slot === state.selectedSlot);
      const fallback = state.index.find((e) => e.date === date);
      const target = matchSameSlot || fallback;
      if (target) loadEdition(target.date, target.slot, target.file);
    });

    els.filterBar.addEventListener("click", (ev) => {
      const btn = ev.target.closest(".filter-pill");
      if (!btn) return;
      const target = btn.dataset.filter;
      state.filter = target;
      els.filterBar.querySelectorAll(".filter-pill").forEach((el) => {
        el.classList.toggle("active", el === btn);
      });
      if (target === "jump-github") {
        els.newsList.classList.add("hidden");
        els.bigtechSection.classList.add("hidden");
        els.githubSection.classList.remove("hidden");
        els.githubSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
        return;
      }
      if (target === "jump-bigtech") {
        els.newsList.classList.add("hidden");
        els.githubSection.classList.add("hidden");
        els.bigtechSection.classList.remove("hidden");
        els.bigtechSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
        return;
      }
      els.newsList.classList.remove("hidden");
      els.bigtechSection.classList.remove("hidden");
      els.githubSection.classList.remove("hidden");
      renderNewsList();
    });

    els.btnToggleAll.addEventListener("click", () => {
      const items = getFilteredItems();
      state.allExpanded = !state.allExpanded;
      if (state.allExpanded) {
        items.forEach((it) => state.expandedIds.add(it.id));
        els.btnToggleAll.textContent = "全部收起";
      } else {
        state.expandedIds.clear();
        els.btnToggleAll.textContent = "全部展开";
      }
      renderNewsList();
    });

    els.newsList.addEventListener("click", (ev) => {
      const toggleBtn = ev.target.closest("[data-toggle-card]");
      if (toggleBtn) {
        const id = toggleBtn.dataset.toggleCard;
        if (state.expandedIds.has(id)) {
          state.expandedIds.delete(id);
        } else {
          state.expandedIds.add(id);
        }
        renderNewsList();
        return;
      }
      const saveBtn = ev.target.closest("[data-save-id]");
      if (saveBtn && state.current) {
        const item = (state.current.items || []).find((x) => x.id === saveBtn.dataset.saveId);
        if (item) toggleBookmark(item);
        return;
      }
      const copyBtn = ev.target.closest("[data-copy-id]");
      if (copyBtn && state.current) {
        const item = (state.current.items || []).find((x) => x.id === copyBtn.dataset.copyId);
        if (item) {
          const body = item.detail || item.summary || "";
          const aiTxt = item.ai_analysis ? `\nAI 解析：${item.ai_analysis}` : "";
          copyText(`${item.title}\n${body}${aiTxt}\n核心结论：${item.why_it_matters || ""}\n来源：${item.source_name || ""}`);
        }
      }
    });

    // Delegate compact card expand/collapse and copy for BigTech, GitHub, DeepNote
    [els.bigtechList, els.githubList, els.deepNoteBody].forEach((container) => {
      container.addEventListener("click", (ev) => {
        const cp = ev.target.closest("[data-copy-text]");
        if (cp) {
          copyText(cp.dataset.copyText || "");
          return;
        }
        const trig = ev.target.closest(".compact-trigger");
        if (trig) {
          const card = trig.closest(".compact-card");
          if (card) card.classList.toggle("expanded");
        }
      });
    });

    els.btnRefresh.addEventListener("click", async () => {
      showToast("正在同步最新一期…");
      await init();
      showToast("已同步最新内容");
    });

    els.btnBookmarks.addEventListener("click", () => {
      renderBookmarkDrawer();
      els.bookmarkDrawer.classList.remove("hidden");
    });

    els.btnCloseDrawer.addEventListener("click", () => {
      els.bookmarkDrawer.classList.add("hidden");
    });

    els.bookmarkDrawer.addEventListener("click", (ev) => {
      if (ev.target === els.bookmarkDrawer) {
        els.bookmarkDrawer.classList.add("hidden");
        return;
      }
      const rmBtn = ev.target.closest("[data-remove-bm]");
      if (rmBtn) {
        const idx = Number(rmBtn.dataset.removeBm);
        state.bookmarks.splice(idx, 1);
        saveBookmarks();
        renderBookmarkDrawer();
        renderNewsList();
      }
    });

    window.addEventListener("beforeinstallprompt", (ev) => {
      ev.preventDefault();
      state.deferredPrompt = ev;
      if (!localStorage.getItem(INSTALL_DISMISS_KEY)) {
        els.installBanner.classList.remove("hidden");
      }
    });

    els.btnInstallPwa.addEventListener("click", async () => {
      if (!state.deferredPrompt) return;
      state.deferredPrompt.prompt();
      await state.deferredPrompt.userChoice;
      state.deferredPrompt = null;
      els.installBanner.classList.add("hidden");
    });

    els.btnDismissInstall.addEventListener("click", () => {
      localStorage.setItem(INSTALL_DISMISS_KEY, "1");
      els.installBanner.classList.add("hidden");
    });
  }

  function registerSw() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }
  }

  init();
})();
