(function () {
  "use strict";

  /* Shared sample data with float.js. */
  const PROFILES = window.MemoryLibraryData.PROFILES;
  const MEMORIES = window.MemoryLibraryData.MEMORIES;
  const TAG_GRAPH = window.MemoryLibraryData.TAG_GRAPH || {
    nodes: [],
    edges: [],
    topCount: 30
  };
  const VIZ_FOCUS_LAYER_LIMIT = 8;
  const VIZ_FOCUS_EDGE_LIMIT = 2;
  const VIZ_FOCUS_RING_GAP = 96;
  const IS_ADMIN = Boolean(window.MemoryLibraryData.IS_ADMIN);
  const CURRENT_USER = window.MemoryLibraryData.CURRENT_USER || {};
  let COUNTDOWN_EVENTS = (window.MemoryLibraryData.COUNTDOWN || []).slice();
  let suppressLibrarySearchLog = false;
  let memorySearchIndex = null;
  let memorySearchIndexPromise = null;
  const APP_BASE = (function () {
    const index = window.location.pathname.indexOf("/proto/");
    return index === -1 ? "" : window.location.pathname.slice(0, index);
  })();

  function logActivity(action, targetType, targetId, title, detail) {
    try {
      const body = new URLSearchParams();
      body.set("csrf_token", (window.MemoryLibraryData && window.MemoryLibraryData.CSRF_TOKEN) || "");
      body.set("action", action);
      body.set("target_type", targetType || "");
      body.set("target_id", targetId == null ? "" : String(targetId));
      body.set("title", title || "");
      body.set("detail", detail || "");
      fetch(APP_BASE + "/api/activity", {
        method: "POST",
        body: body,
        credentials: "same-origin",
        keepalive: true
      }).catch(function () {});
    } catch (error) {}
  }

  function loadMemorySearchIndex() {
    if (memorySearchIndex) return Promise.resolve(memorySearchIndex);
    if (memorySearchIndexPromise) return memorySearchIndexPromise;
    memorySearchIndexPromise = fetch(APP_BASE + "/api/memory-search-index", {
      credentials: "same-origin",
      headers: { Accept: "application/json" }
    }).then(function (response) {
      if (!response.ok) throw new Error("search_index_failed");
      return response.json();
    }).then(function (data) {
      memorySearchIndex = data.items || {};
      return memorySearchIndex;
    }).catch(function () {
      memorySearchIndexPromise = null;
      return null;
    });
    return memorySearchIndexPromise;
  }

  function currentProfileId() {
    const found = Object.keys(PROFILES).find(function (key) {
      return PROFILES[key].user_id === CURRENT_USER.id;
    });
    if (found) return found;
    return CURRENT_USER.role === "owner" ? "owner" : "partner";
  }

  const SURFACING = window.MemoryLibraryData.SURFACING || {
    then: {
      id: "then",
      title: "往期回顾",
      en: "THEN & NOW",
      char: "旧",
      theme: "moss",
      hint: "一年前的今天、上个月的今天、七天前",
      aria: "往期回顾，看看过去的今天",
      entries: []
    },
    heart: {
      id: "heart",
      title: "心动书单",
      en: "HEART LIST",
      char: "心",
      theme: "clay",
      hint: "和权重、近期搜索有关",
      aria: "心动书单，沿着关键词翻开记忆",
      keywords: [],
      entries: []
    },
    hidden: {
      id: "hidden",
      title: "小众独家",
      en: "HIDDEN GEMS",
      char: "隐",
      theme: "wine",
      hint: "很久没被翻开、权重很低的书",
      aria: "小众独家，那些很久没被翻开的书",
      entries: []
    }
  };

  const HOME_LIBRARY_IDS =
    window.MemoryLibraryData.HOME_LIBRARY_IDS ||
    sortedMemoryIds().slice(0, 14);
  const SPINE_WIDTHS = [34, 30, 38, 32, 33, 31, 36, 29, 34, 32, 37, 30, 35, 33];
  const SPINE_HEIGHTS = [190, 170, 206, 181, 160, 198, 176, 186, 164, 202, 174, 192, 168, 188];

  const GROUPS = [
    {
      id: "countdown",
      no: "01",
      title: "倒计时",
      en: "COUNTDOWN",
      width: 160,
      open: "countdown",
      books: [
        {
          kind: "countdown",
          open: "countdown",
          theme: "moss",
          char: "时",
          title: "倒计时",
          en: "COUNTDOWN",
          series: "VOL. 01",
          footer: "EVERY DAY COUNTS",
          poster: "assets/covers/cover-compass.jpg",
          label: "倒计时",
          hint: "翻开日历",
          aria: "倒计时，打开日历与重要节日"
        }
      ]
    },
    {
      id: "surfacing",
      no: "02",
      title: "记忆浮现",
      en: "SURFACING",
      width: 360,
      open: "surfacing",
      books: [
        {
          kind: "fieldbook",
          open: "surfacing",
          theme: "moss",
          char: "浮",
          title: "记忆浮现",
          en: "SURFACING",
          series: "VOL. 02",
          footer: "THREE MEMORY MANUALS",
          poster: "assets/covers/cover-roots.jpg",
          label: "记忆浮现",
          hint: "翻开三本记忆手册",
          aria: "记忆浮现，一本大书，翻开后是三本记忆手册"
        }
      ]
    },
    {
      id: "visualization",
      no: "03",
      title: "记忆可视化",
      en: "OUR FIGURES",
      width: 220,
      open: "visualization",
      books: [
        {
          kind: "visualization",
          open: "visualization",
          theme: "parchment",
          char: "图",
          title: "记忆可视化",
          en: "OUR FIGURES",
          series: "VOL. 03",
          footer: "CHAT STATS",
          poster: "assets/covers/cover-arrow.jpg",
          label: "记忆可视化",
          hint: "摊开图表",
          aria: "记忆可视化，把书摊开看两个人的聊天图表"
        }
      ]
    },
    {
      id: "library",
      no: "04",
      title: "记忆库",
      en: "ARCHIVE",
      width: 560,
      open: "library",
      books: HOME_LIBRARY_IDS.map(function (memoryId, index) {
        const memory = MEMORIES[memoryId];
        return {
          kind: "spine",
          open: "memory",
          memoryId: memoryId,
          theme: memory.theme,
          char: memory.char,
          title: memory.title,
          en: memory.en,
          series: memory.date,
          label: memory.title,
          hint: "翻开",
          aria: "记忆：" + memory.title,
          w: SPINE_WIDTHS[index],
          h: SPINE_HEIGHTS[index]
        };
      })
    },
    {
      id: "personal",
      no: "05",
      title: "个人",
      en: "READER",
      width: 190,
      open: "personal",
      card: true,
      books: []
    }
  ];

  const CHAT_STATS = (window.MemoryLibraryData.CHAT_STATS && window.MemoryLibraryData.CHAT_STATS.total)
    ? window.MemoryLibraryData.CHAT_STATS
    : {
    total: 0,
    text: 0,
    days: 0,
    firstAt: "",
    lastAt: "",
    ownerMessages: 0,
    partnerMessages: 0,
    firstStartedByOwner: 0,
    firstStartedByPartner: 0,
    sessions: 0,
    hours: [],
    monthly: [],
    types: []
      };
  if (typeof CHAT_STATS.peakHour !== "number" && Array.isArray(CHAT_STATS.hours) && CHAT_STATS.hours.length) {
    CHAT_STATS.peakHour = CHAT_STATS.hours.indexOf(Math.max.apply(null, CHAT_STATS.hours));
  }
  if (!CHAT_STATS.peakMonth && Array.isArray(CHAT_STATS.monthly) && CHAT_STATS.monthly.length) {
    const peakMonth = CHAT_STATS.monthly.reduce(function (best, item) {
      return item[1] > best[1] ? item : best;
    }, CHAT_STATS.monthly[0]);
    CHAT_STATS.peakMonth = peakMonth[0];
    CHAT_STATS.peakMonthCount = peakMonth[1];
  }

  const STORY_START = new Date(2026, 0, 1, 0, 0, 0);
  const RELATIONSHIP_START = new Date(2026, 0, 1);

  /* --------------------------------------------------------------------
     Small utilities
     -------------------------------------------------------------------- */

  const $ = function (selector, root) {
    return (root || document).querySelector(selector);
  };

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function formatNumber(n) {
    return Number(n).toLocaleString("en-US");
  }

  function percent(part, whole) {
    if (!whole) return "0";
    return ((part / whole) * 100).toFixed(1).replace(/\.0$/, "");
  }

  function parseDateLabel(label) {
    const parts = String(label).split(".").map(Number);
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function startOfToday() {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }

  function daysUntil(date) {
    return Math.ceil((date.getTime() - startOfToday().getTime()) / 86400000);
  }

  function nextAnnualDate(month, day) {
    const today = startOfToday();
    let year = today.getFullYear();
    let date = new Date(year, month - 1, day);
    if (date < today) {
      year += 1;
      date = new Date(year, month - 1, day);
    }
    return date;
  }

  function storyDays() {
    return Math.floor((startOfToday().getTime() - new Date(2026, 0, 1).getTime()) / 86400000) + 1;
  }

  function relationshipDays() {
    return Math.floor((startOfToday().getTime() - RELATIONSHIP_START.getTime()) / 86400000) + 1;
  }

  function profileSpan(authorId, extraClass) {
    const profile = PROFILES[authorId];
    return '<span class="inline-author ' + esc(profile.fontClass) + (extraClass ? " " + extraClass : "") + '">' + esc(profile.name) + "</span>";
  }

  /* --------------------------------------------------------------------
     DOM references + shelf rendering
     -------------------------------------------------------------------- */

  const shelf = $("#shelf");
  const shelfScroll = $("#shelfScroll");
  const shelfFrame = document.getElementById("shelfFrame");
  const viewLayer = $("#viewLayer");
  const menuLayer = $("#menuLayer");
  const menuButton = $("#menuButton");
  const todayLabel = $("#todayLabel");

  let lastTrigger = null;
  let currentView = null;
  let currentViewOptions = {};
  let menuOpen = false;
  let viewHistory = [];
  let shelfRevealTimer = null;
  const SHELF_SECTION_TARGETS = new Set([
    "countdown",
    "surfacing",
    "visualization",
    "library",
    "personal",
    "chats"
  ]);

  function bookButtonHtml(book) {
    const classes = ["book", "book--" + book.kind, "book--theme-" + book.theme].join(" ");
    const attrs = ['type="button"', 'data-open="' + esc(book.open) + '"'];
    if (book.category) attrs.push('data-category="' + esc(book.category) + '"');
    if (book.memoryId) attrs.push('data-memory="' + esc(book.memoryId) + '"');
    if (book.w || book.h) {
      let style = "";
      if (book.w) style += "--book-w:" + book.w + "px;";
      if (book.h) style += "--book-h:" + book.h + "px;";
      attrs.push('style="' + style + '"');
    }
    const series = book.series ? '<span class="book__series">' + esc(book.series) + "</span>" : "";
    const footer = book.footer ? '<span class="book__footer">' + esc(book.footer) + "</span>" : "";
    const coverVideo = book.video
      ? '<video class="book__cover-video" autoplay muted loop playsinline preload="metadata" poster="' + esc(book.poster || "") + '" aria-hidden="true"><source src="' + esc(book.video) + '" type="video/mp4"></video>'
      : "";
    return (
      '<button class="' + classes + '" ' + attrs.join(" ") + ' aria-label="' + esc(book.aria || book.title) + '">' +
        '<span class="book__cover">' +
          coverVideo +
          series +
          '<span class="book__char" aria-hidden="true">' + esc(book.char) + "</span>" +
          '<span class="book__title">' + esc(book.title) + "</span>" +
          '<span class="book__en">' + esc(book.en) + "</span>" +
          footer +
        "</span>" +
        '<span class="book__label" aria-hidden="true">' +
          '<span class="book__label-title">' + esc(book.label || book.title) + "</span>" +
          '<span class="book__label-hint">' + esc(book.hint || "翻开") + "</span>" +
        "</span>" +
      "</button>"
    );
  }

  function readerCardHtml() {
    const profile = PROFILES.owner;
    return (
      '<button class="shelf-card" type="button" data-open="personal" aria-label="个人，读者证，点击看见读者甲和读者乙的读者卡">' +
        '<span class="mini-reader-card">' +
          '<span class="mini-reader-card__head"><span>记忆图书馆</span><span>No. ' + esc(profile.number) + "</span></span>" +
          '<span class="mini-reader-card__name" title="' + esc(profile.name) + '">' + esc(profile.name) + "</span>" +
          '<span class="mini-reader-card__en">' + esc(profile.en) + "</span>" +
          '<span class="mini-reader-card__meta"><span class="mini-reader-card__dot"></span><span>读者证 · 记忆阅读许可证</span></span>' +
          '<span class="mini-reader-card__sample">' + esc(profile.sample) + "</span>" +
        "</span>" +
        '<span class="book__label" aria-hidden="true">' +
          '<span class="book__label-title">读者证</span>' +
          '<span class="book__label-hint">翻开两位读者</span>' +
        "</span>" +
      "</button>"
    );
  }

  function renderShelf() {
    if (!shelf) return;
    shelf.innerHTML = "";
    shelf.style.gridTemplateColumns = GROUPS.map(function (group) {
      return group.width + "px";
    }).join(" ");

    const plank = document.createElement("div");
    plank.className = "shelf__plank";
    plank.setAttribute("aria-hidden", "true");
    shelf.appendChild(plank);

    GROUPS.forEach(function (group, index) {
      const groupEl = document.createElement("div");
      groupEl.className = "shelf-group";
      groupEl.style.gridColumn = String(index + 1);
      groupEl.style.gridRow = "1";
      groupEl.dataset.group = group.id;
      groupEl.setAttribute("role", "group");
      groupEl.setAttribute("aria-label", group.no + " " + group.title);
      groupEl.innerHTML = group.books.map(bookButtonHtml).join("") + (group.card ? readerCardHtml() : "");
      shelf.appendChild(groupEl);

      const label = document.createElement("button");
      label.className = "shelf-label";
      label.type = "button";
      label.style.gridColumn = String(index + 1);
      label.style.gridRow = "2";
      label.dataset.open = group.open;
      if (group.id === "surfacing") label.dataset.open = "surfacing";
      if (group.id === "library") label.dataset.open = "library";
      label.setAttribute("aria-label", "打开" + group.title);
      label.innerHTML =
        '<span class="shelf-label__num">' + esc(group.no) + "</span>" +
        '<span class="shelf-label__name">' + esc(group.title) + "</span>" +
        '<span class="shelf-label__en">' + esc(group.en) + "</span>";
      shelf.appendChild(label);
    });
  }

  /* --------------------------------------------------------------------
     Menu + menu content
     -------------------------------------------------------------------- */

  function renderMenu() {
    if (!menuLayer) return;
    const items = GROUPS.map(function (group) {
      const extra = group.id === "surfacing" ? ' data-category=""' : "";
      return (
        '<button class="menu-item" type="button" data-open="' + esc(group.open) + '"' + extra + ">" +
          '<span class="menu-item__no">' + esc(group.no) + "</span>" +
          '<span class="menu-item__name">' + esc(group.title) + "</span>" +
          '<span class="menu-item__en">' + esc(group.en) + "</span>" +
        "</button>"
      );
    }).join("");
    const protoIndex = window.location.pathname.indexOf("/proto/");
    const appBase =
      protoIndex === -1 ? "" : window.location.pathname.slice(0, protoIndex);
    const transcriptItem =
      protoIndex !== -1
        ? (
          '<button class="menu-item" type="button" data-open="chats">' +
            '<span class="menu-item__no">06</span>' +
            '<span class="menu-item__name">聊天原文</span>' +
            '<span class="menu-item__en">PRIVATE TRANSCRIPT</span>' +
          "</button>"
        )
        : "";
    const adminItem =
      IS_ADMIN && protoIndex !== -1
        ? (
          '<a class="menu-item" href="' + esc(appBase) + '/admin">' +
            '<span class="menu-item__no">07</span>' +
            '<span class="menu-item__name">馆长日志</span>' +
            '<span class="menu-item__en">CURATOR\'S LOG</span>' +
          "</a>"
        )
        : "";
    const csrfToken =
      (window.MemoryLibraryData && window.MemoryLibraryData.CSRF_TOKEN) || "";
    const logoutItem =
      protoIndex !== -1
        ? (
          '<form class="menu-logout" method="post" action="' + esc(appBase) + '/logout">' +
            '<input type="hidden" name="csrf_token" value="' + esc(csrfToken) + '">' +
            '<button class="menu-item" type="submit">' +
              '<span class="menu-item__no">08</span>' +
              '<span class="menu-item__name">退出登录</span>' +
              '<span class="menu-item__en">SIGN OUT</span>' +
            "</button>" +
          "</form>"
        )
        : "";

    menuLayer.innerHTML =
      '<div class="menu-shade" data-menu-close="true"></div>' +
      '<div class="menu-panel grain-panel" role="dialog" aria-modal="true" aria-label="图书馆目录" tabindex="-1">' +
        '<header class="menu-panel__top">' +
          '<p class="eyebrow">IN THE LIBRARY</p>' +
        "</header>" +
        '<div class="menu-panel__intro">' +
          '<p class="menu-panel__title">目录</p>' +
          '<p class="menu-panel__en">Contents</p>' +
        "</div>" +
        '<nav class="menu-list" aria-label="章节">' + items + transcriptItem + adminItem + logoutItem + "</nav>" +
        '<footer class="menu-panel__foot">' +
          '<span>记忆图书馆 · 只属于两位读者</span>' +
          '<span class="script">Every day, another page.</span>' +
        "</footer>" +
      "</div>";
  }

  function syncModalState() {
    const isOpen = Boolean((viewLayer && !viewLayer.hidden) || menuOpen);
    document.body.classList.toggle("is-modal-open", isOpen);
  }

  function openMenu() {
    if (!menuLayer) return;
    closeView(false);
    menuOpen = true;
    menuLayer.hidden = false;
    menuButton.setAttribute("aria-expanded", "true");
    menuButton.setAttribute("aria-label", "合上目录");
    syncModalState();
    window.requestAnimationFrame(function () {
      const panel = menuLayer.querySelector(".menu-panel");
      if (panel) panel.focus({ preventScroll: true });
    });
  }

  function closeMenu(restoreFocus) {
    if (!menuLayer) return;
    menuOpen = false;
    menuLayer.hidden = true;
    if (menuButton) {
      menuButton.setAttribute("aria-expanded", "false");
      menuButton.setAttribute("aria-label", "打开目录");
      if (restoreFocus !== false) menuButton.focus({ preventScroll: true });
    }
    syncModalState();
  }

  /* --------------------------------------------------------------------
     View shell + opening/closing
     -------------------------------------------------------------------- */

  function viewShell(className, kicker, title, body, options) {
    const opts = options || {};
    const after = opts.after || "";
    return (
      '<section class="view ' + className + '" role="dialog" aria-modal="true" aria-label="' + esc(title) + '" tabindex="-1">' +
        '<div class="view__shade" data-close="true"></div>' +
        '<div class="view__scroll">' +
          '<div class="view__frame ' + (opts.frameClass || "") + '">' +
            '<header class="view__header">' +
              '<div class="view__heading">' +
                '<h2 class="view__title">' + esc(title) + "</h2>" +
              "</div>" +
            "</header>" +
            body +
          "</div>" +
        "</div>" +
        '<button class="view__close" type="button" data-close="true" aria-label="关闭">' +
          '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5 19 19M19 5 5 19"/></svg>' +
        "</button>" +
        after +
        "</section>"
    );
  }

  function floatingFrameView(src, title, label) {
    return (
      '<section class="view view--floating" role="dialog" aria-modal="true" aria-label="' + esc(label || "记忆浮现") + '" tabindex="-1">' +
        '<iframe class="floating-frame" src="' + esc(src || "float.html") + '" title="' + esc(title || "记忆浮现：三本记忆手册") + '"></iframe>' +
      "</section>"
    );
  }

  function memoryViewAsBook(memoryId) {
    const memory = MEMORIES[memoryId];
    if (!memory) return floatingFrameView("float.html?v=20261229a", "记忆浮现：三本记忆手册", "记忆浮现");
    return floatingFrameView(
      "float.html?memory=" + encodeURIComponent(memoryId) + "&v=20261229a",
      memory.title + " · 翻开的记忆",
      "记忆：" + memory.title
    );
  }

  function viewContent(type, options) {
    switch (type) {
      case "countdown":
        return countdownView();
      case "surfacing":
    return floatingFrameView("float.html?v=20261229a", "记忆浮现：三本记忆手册", "记忆浮现");
      case "visualization":
        return visualizationView();
      case "library":
        return libraryView();
      case "chats":
        return floatingFrameView(APP_BASE + "/chats?embed=1&v=20261216a", "聊天原文", "聊天原文");
      case "memory":
        return memoryViewAsBook(options && options.memoryId);
      case "personal":
        return personalView();
      default:
        return "";
    }
  }

  function bindView(type, options) {
    if (type === "library") bindLibrary();
    else if (type === "countdown") bindCountdown();
    else if (type === "personal") bindPersonal();
    else if (type === "visualization") bindVisualization();
  }

  function captureViewState() {
    const state = {
      type: currentView,
      options: Object.assign({}, currentViewOptions),
      trigger: lastTrigger || null
    };
    if (currentView === "library" && viewLayer) {
      const input = viewLayer.querySelector("#librarySearch");
      if (input) state.options.query = input.value;
      state.options.scrollTop = viewLayer.scrollTop;
    }
    return state;
  }

  function openView(type, options, trigger, pushHistory) {
    if (!viewLayer) return;
    const opts = options || {};
    if (pushHistory !== false && currentView && !viewLayer.hidden && currentView !== type) {
      viewHistory.push(captureViewState());
    }
    closeMenu(false);
    const html = viewContent(type, opts);
    if (!html) return;
    if (trigger) lastTrigger = trigger;
    currentView = type;
    currentViewOptions = opts;
    viewLayer.innerHTML = html;
    viewLayer.hidden = false;
    document.body.classList.add("is-view-open");
    syncModalState();
    bindView(type, opts);
    if (type === "library") {
      const input = viewLayer.querySelector("#librarySearch");
      if (input && opts.query) {
        input.value = opts.query;
        suppressLibrarySearchLog = true;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        suppressLibrarySearchLog = false;
      }
    }
    if (typeof opts.scrollTop === "number") {
      window.requestAnimationFrame(function () {
        viewLayer.scrollTop = opts.scrollTop;
      });
    }
    window.requestAnimationFrame(function () {
      const focusTarget = viewLayer.querySelector(".view");
      if (focusTarget) focusTarget.focus({ preventScroll: true });
    });
  }

  function closeView(restoreFocus) {
    if (!viewLayer) return;
    if (viewHistory.length) {
      const previous = viewHistory.pop();
      openView(previous.type, previous.options, previous.trigger, false);
      return;
    }
    viewLayer.hidden = true;
    viewLayer.innerHTML = "";
    document.body.classList.remove("is-view-open");
    currentView = null;
    currentViewOptions = {};
    if (shelfFrame && shelfFrame.contentWindow) {
      shelfFrame.contentWindow.postMessage({ type: "shelf:close" }, "*");
    }
    syncModalState();
    if (restoreFocus !== false && lastTrigger && document.contains(lastTrigger)) {
      lastTrigger.focus({ preventScroll: true });
    }
    lastTrigger = null;
  }

  function handleOpenData(dataset, trigger) {
    const target = dataset.open;
    if (!target) return;
    const options = {};
    if (dataset.category) options.category = dataset.category;
    if (dataset.memory) options.memoryId = dataset.memory;
    openView(target, options, trigger);
  }

  /* --------------------------------------------------------------------
     Home page events
     -------------------------------------------------------------------- */

  if (shelf) {
    shelf.addEventListener("click", function (event) {
      const labelButton = event.target.closest(".shelf-label");
      if (labelButton) {
        handleOpenData(labelButton.dataset, labelButton);
        return;
      }

      const book = event.target.closest(".book, .shelf-card");
      if (!book) return;
      handleOpenData(book.dataset, book);
      shelf.querySelectorAll(".is-pulled").forEach(function (el) {
        el.classList.remove("is-pulled");
      });
    });

  }

  /* Drag the shelf with a mouse or pen; touch keeps native horizontal scrolling. */
  if (shelfScroll) {
    let drag = null;
    let suppressClick = false;
    let suppressTimer = 0;
    shelfScroll.addEventListener("pointerdown", function (event) {
      if (event.pointerType === "touch") return;
      if (event.button !== undefined && event.button !== 0) return;
      drag = {
        id: event.pointerId,
        startX: event.clientX,
        startScroll: shelfScroll.scrollLeft,
        moved: false
      };
      shelfScroll.classList.add("is-dragging");
      window.clearTimeout(suppressTimer);
    });
    window.addEventListener("pointermove", function (event) {
      if (!drag || event.pointerId !== drag.id) return;
      const dx = event.clientX - drag.startX;
      if (Math.abs(dx) > 4) drag.moved = true;
      if (!drag.moved) return;
      shelfScroll.scrollLeft = drag.startScroll - dx;
      event.preventDefault();
    }, { passive: false });
    function endDrag(event) {
      if (!drag || event.pointerId !== drag.id) return;
      suppressClick = drag.moved;
      drag = null;
      shelfScroll.classList.remove("is-dragging");
      if (suppressClick) {
        suppressTimer = window.setTimeout(function () {
          suppressClick = false;
        }, 80);
      }
    }
    window.addEventListener("pointerup", endDrag);
    window.addEventListener("pointercancel", endDrag);
    shelfScroll.addEventListener("click", function (event) {
      if (!suppressClick) return;
      event.preventDefault();
      event.stopPropagation();
    }, true);
  }

  if (menuButton) {
    menuButton.addEventListener("click", function () {
      if (menuOpen) closeMenu();
      else openMenu();
    });
  }

  if (menuLayer) {
    menuLayer.addEventListener("click", function (event) {
      if (event.target.closest(".menu-logout")) return;
      if (event.target.closest("[data-menu-close]")) {
        closeMenu();
        return;
      }
      const item = event.target.closest(".menu-item");
      if (item) {
        const dataset = item.dataset;
        closeMenu(false);
        lastTrigger = menuButton || null;
        if (
          SHELF_SECTION_TARGETS.has(dataset.open) &&
          !dataset.memory &&
          dataset.open !== "surfacing" &&
          shelfFrame &&
          shelfFrame.contentWindow
        ) {
          shelfFrame.contentWindow.postMessage(
            { type: "shelf:reveal", target: dataset.open },
            "*"
          );
          window.clearTimeout(shelfRevealTimer);
          shelfRevealTimer = window.setTimeout(function () {
            shelfRevealTimer = null;
            if (!viewLayer || viewLayer.hidden) handleOpenData(dataset, null);
          }, 1900);
          return;
        }
        handleOpenData(dataset, null);
      }
    });
  }

  if (viewLayer) {
    viewLayer.addEventListener("click", function (event) {
      const close = event.target.closest("[data-close]");
      if (close) {
        event.preventDefault();
        closeView();
        return;
      }
      const openTarget = event.target.closest("[data-open]");
      if (openTarget) {
        event.preventDefault();
        handleOpenData(openTarget.dataset, null);
      }
    });
  }

  window.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    const composer = viewLayer && !viewLayer.hidden
      ? viewLayer.querySelector("#countdownComposer:not([hidden])")
      : null;
    if (composer) {
      composer.hidden = true;
      const pen = viewLayer.querySelector("#countdownPen");
      if (pen) pen.focus({ preventScroll: true });
      return;
    }
    if (viewLayer && !viewLayer.hidden) {
      closeView();
      return;
    }
    if (menuOpen) closeMenu();
  });

  window.addEventListener("message", function (event) {
    const data = event.data;
    if (data && typeof data === "object" && data.type === "chats-float:close") {
      const frame = viewLayer ? viewLayer.querySelector(".floating-frame") : null;
      if (frame && event.source === frame.contentWindow && currentView === "chats") {
        closeView();
      }
      return;
    }
    if (!data || typeof data !== "object" || data.type !== "memory-float:close") return;
    const frame = viewLayer ? viewLayer.querySelector(".floating-frame") : null;
    if (frame && event.source === frame.contentWindow && (currentView === "surfacing" || currentView === "memory")) {
      closeView();
    }
  });

  window.addEventListener("message", function (event) {
    if (event.origin !== window.location.origin) return;
    if (!shelfFrame || event.source !== shelfFrame.contentWindow) return;
    const data = event.data;
    if (!data || typeof data !== "object") return;
    if (data.type === "shelf:menu") {
      if (menuOpen) closeMenu();
      else openMenu();
      return;
    }
    if (data.type !== "shelf:open") return;
    window.clearTimeout(shelfRevealTimer);
    shelfRevealTimer = null;
    if (data.target === "memory") {
      if (data.memoryId && MEMORIES[data.memoryId]) {
        openView("memory", { memoryId: data.memoryId }, shelfFrame);
      }
      return;
    }
    if (data.target === "chats") {
      openView("chats", {}, shelfFrame);
      return;
    }
    if (data.target === "admin") {
      window.location.href = APP_BASE + "/admin";
      return;
    }
    if (["countdown", "surfacing", "visualization", "library", "personal"].includes(data.target)) {
      openView(data.target, {}, shelfFrame);
    }
  });

  if (todayLabel) {
    const now = new Date();
    todayLabel.textContent = new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "long",
      day: "numeric"
    }).format(now);
  }

  /* --------------------------------------------------------------------
     View implementations (filled below)
     -------------------------------------------------------------------- */

  /* --------------------------------------------------------------------
     Countdown view
     -------------------------------------------------------------------- */

  const FIXED_FESTIVALS = [
    { name: "元旦", en: "New Year's Day", month: 1, day: 1 },
    { name: "情人节", en: "Valentine's Day", month: 2, day: 14 },
    { name: "520", en: "May 20", month: 5, day: 20 },
    { name: "儿童节", en: "Children's Day", month: 6, day: 1 },
    { name: "国庆", en: "National Day", month: 10, day: 1 },
    { name: "圣诞", en: "Christmas", month: 12, day: 25 }
  ];
  const CUSTOM_EVENTS_KEY = "memory-library-countdown-events-v1";

  function formatDateCN(date) {
    return new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "long",
      day: "numeric"
    }).format(date);
  }

  function fixedFestivals() {
    return FIXED_FESTIVALS.map(function (festival) {
      const date = nextAnnualDate(festival.month, festival.day);
      return {
        name: festival.name,
        en: festival.en,
        month: festival.month,
        day: festival.day,
        date: date
      };
    }).sort(function (a, b) {
      return a.date.getTime() - b.date.getTime();
    });
  }

  function loadCustomEvents() {
    return COUNTDOWN_EVENTS.filter(function (event) {
      return event && typeof event.name === "string" && /^\d{4}-\d{2}-\d{2}$/.test(event.date || "");
    });
  }

  function customCountdownEvents() {
    return loadCustomEvents().map(function (event) {
      const parts = event.date.split("-").map(Number);
      const month = parts[1];
      const day = parts[2];
      let date;
      if (event.repeat) {
        date = nextAnnualDate(month, day);
      } else {
        date = new Date(parts[0], month - 1, day);
        if (date < startOfToday()) return null;
      }
      return {
        name: event.name,
        en: "A day of our own",
        month: month,
        day: day,
        date: date,
        custom: true,
        author: event.author || null
      };
    }).filter(Boolean);
  }

  function allCountdownEvents() {
    return fixedFestivals().concat(customCountdownEvents()).sort(function (a, b) {
      return a.date.getTime() - b.date.getTime();
    });
  }

  function countdownComposerHtml() {
    return (
      '<div class="countdown-composer" id="countdownComposer" hidden>' +
        '<div class="countdown-composer__shade" data-composer-close="true"></div>' +
        '<div class="composer-book" role="dialog" aria-modal="true" aria-label="新增纪念日">' +
          '<section class="composer-book__page composer-book__page--left">' +
            '<p class="composer-book__eyebrow">EX LIBRIS</p>' +
            '<span class="composer-book__mark" aria-hidden="true">忆</span>' +
            '<h3 class="composer-book__title">写下一个日子</h3>' +
            '<p class="composer-book__en">A Day to Keep</p>' +
            '<p class="composer-book__quote">有些日子还没到，<br>但已经值得被圈起来。</p>' +
          "</section>" +
          '<section class="composer-book__page composer-book__page--right">' +
            '<form class="composer-form" id="countdownForm" novalidate>' +
              '<p class="composer-book__eyebrow">NEW DATE</p>' +
              '<h3>新增纪念日</h3>' +
              '<label class="composer-field"><span>名字</span><input name="name" type="text" maxlength="18" placeholder="比如：第一次一起看海" autocomplete="off" required></label>' +
              '<label class="composer-field"><span>日期</span><input name="date" type="date" required></label>' +
              '<label class="composer-check"><input name="repeat" type="checkbox" checked><span>每年重复</span></label>' +
              '<p class="composer-error" id="composerError" role="alert"></p>' +
              '<button class="composer-submit" type="submit"><span>写入日历</span><span>Save</span></button>' +
              '<p class="composer-hint">点击书页外，轻轻合上。</p>' +
            "</form>" +
          "</section>" +
        "</div>" +
      "</div>"
    );
  }

  function calendarMonthHtml(year, month, events) {
    const first = new Date(year, month, 1);
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const startOffset = (first.getDay() + 6) % 7; /* Monday-first */
    const today = new Date();
    const eventMap = {};
    events.forEach(function (event) {
      if (event.date.getFullYear() === year && event.date.getMonth() === month) {
        const date = event.date.getDate();
        if (!eventMap[date]) eventMap[date] = [];
        eventMap[date].push(event.name);
      }
    });

    let cells = "";
    for (let i = 0; i < startOffset; i += 1) {
      cells += '<span class="cal-day cal-day--blank" aria-hidden="true"></span>';
    }
    for (let day = 1; day <= daysInMonth; day += 1) {
      const isToday = today.getFullYear() === year && today.getMonth() === month && today.getDate() === day;
      const eventNames = eventMap[day] || [];
      const eventName = eventNames.join("、");
      const classes = ["cal-day"];
      if (isToday) classes.push("is-today");
      if (eventName) classes.push("has-event");
      cells +=
        '<span class="' + classes.join(" ") + '"' +
        (eventName ? ' title="' + esc(eventName) + '"' : "") +
        ' aria-label="' + day + "日" + (eventName ? "，" + esc(eventName) : "") + '">' +
          day +
          (eventName ? '<i aria-hidden="true"></i>' : "") +
        "</span>";
    }
    for (let i = (startOffset + daysInMonth) % 7; i !== 0 && i < 7; i += 1) {
      cells += '<span class="cal-day cal-day--blank" aria-hidden="true"></span>';
    }

    return (
      '<div class="mini-calendar">' +
        '<div class="mini-calendar__head">' +
          '<span>' + esc(new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long" }).format(first)) + "</span>" +
          '<span>MON — SUN</span>' +
        "</div>" +
        '<div class="mini-calendar__weekdays">' +
          ["一", "二", "三", "四", "五", "六", "日"].map(function (day) {
            return "<span>" + day + "</span>";
          }).join("") +
        "</div>" +
        '<div class="mini-calendar__grid">' + cells + "</div>" +
        '<div class="mini-calendar__legend"><span><i class="legend-today"></i>今天</span><span><i class="legend-event"></i>日子</span></div>' +
      "</div>"
    );
  }

  function countdownView() {
    const events = allCountdownEvents();
    const next = events[0];
    const now = new Date();
    const upcoming = events.map(function (festival) {
      const profile = festival.author ? PROFILES[festival.author] : null;
      const dot = profile
        ? '<span class="countdown-profile-dot" style="background:' + esc(profile.color) + '"></span>'
        : "";
      const font = profile ? ' style="font-family:' + esc(profile.fontFamily) + '"' : "";
      return (
        "<li>" +
          '<span class="countdown-event__name">' + dot + "<span" + font + ">" + esc(festival.name) + "</span></span>" +
          '<span class="countdown-event__date">' + esc(formatDateCN(festival.date)) + "</span>" +
          '<strong>' + daysUntil(festival.date) + " 天</strong>" +
        "</li>"
      );
    }).join("");
    const nextProfile = next && next.author ? PROFILES[next.author] : null;
    const nextName = next
      ? '<p class="countdown-hero__name">' +
        (nextProfile
          ? '<span class="countdown-profile-dot" style="background:' + esc(nextProfile.color) + '"></span>'
          : "") +
        "<span" +
        (nextProfile ? ' style="font-family:' + esc(nextProfile.fontFamily) + '"' : "") +
        ">" +
        esc(next.name) +
        "</span></p>"
      : "";
    const body =
      '<div class="countdown-book">' +
        '<div class="countdown-layout">' +
          '<section class="countdown-page countdown-page--left">' +
            '<div class="countdown-hero">' +
              '<p class="countdown-hero__label">下一个日子</p>' +
              nextName +
              '<div class="countdown-hero__number" aria-label="下一个日子，' + (next ? esc(next.name) : "未定") + '，还有' + (next ? daysUntil(next.date) : 0) + '天">' +
                "<span>" + (next ? daysUntil(next.date) : "—") + "</span><small>天</small>" +
              "</div>" +
              (next ? '<p class="countdown-hero__date">' + esc(formatDateCN(next.date)) + "</p>" : "") +
            "</div>" +
            '<div class="countdown-anniversary">' +
              '<span class="countdown-anniversary__label">纪念日</span>' +
              "<strong>第 " + relationshipDays() + " 天</strong>" +
              "<small>从 2026.01.01 的纪念日算起</small>" +
            "</div>" +
            '<div class="countdown-prologue">' +
              '<span class="countdown-prologue__label">序章</span>' +
              "<small>第 " + storyDays() + " 天 · 从 2026.01.01 的第一条消息开始</small>" +
            "</div>" +
          "</section>" +
          '<aside class="countdown-page countdown-page--right">' +
            calendarMonthHtml(now.getFullYear(), now.getMonth(), events) +
            '<div class="countdown-upcoming">' +
              '<p class="countdown-upcoming__title">接下来的日子</p>' +
              "<ul>" + upcoming + "</ul>" +
            "</div>" +
          "</aside>" +
        "</div>" +
        '<button class="countdown-pen" id="countdownPen" type="button" aria-label="添加纪念日" title="添加纪念日">' +
          '<svg viewBox="0 0 44 150" aria-hidden="true">' +
            '<path class="pen-body" d="M22 10C31 30 32 55 28 80L22 112 16 80C12 55 13 30 22 10Z"></path>' +
            '<path class="pen-band" d="M16 58h12M15.5 84h13"></path>' +
            '<path class="pen-nib" d="M17 112h10l-5 30z"></path>' +
            '<circle class="pen-nib-dot" cx="22" cy="123" r="1.7"></circle>' +
          "</svg>" +
          '<span class="countdown-pen__label">记一笔</span>' +
        "</button>" +
      "</div>" +
      '<p class="countdown-note">点书本右侧的笔，写下一个只属于你们的日子。</p>';
    return viewShell("view--countdown", "01 / COUNTDOWN", "倒计时", body, { after: countdownComposerHtml() });
  }

  function bindCountdown() {
    if (!viewLayer) return;
    const pen = viewLayer.querySelector("#countdownPen");
    const composer = viewLayer.querySelector("#countdownComposer");
    const form = viewLayer.querySelector("#countdownForm");
    const error = viewLayer.querySelector("#composerError");
    if (!pen || !composer) return;

    function closeComposer() {
      composer.hidden = true;
      pen.focus({ preventScroll: true });
    }

    function openComposer() {
      if (error) error.textContent = "";
      composer.hidden = false;
      window.requestAnimationFrame(function () {
        const input = form ? form.elements.name : null;
        if (input) input.focus({ preventScroll: true });
      });
    }

    pen.addEventListener("click", openComposer);

    composer.addEventListener("click", function (event) {
      if (event.target.closest("[data-composer-close]")) closeComposer();
    });

    if (form) {
      form.addEventListener("submit", async function (event) {
        event.preventDefault();
        const name = form.elements.name.value.trim();
        const date = form.elements.date.value;
        const repeat = form.elements.repeat.checked;
        if (!name) {
          if (error) error.textContent = "先给这个日子起个名字。";
          form.elements.name.focus();
          return;
        }
        if (!date) {
          if (error) error.textContent = "请选择一个日期。";
          form.elements.date.focus();
          return;
        }
        try {
          const body = new FormData();
          body.append("csrf_token", (window.MemoryLibraryData && window.MemoryLibraryData.CSRF_TOKEN) || "");
          body.append("name", name);
          body.append("date", date);
          body.append("repeat", repeat ? "1" : "");
          const response = await fetch("/api/countdown", {
            method: "POST",
            body: body,
            credentials: "same-origin",
            headers: { Accept: "application/json" }
          });
          const result = await response.json();
          if (!response.ok || !result.ok) {
            if (error) error.textContent = (result && result.errors && result.errors.join(" ")) || "这个日子没有保存成功，请重试。";
            return;
          }
          COUNTDOWN_EVENTS = result.events || [];
          composer.hidden = true;
          openView("countdown", {}, null);
        } catch (networkError) {
          if (error) error.textContent = "这个日子没有保存成功，请检查网络后重试。";
          return;
        }
      });
    }
  }

  async function migrateLegacyCountdownEvents() {
    let legacy;
    try {
      legacy = JSON.parse(window.localStorage.getItem(CUSTOM_EVENTS_KEY) || "[]");
    } catch (error) {
      return;
    }
    if (!Array.isArray(legacy) || !legacy.length) return;
    const existing = new Set(
      COUNTDOWN_EVENTS.map(function (event) {
        return [event.name, event.date, Boolean(event.repeat)].join("|");
      })
    );
    const remaining = [];
    for (const event of legacy) {
      if (!event || typeof event.name !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(event.date || "")) {
        continue;
      }
      const key = [event.name, event.date, Boolean(event.repeat)].join("|");
      if (existing.has(key)) continue;
      try {
        const body = new FormData();
        body.append("csrf_token", (window.MemoryLibraryData && window.MemoryLibraryData.CSRF_TOKEN) || "");
        body.append("name", event.name);
        body.append("date", event.date);
        body.append("repeat", event.repeat ? "1" : "");
        const response = await fetch("/api/countdown", {
          method: "POST",
          body: body,
          credentials: "same-origin",
          headers: { Accept: "application/json" }
        });
        const result = await response.json();
        if (!response.ok || !result.ok) {
          remaining.push(event);
          continue;
        }
        COUNTDOWN_EVENTS = result.events || [];
        existing.add(key);
      } catch (error) {
        remaining.push(event);
      }
    }
    try {
      if (remaining.length) {
        window.localStorage.setItem(CUSTOM_EVENTS_KEY, JSON.stringify(remaining));
      } else {
        window.localStorage.removeItem(CUSTOM_EVENTS_KEY);
      }
    } catch (error) {}
  }

  /* --------------------------------------------------------------------
     Memory surfacing view
     -------------------------------------------------------------------- */

  function storySnippet(memory) {
    const text = String(memory.story || "").replace(/\{\{hl\}\}|\{\{\/hl\}\}/g, "");
    return text.length > 52 ? text.slice(0, 52) + "…" : text;
  }

  function surfacingBookHtml(category) {
    return (
      '<button class="book surfacing-book book--theme-' + esc(category.theme) + '" type="button" data-surfacing="' + esc(category.id) + '" aria-label="抽取' + esc(category.title) + '">' +
        '<span class="book__cover">' +
          '<span class="book__series">' + esc(category.en) + "</span>" +
          '<span class="book__char" aria-hidden="true">' + esc(category.char) + "</span>" +
          '<span class="book__title">' + esc(category.title) + "</span>" +
          '<span class="book__en">' + esc(category.en) + "</span>" +
        "</span>" +
        '<span class="book__label" aria-hidden="true">' +
          '<span class="book__label-title">' + esc(category.title) + "</span>" +
          '<span class="book__label-hint">抽出来看看</span>' +
        "</span>" +
      "</button>"
    );
  }

  function surfacingEmptyHtml() {
    return (
      '<div class="surfacing-empty">' +
        '<p class="eyebrow">THREE WAYS TO REMEMBER</p>' +
        "<h3>抽出一本<br>翻开今天的记忆</h3>" +
        "<p>往期回顾 · 心动书单 · 小众独家</p>" +
      "</div>"
    );
  }

  function surfacingDetailHtml(categoryId) {
    const category = SURFACING[categoryId];
    if (!category) return surfacingEmptyHtml();
    const entries = category.entries.map(function (entry) {
      const memory = MEMORIES[entry.memoryId];
      if (!memory) return "";
      return (
        '<button class="surfacing-entry" type="button" data-open="memory" data-memory="' + esc(entry.memoryId) + '">' +
          '<span class="surfacing-entry__copy">' +
            '<span class="surfacing-entry__stamp">' + esc(entry.label) + "</span>" +
            '<span class="surfacing-entry__title">' + esc(memory.title) + "</span>" +
            '<span class="surfacing-entry__meta">' + esc(entry.meta) + "</span>" +
          "</span>" +
          '<span class="surfacing-entry__arrow" aria-hidden="true">↗</span>' +
        "</button>"
      );
    }).join("");
    const footNote = category.footNote || (category.id === "then"
      ? "同月同日、上月同日、七天前"
      : category.id === "heart"
        ? "按最近搜索和权重浮现的三条记忆"
        : "很久没被翻开、权重低的记忆");

    let keywordGrid = "";
    if (category.keywords) {
      const activeLabels = category.entries.map(function (entry) {
        return entry.label;
      });
      keywordGrid =
        '<div class="keyword-grid" aria-label="近期搜索关键词">' +
        category.keywords.map(function (keyword) {
          const active = activeLabels.indexOf(keyword) !== -1;
          return '<span class="' + (active ? "is-active" : "") + '">' + esc(keyword) + "</span>";
        }).join("") +
        "</div>";
    }

    return (
      '<div class="surfacing-detail__inner">' +
        '<p class="eyebrow">' + esc(category.en) + "</p>" +
        "<h3>" + esc(category.title) + "</h3>" +
        '<p class="surfacing-detail__hint">' + esc(category.hint) + "</p>" +
        keywordGrid +
        '<div class="surfacing-entries">' + entries + "</div>" +
        '<p class="surfacing-detail__foot">' + esc(footNote) + "</p>" +
      "</div>"
    );
  }

  function surfacingView(options) {
    const selected = options && SURFACING[options.category] ? options.category : "";
    const books = Object.keys(SURFACING).map(function (key) {
      return surfacingBookHtml(SURFACING[key]);
    }).join("");
    const body =
      '<div class="surfacing-room" data-selected="' + esc(selected) + '">' +
        '<div class="surfacing-word" aria-hidden="true">记忆</div>' +
        '<div class="surfacing-books">' + books + "</div>" +
        '<aside class="surfacing-detail" id="surfacingDetail" aria-live="polite">' +
          (selected ? surfacingDetailHtml(selected) : surfacingEmptyHtml()) +
        "</aside>" +
      "</div>";
    return viewShell("view--surfacing", "02 / SURFACING", "记忆浮现", body);
  }

  function bindSurfacing(options) {
    const room = viewLayer.querySelector(".surfacing-room");
    if (!room) return;
    const detail = room.querySelector("#surfacingDetail");
    const buttons = Array.prototype.slice.call(room.querySelectorAll("[data-surfacing]"));
    function select(categoryId) {
      if (!SURFACING[categoryId]) return;
      room.dataset.selected = categoryId;
      buttons.forEach(function (button) {
        const on = button.dataset.surfacing === categoryId;
        button.classList.toggle("is-selected", on);
        button.setAttribute("aria-pressed", String(on));
      });
      if (detail) detail.innerHTML = surfacingDetailHtml(categoryId);
    }
    buttons.forEach(function (button) {
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", function () {
        select(button.dataset.surfacing);
      });
    });
    if (options && options.category && SURFACING[options.category]) {
      select(options.category);
    }
  }

  /* --------------------------------------------------------------------
     Library index + reading page
     -------------------------------------------------------------------- */

  function sortedMemoryIds() {
    return Object.keys(MEMORIES).sort(function (a, b) {
      const byDate = MEMORIES[b].date.localeCompare(MEMORIES[a].date);
      if (byDate !== 0) return byDate;
      return (MEMORIES[b].id || 0) - (MEMORIES[a].id || 0);
    });
  }

  function libraryNumberMap() {
    const ids = sortedMemoryIds();
    const total = ids.length;
    const numbers = Object.create(null);
    ids.forEach(function (id, index) {
      numbers[id] = total - index;
    });
    return numbers;
  }

  function libraryCardHtml(memoryId, number) {
    const memory = MEMORIES[memoryId];
    const cardNumber = number == null ? memory.id || "" : number;
    const searchBlob = [
      memory.title,
      memory.fullTitle || "",
      memory.en,
      memory.fullEn || "",
      memory.tags.join(" "),
      String(memory.story || "").replace(/\{\{hl\}\}|\{\{\/hl\}\}/g, "")
    ].join(" ").toLowerCase();
    return (
      '<button class="library-card library-card--theme-' + esc(memory.theme) + '" type="button" data-open="memory" data-memory="' + esc(memoryId) + '" data-search="' + esc(searchBlob) + '" aria-label="编号 ' + esc(String(cardNumber)) + '，打开记忆：' + esc(memory.title) + '">' +
        '<span class="library-card__top"><span class="library-card__number">' + esc(String(cardNumber)) + "</span><span>" + esc(memory.date) + " · 馆藏</span></span>" +
        '<span class="library-card__title">' + esc(memory.title) + "</span>" +
        '<span class="library-card__en">' + esc(memory.en) + "</span>" +
        '<span class="library-card__tags">' + esc(memory.tags.join(" · ")) + "</span>" +
      "</button>"
    );
  }

  function libraryView() {
    const ids = sortedMemoryIds();
    const body =
      '<div class="library-toolbar">' +
        '<label class="library-search">' +
          '<span>在记忆库中检索</span>' +
          '<input id="librarySearch" type="search" placeholder="比如：雨、旧书店、生日…" autocomplete="off">' +
        "</label>" +
        '<div class="library-meta"><span id="libraryCount">本库收录 ' + ids.length + " 条</span></div>" +
      "</div>" +
      '<div class="library-grid" id="libraryGrid"></div>' +
      '<p class="library-more-row"><button class="library-more" id="libraryMore" type="button" hidden>加载更多</button></p>' +
      '<p class="library-empty" id="libraryEmpty" hidden>没有找到这段记忆。换一个词试试。</p>' +
      '<p class="library-foot">这些记忆由聊天记录提取；点开一本，读你们真实的日子。</p>';
    return viewShell("view--library", "04 / ARCHIVE", "记忆库", body, { frameClass: "view__frame--library" });
  }

  function bindLibrary() {
    const input = viewLayer.querySelector("#librarySearch");
    const grid = viewLayer.querySelector("#libraryGrid");
    const more = viewLayer.querySelector("#libraryMore");
    const count = viewLayer.querySelector("#libraryCount");
    const empty = viewLayer.querySelector("#libraryEmpty");
    if (!input || !grid) return;

    const pageSize = 60;
    const numbers = libraryNumberMap();
    const entries = sortedMemoryIds().map(function (memoryId) {
      const memory = MEMORIES[memoryId];
      return {
        id: memoryId,
        number: numbers[memoryId],
        search: [
          memory.title,
          memory.fullTitle || "",
          memory.en,
          memory.fullEn || "",
          memory.tags.join(" ")
        ].join(" ").toLowerCase()
      };
    });
    let filtered = entries;
    let rendered = 0;

    function updateMeta() {
      const query = input.value.trim();
      if (count) {
        count.textContent = query
          ? "找到 " + filtered.length + " 条"
          : "本库收录 " + entries.length + " 条";
      }
      if (empty) empty.hidden = filtered.length !== 0;
      if (more) more.hidden = rendered >= filtered.length;
    }

    function appendPage() {
      const page = filtered.slice(rendered, rendered + pageSize);
      if (!page.length) {
        updateMeta();
        return;
      }
      grid.insertAdjacentHTML("beforeend", page.map(function (entry) {
        return libraryCardHtml(entry.id, entry.number);
      }).join(""));
      rendered += page.length;
      updateMeta();
    }

    function filter() {
      const query = input.value.trim().toLowerCase();
      filtered = query
        ? entries.filter(function (entry) {
            return entry.search.indexOf(query) !== -1;
          })
        : entries;
      rendered = 0;
      grid.innerHTML = "";
      appendPage();
      updateMeta();
    }

    appendPage();
    let searchLogTimer = null;
    let lastLoggedSearch = "";
    input.addEventListener("input", function () {
      filter();
      if (suppressLibrarySearchLog) return;
      window.clearTimeout(searchLogTimer);
      const query = input.value.trim();
      if (!query) {
        lastLoggedSearch = "";
        return;
      }
      if (query === lastLoggedSearch) return;
      searchLogTimer = window.setTimeout(function () {
        if (input.value.trim() !== query) return;
        if (query === lastLoggedSearch) return;
        lastLoggedSearch = query;
        logActivity("search_memory", "library", "", "记忆库", query);
      }, 1000);
    });
    if (more) more.addEventListener("click", appendPage);
    loadMemorySearchIndex().then(function (index) {
      if (!index) return;
      entries.forEach(function (entry) {
        entry.search += " " + (index[entry.id] || "");
      });
      if (input.value.trim()) filter();
    });
  }

  function storyHtml(memory, memoryId) {
    let html = esc(memory.story || "");
    html = html.replace(/\{\{hl\}\}([\s\S]*?)\{\{\/hl\}\}/g, function (_, marked) {
      return (
        '<mark class="highlight highlight--' + esc(memory.highlightColor || "owner") + '" tabindex="0" role="button" data-note-memory="' + esc(memoryId) + '">' +
          marked +
        "</mark>"
      );
    });
    html = html.replace(/\n/g, "</p><p>");
    return "<p>" + html + "</p>";
  }

  function noteSlipHtml(note) {
    const profile = PROFILES[note.author] || PROFILES.owner;
    return (
      '<article class="paper-slip paper-slip--' + esc(profile.id) + ' ' + esc(profile.fontClass) + '">' +
        '<span class="paper-slip__tape" aria-hidden="true"></span>' +
        '<div class="paper-slip__author"><span class="paper-slip__dot"></span><span>' + esc(profile.name) + "</span></div>" +
        '<p class="paper-slip__text">' + esc(note.text) + "</p>" +
        '<span class="paper-slip__mark">批注 · NOTE</span>' +
      "</article>"
    );
  }

  function memoryView(memoryId) {
    const fallbackId = sortedMemoryIds()[0] || "";
    const id = MEMORIES[memoryId] ? memoryId : fallbackId;
    const memory = MEMORIES[id];
    if (!memory) {
      return viewShell("view--memory", "READING", "记忆", '<p class="library-empty">还没有记忆。</p>');
    }
    const notes = memory.notes || [];
    const body =
      '<div class="reading-layout">' +
        '<article class="reading-paper grain-panel" data-memory-id="' + esc(id) + '">' +
          '<div class="reading-watermark" aria-hidden="true">' + esc(memory.char) + "</div>" +
          '<div class="reading-meta">' +
            '<span>' + esc(memory.date) + "</span>" +
            '<span>' + esc(memory.en) + "</span>" +
            '<span class="reading-sample">馆藏 · LIBRARY</span>' +
          "</div>" +
          '<div class="reading-story">' + storyHtml(memory, id) + "</div>" +
          '<footer class="reading-footer">' +
            '<span class="reading-footer__tags">' + esc(memory.tags.join(" · ")) + "</span>" +
            '<button class="reading-back" type="button" data-open="library">← 记忆库</button>' +
          "</footer>" +
        "</article>" +
        '<aside class="reading-notes" aria-live="polite">' +
          '<p class="reading-notes__hint">' + (notes.length ? "把鼠标放到荧光笔标出的句子上，或轻触它。" : "这一页还没有批注。") + "</p>" +
          '<div class="note-stack" id="noteStack">' + notes.map(noteSlipHtml).join("") + "</div>" +
        "</aside>" +
      "</div>";
    return viewShell("view--memory", esc(memory.date) + " · READING", memory.title, body);
  }

  function bindMemory(options) {
    const fallbackId = sortedMemoryIds()[0] || "";
    const id = (options && MEMORIES[options.memoryId]) ? options.memoryId : fallbackId;
    const memory = MEMORIES[id];
    if (!memory) return;
    const marks = Array.prototype.slice.call(viewLayer.querySelectorAll(".highlight"));
    const noteStack = viewLayer.querySelector("#noteStack");
    const hint = viewLayer.querySelector(".reading-notes__hint");
    if (!noteStack || !marks.length) return;
    let pinned = false;
    function showNotes() {
      if (!memory.notes || !memory.notes.length) return;
      noteStack.classList.add("is-visible");
      if (hint) hint.textContent = "这句话旁边的纸条。";
    }
    function hideNotes() {
      noteStack.classList.remove("is-visible");
      if (hint) hint.textContent = "把鼠标放到荧光笔标出的句子上，或轻触它。";
    }
    marks.forEach(function (mark) {
      mark.addEventListener("mouseenter", showNotes);
      mark.addEventListener("mouseleave", function () {
        if (!pinned) hideNotes();
      });
      mark.addEventListener("focus", showNotes);
      mark.addEventListener("blur", function () {
        if (!pinned) hideNotes();
      });
      mark.addEventListener("click", function (event) {
        event.preventDefault();
        if (pinned) {
          pinned = false;
          hideNotes();
        } else {
          pinned = true;
          showNotes();
        }
      });
      mark.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          if (pinned) {
            pinned = false;
            hideNotes();
          } else {
            pinned = true;
            showNotes();
          }
        }
      });
    });
  }

  /* --------------------------------------------------------------------
     Visualization — flattened book, light projections
     -------------------------------------------------------------------- */

  function vizHourlyBars() {
    const values = CHAT_STATS.hours;
    const max = Math.max.apply(null, values);
    const peak = values.indexOf(max);
    const bars = values.map(function (value, hour) {
      return (
        '<span class="hour-bar' + (hour === peak ? " is-peak" : "") + '"' +
        ' style="height:' + Math.max(2, (value / max) * 100).toFixed(1) + '%"' +
        ' title="' + hour + " 时 · " + formatNumber(value) + ' 条"' +
        ' aria-label="' + hour + " 时，" + formatNumber(value) + ' 条"></span>'
      );
    }).join("");
    return (
      '<div class="hour-bars" aria-label="二十四小时消息分布">' + bars + "</div>" +
      '<div class="hour-axis" aria-hidden="true"><span>0</span><span>6</span><span>12</span><span>18</span><span>23</span></div>'
    );
  }

  function vizMonthlyBars() {
    const data = CHAT_STATS.monthly;
    const max = Math.max.apply(null, data.map(function (entry) { return entry[1]; }));
    const peak = data.reduce(function (best, entry) {
      return entry[1] > best[1] ? entry : best;
    }, data[0]);
    const bars = data.map(function (entry, index) {
      const height = Math.max(3, (entry[1] / max) * 100);
      const peakClass = entry[0] === peak[0] ? " is-peak" : "";
      return (
        '<span class="month-bar' + peakClass + '"' +
        ' style="height:' + height.toFixed(1) + '%"' +
        ' title="' + entry[0] + " · " + formatNumber(entry[1]) + ' 条"' +
        ' aria-label="' + entry[0] + "，" + formatNumber(entry[1]) + ' 条"></span>'
      );
    }).join("");
    const labels = data.map(function (entry, index) {
      const show = index === 0 || index === data.length - 1 || index % 3 === 0;
      return '<span' + (show ? "" : ' class="is-muted"') + ">" + entry[0].slice(2) + "</span>";
    }).join("");
    return (
      '<div class="month-bars" aria-label="月度消息趋势">' + bars + "</div>" +
      '<div class="month-axis" aria-hidden="true">' + labels + "</div>"
    );
  }

  function vizGraphView() {
    const topCount = Math.max(1, Math.min(
      30,
      Number(TAG_GRAPH.topCount) || 30
    ));
    return (
      '<section class="viz-page viz-page--graph" data-viz-page="graph" hidden>' +
        '<div class="viz-graph">' +
          '<header class="viz-graph__head">' +
            '<div>' +
              '<p class="viz-cutoff">MEMORY KEYWORDS</p>' +
              "<h3>关键词网络</h3>" +
            "</div>" +
            '<p class="viz-graph__caption">同一个记忆里的关键词互相连线。圆越大，出现越多；连线越粗，越常一起出现。聚焦时每层只保留最强关联的关键词。</p>' +
          "</header>" +
          '<div class="viz-graph__controls">' +
            '<label class="viz-depth">' +
              "<span>展开深度 / DEPTH</span>" +
              '<input id="vizDepth" type="range" min="1" max="4" value="4" aria-label="展开深度">' +
              '<output id="vizDepthValue">4</output>' +
            "</label>" +
            '<p class="viz-graph__hint" id="vizGraphHint">悬停看详情 · 点击展开邻居 · 再次点击返回全局</p>' +
          "</div>" +
          '<p class="viz-graph__status" id="vizGraphStatus">TOP ' + topCount + " NODES</p>" +
          '<div class="viz-graph__canvas" id="vizGraphCanvas">' +
            '<canvas id="vizGraph" role="img" aria-label="记忆关键词交联网络图"></canvas>' +
            '<div class="viz-graph__empty" id="vizGraphEmpty" hidden>还没有可交叉的关键词。给记忆添加几个标签，它们就会在这里连成网。</div>' +
            '<div class="viz-graph__tooltip" id="vizGraphTip" hidden>' +
              '<strong id="vizGraphTipTitle"></strong>' +
              '<span id="vizGraphTipMeta"></span>' +
            "</div>" +
          "</div>" +
        "</div>" +
      "</section>"
    );
  }

  function vizYearKeywordsView() {
    const groups = Array.isArray(CHAT_STATS.yearKeywords)
      ? CHAT_STATS.yearKeywords.slice()
      : [];
    const panels = groups.map(function (group) {
      const keywords = Array.isArray(group.keywords) ? group.keywords.slice() : [];
      const counts = keywords.map(function (item) { return Number(item.count) || 0; });
      const maximum = Math.max.apply(null, counts.concat([1]));
      const minimum = Math.min.apply(null, counts.concat([0]));
      const words = keywords.map(function (item) {
        const count = Number(item.count) || 0;
        const range = maximum > minimum ? Math.sqrt(maximum) - Math.sqrt(minimum) : 1;
        const ratio = Math.max(0, Math.min(1, range
          ? (Math.sqrt(count) - Math.sqrt(minimum)) / range
          : 1));
        const size = Math.round(16 + ratio * 25);
        return (
          '<span class="viz-year-word" style="--viz-word-size:' + size + 'px" ' +
            'title="' + esc(item.word) + " · 出现 " + formatNumber(count) + ' 次">' +
            esc(item.word) + "<small>" + formatNumber(count) + "</small></span>"
        );
      }).join("");
      return (
        '<section class="viz-year" aria-label="' + esc(String(group.year)) + ' 年度聊天关键词">' +
          '<header class="viz-year__head">' +
            '<h4 class="viz-year__number">' + esc(String(group.year)) + "</h4>" +
            '<span class="viz-year__meta">' + formatNumber(Number(group.messages) || 0) + " 条文字消息</span>" +
          "</header>" +
          '<div class="viz-year__cloud">' +
            (words || '<span class="viz-year__empty">这一年还没有可提取的聊天词。</span>') +
          "</div>" +
        "</section>"
      );
    }).join("");
    return (
      '<section class="viz-page viz-page--years" data-viz-page="years" hidden>' +
        '<div class="viz-years">' +
          '<header class="viz-years__head">' +
            '<div>' +
              '<p class="viz-cutoff">YEARLY WORDS</p>' +
              "<h3>年度聊天关键词</h3>" +
            "</div>" +
            '<p class="viz-years__caption">按年度取自文字聊天；字号越大，出现次数越多。只呈现聚合词频，不展示原始消息。</p>' +
          "</header>" +
          (panels
            ? '<div class="viz-year-grid">' + panels + "</div>"
            : '<p class="viz-year__empty">年度关键词还没有生成。</p>') +
        "</div>" +
      "</section>"
    );
  }

  function visualizationView() {
    const stats = CHAT_STATS;
    const partnerShare = percent(stats.firstStartedByPartner, stats.sessions);
    const ownerShare = percent(stats.firstStartedByOwner, stats.sessions);
    const typeTotal = stats.types.reduce(function (sum, item) { return sum + item.value; }, 0);
    const typeStrip = stats.types.map(function (item) {
      return (
        '<span class="type-segment" style="flex-basis:' + percent(item.value, typeTotal) + "%;background:" + item.color + '"' +
        ' title="' + esc(item.label) + " · " + formatNumber(item.value) + ' 条"></span>'
      );
    }).join("");
    const typeLegend = stats.types.map(function (item) {
      return (
        "<li><i style=\"background:" + item.color + '\"></i><span>' + esc(item.label) + "</span><strong>" + formatNumber(item.value) + "</strong></li>"
      );
    }).join("");
    const ownerMsgShare = percent(stats.ownerMessages, stats.total);
    const partnerMsgShare = percent(stats.partnerMessages, stats.total);
    const body =
      '<div class="viz-scene">' +
        '<div class="viz-book">' +
          '<section class="viz-page viz-page--left" data-viz-page="stats">' +
            '<p class="viz-cutoff">数据截止 ' + esc(stats.lastAt || "") + "</p>" +
            '<div class="viz-stats">' +
              '<div><strong>' + formatNumber(stats.total) + "</strong><span>条消息</span></div>" +
              '<div><strong>' + formatNumber(stats.days) + "</strong><span>天跨度</span></div>" +
              '<div><strong>' + formatNumber(stats.sessions) + "</strong><span>次会话</span></div>" +
              '<div><strong>' + formatNumber(stats.text) + "</strong><span>条文字</span></div>" +
            "</div>" +
            '<div class="viz-block">' +
              '<div class="viz-block__head"><h3>谁先开口</h3><span>超过 30 分钟无消息算一次新会话</span></div>' +
              '<div class="viz-donut-row">' +
                '<div class="donut" style="--donut:conic-gradient(var(--partner) 0 ' + partnerShare + '%, var(--owner) ' + partnerShare + '% 100%)" aria-label="读者乙先开口 ' + stats.firstStartedByPartner + ' 次，读者甲先开口 ' + stats.firstStartedByOwner + ' 次">' +
                  '<span>' + formatNumber(stats.sessions) + "</span><small>次会话</small>" +
                "</div>" +
                '<ul class="viz-legend">' +
                  '<li><i class="legend-partner"></i><span>读者乙先开口</span><strong>' + formatNumber(stats.firstStartedByPartner) + " 次 <small>" + partnerShare + "%</small></strong></li>" +
                  '<li><i class="legend-owner"></i><span>读者甲先开口</span><strong>' + formatNumber(stats.firstStartedByOwner) + " 次 <small>" + ownerShare + "%</small></strong></li>" +
                "</ul>" +
              "</div>" +
            "</div>" +
            '<div class="viz-block">' +
              '<div class="viz-block__head"><h3>消息类型</h3><span>文字仍然是主体</span></div>' +
              '<div class="type-strip" aria-label="消息类型占比">' + typeStrip + "</div>" +
              '<ul class="type-legend">' + typeLegend + "</ul>" +
            "</div>" +
            '<div class="viz-block viz-block--voice">' +
              '<div class="viz-block__head"><h3>谁更爱说话</h3><span>读者甲 ' + formatNumber(stats.ownerMessages) + " · 读者乙 " + formatNumber(stats.partnerMessages) + "</span></div>" +
              '<div class="voice-bar" aria-label="消息份额：读者甲 ' + ownerMsgShare + "%，读者乙 " + partnerMsgShare + '%">' +
                '<span class="voice-segment voice-segment--owner" style="flex:' + ownerMsgShare + ' 1 0">' + ownerMsgShare + "%</span>" +
                '<span class="voice-segment voice-segment--partner" style="flex:' + partnerMsgShare + ' 1 0">' + partnerMsgShare + "%</span>" +
              "</div>" +
              '<div class="voice-legend"><span><i class="legend-owner"></i>读者甲</span><span><i class="legend-partner"></i>读者乙</span></div>' +
            "</div>" +
          "</section>" +
          '<section class="viz-page viz-page--right" data-viz-page="stats">' +
            '<p class="viz-range viz-range--page-title">' +
              esc((stats.firstAt || "").slice(0, 10)) + " — " + esc((stats.lastAt || "").slice(0, 10)) +
            "</p>" +
            '<div class="viz-block">' +
              '<div class="viz-block__head"><h3>聊天时钟</h3><span>最活跃在 ' + formatNumber(stats.peakHour) + " 时</span></div>" +
              vizHourlyBars() +
            "</div>" +
            '<div class="viz-block">' +
              '<div class="viz-block__head"><h3>月度潮汐</h3><span>峰值在 ' +
                esc(String(stats.peakMonth || "").replace("-", ".")) + " · " +
                formatNumber(stats.peakMonthCount || 0) + " 条</span></div>" +
              vizMonthlyBars() +
            "</div>" +
            '<p class="viz-note">这不是聊天的复述，只是把日常折成一些安静的折线。原始聊天不会出现在网站上。</p>' +
          "</section>" +
          vizGraphView() +
          vizYearKeywordsView() +
        "</div>" +
        '<nav class="viz-nav" aria-label="可视化翻页">' +
          '<button class="viz-nav__arrow" type="button" data-viz-page-prev aria-label="上一页" disabled>←</button>' +
          '<span class="viz-nav__meta">' +
          '<span class="viz-nav__page" id="vizPageLabel">01 / 03</span>' +
            '<span class="viz-nav__name" id="vizPageName">聊天统计</span>' +
          "</span>" +
          '<button class="viz-nav__arrow" type="button" data-viz-page-next aria-label="下一页：关键词网络">→</button>' +
        "</nav>" +
        '<p class="viz-foot" data-viz-foot="stats">数据来自 ' + formatNumber(stats.total) + " 条聊天消息的聚合统计。</p>" +
        '<p class="viz-foot" data-viz-foot="graph" hidden>关键词来自已审核记忆的标签；连线表示它们共同出现在同一条记忆里。</p>' +
        '<p class="viz-foot" data-viz-foot="years" hidden>关键词按年度取自文字聊天，按词频与 TF-IDF 提取；不展示原始消息。</p>' +
      "</div>";
    return viewShell("view--visualization", "03 / FIGURES", "记忆可视化", body, { frameClass: "view__frame--visualization" });
  }

  function bindVisualization() {
    if (!viewLayer) return;
    const view = viewLayer.querySelector(".view--visualization");
    if (!view) return;
    const book = view.querySelector(".viz-book");
    const pages = Array.prototype.slice.call(view.querySelectorAll("[data-viz-page]"));
    const foots = Array.prototype.slice.call(view.querySelectorAll("[data-viz-foot]"));
    const prev = view.querySelector("[data-viz-page-prev]");
    const next = view.querySelector("[data-viz-page-next]");
    const pageLabel = view.querySelector("#vizPageLabel");
    const pageName = view.querySelector("#vizPageName");
    const pageOrder = ["stats", "graph", "years"];
    const pageNames = {
      stats: "聊天统计",
      graph: "关键词网络",
      years: "年度关键词"
    };
    let page = "stats";
    let graph = null;

    function ensureGraph() {
      if (graph) return graph;
      graph = mountVisualizationGraph(view);
      return graph;
    }

    function setPage(target, animate) {
      page = pageOrder.indexOf(target) >= 0 ? target : "stats";
      const index = pageOrder.indexOf(page);
      const last = pageOrder.length - 1;
      pages.forEach(function (item) {
        item.hidden = item.dataset.vizPage !== page;
      });
      book.classList.toggle("is-single", page !== "stats");
      foots.forEach(function (item) {
        item.hidden = item.dataset.vizFoot !== page;
      });
      if (pageLabel) {
        pageLabel.textContent =
          String(index + 1).padStart(2, "0") + " / " + String(pageOrder.length).padStart(2, "0");
      }
      if (pageName) pageName.textContent = pageNames[page];
      if (prev) {
        prev.disabled = index === 0;
        prev.setAttribute(
          "aria-label",
          index > 0 ? "上一页：" + pageNames[pageOrder[index - 1]] : "上一页"
        );
      }
      if (next) {
        next.disabled = index === last;
        next.setAttribute(
          "aria-label",
          index < last ? "下一页：" + pageNames[pageOrder[index + 1]] : "下一页"
        );
      }
      if (animate) {
        book.classList.remove("is-turning");
        void book.offsetWidth;
        book.classList.add("is-turning");
        viewLayer.scrollTop = 0;
        window.setTimeout(function () {
          book.classList.remove("is-turning");
        }, 540);
      }
      if (page === "graph") {
        const network = ensureGraph();
        if (network && network.render) network.render();
      }
    }

    if (prev) {
      prev.addEventListener("click", function () {
        const index = pageOrder.indexOf(page);
        if (index > 0) setPage(pageOrder[index - 1], true);
      });
    }
    if (next) {
      next.addEventListener("click", function () {
        const index = pageOrder.indexOf(page);
        if (index >= 0 && index < pageOrder.length - 1) setPage(pageOrder[index + 1], true);
      });
    }
    setPage("stats", false);
  }

  function mountVisualizationGraph(view) {
    const canvas = view.querySelector("#vizGraph");
    const stage = view.querySelector("#vizGraphCanvas");
    const empty = view.querySelector("#vizGraphEmpty");
    const depthInput = view.querySelector("#vizDepth");
    const depthValue = view.querySelector("#vizDepthValue");
    const hint = view.querySelector("#vizGraphHint");
    const status = view.querySelector("#vizGraphStatus");
    const tip = view.querySelector("#vizGraphTip");
    const tipTitle = view.querySelector("#vizGraphTipTitle");
    const tipMeta = view.querySelector("#vizGraphTipMeta");
    if (!canvas || !stage || !tip) return { render: function () {} };

    const sourceNodes = (TAG_GRAPH.nodes || []).map(function (node) {
      return {
        id: String(node.id || node.name || ""),
        name: String(node.name || node.id || ""),
        freq: Number(node.freq) || 0,
        links: Number(node.links) || 0,
        degree: Number(node.degree) || 0
      };
    }).filter(function (node) { return node.id; });
    const sourceEdges = (TAG_GRAPH.edges || []).map(function (edge) {
      return {
        source: String(edge.source),
        target: String(edge.target),
        weight: Number(edge.weight) || 1
      };
    });
    const topCount = Math.max(1, Math.min(30, Number(TAG_GRAPH.topCount) || 30));
    const emptyState = !sourceNodes.length;
    if (emptyState) {
      if (empty) empty.hidden = false;
      canvas.hidden = true;
      if (status) status.textContent = "NO KEYWORDS";
      return { render: function () {} };
    }

    const nodeById = new Map();
    sourceNodes.forEach(function (node) { nodeById.set(node.id, node); });
    const links = sourceEdges.filter(function (edge) {
      return nodeById.has(edge.source) && nodeById.has(edge.target) && edge.source !== edge.target;
    });
    const weightedAdjacency = new Map();
    nodeById.forEach(function (node) { weightedAdjacency.set(node.id, new Map()); });
    links.forEach(function (edge) {
      const weight = Number(edge.weight) || 1;
      weightedAdjacency.get(edge.source).set(edge.target, weight);
      weightedAdjacency.get(edge.target).set(edge.source, weight);
    });
    const topNodes = sourceNodes.slice().sort(function (left, right) {
      return (right.freq - left.freq) || (right.links - left.links) || left.name.localeCompare(right.name);
    }).slice(0, topCount);

    const context = canvas.getContext("2d");
    let width = 0;
    let height = 0;
    let selectedId = null;
    let depth = depthInput ? Math.max(1, Math.min(4, Number(depthInput.value) || 4)) : 4;
    let visibleNodes = topNodes.slice();
    let focusLayers = [];
    let focusLayout = new Map();
    let hoveredId = null;
    let screenNodes = [];
    let visibleEdgesCache = [];
    let transform = { scale: 1, offsetX: 0, offsetY: 0 };
    let lastPointer = { x: 0, y: 0 };

    function radiusFor(node) {
      const value = Math.max(1, Number(node.freq) || 1);
      return Math.max(3.4, Math.min(11.5, 2.6 + Math.sqrt(value) * 0.72));
    }

    let layoutReady = false;
    let layoutWorker = null;

    function finishLayout() {
      if (layoutReady) return;
      if (layoutWorker) {
        layoutWorker.terminate();
        layoutWorker = null;
      }
      layoutReady = true;
      refreshVisible();
      draw();
    }

    function fallbackLayout() {
      const d3lib = window.d3;
      if (d3lib && typeof d3lib.forceSimulation === "function") {
        const simulation = d3lib.forceSimulation(sourceNodes)
          .force("link", d3lib.forceLink(links).id(function (node) { return node.id; })
            .distance(function (link) {
              return 34 + 24 / Math.sqrt(Math.max(1, Number(link.weight) || 1));
            })
            .strength(function (link) {
              return Math.min(0.22, 0.025 + (Number(link.weight) || 1) * 0.012);
            }))
          .force("charge", d3lib.forceManyBody().strength(-26).distanceMax(360))
          .force("center", d3lib.forceCenter(0, 0))
          .force("x", d3lib.forceX(0).strength(0.035))
          .force("y", d3lib.forceY(0).strength(0.035))
          .alphaDecay(0.08)
          .stop();
        simulation.tick(80);
      } else {
        sourceNodes.forEach(function (node, index) {
          const angle = index * 2.399963229728653;
          const radius = Math.sqrt(index + 1) * 17;
          node.x = Math.cos(angle) * radius;
          node.y = Math.sin(angle) * radius;
        });
      }
      finishLayout();
    }

    function initializeLayout() {
      if (typeof window.Worker !== "function") {
        fallbackLayout();
        return;
      }
      try {
        layoutWorker = new Worker(APP_BASE + "/proto/js/graph-layout-worker.js?v=20261217a");
        layoutWorker.onmessage = function (event) {
          const message = event.data || {};
          if (!message.ok || !Array.isArray(message.positions)) {
            fallbackLayout();
            return;
          }
          const positions = new Map();
          message.positions.forEach(function (position) {
            positions.set(String(position.id), position);
          });
          sourceNodes.forEach(function (node) {
            const position = positions.get(node.id);
            if (position) {
              node.x = Number(position.x) || 0;
              node.y = Number(position.y) || 0;
            }
          });
          finishLayout();
        };
        layoutWorker.onerror = function () {
          fallbackLayout();
        };
        layoutWorker.postMessage({ nodes: sourceNodes, links: links });
        return;
      } catch (error) {
        layoutWorker = null;
      }
      fallbackLayout();
    }

    initializeLayout();

    function edgeKey(left, right) {
      return left < right ? left + "\u0000" + right : right + "\u0000" + left;
    }

    function focusNeighborhood(startId, limit) {
      const layers = [[startId]];
      const selected = new Set([startId]);
      const parentEdges = new Set();
      for (let level = 0; level < limit; level += 1) {
        const scores = new Map();
        const bestParent = new Map();
        layers[level].forEach(function (parentId) {
          const neighbors = weightedAdjacency.get(parentId);
          if (!neighbors) return;
          neighbors.forEach(function (weight, neighborId) {
            if (selected.has(neighborId)) return;
            scores.set(neighborId, (scores.get(neighborId) || 0) + weight);
            const previous = bestParent.get(neighborId);
            if (!previous || weight > previous.weight) {
              bestParent.set(neighborId, { id: parentId, weight: weight });
            }
          });
        });
        if (!scores.size) break;
        const ranked = Array.from(scores.keys()).sort(function (left, right) {
          const leftNode = nodeById.get(left) || {};
          const rightNode = nodeById.get(right) || {};
          return (scores.get(right) - scores.get(left)) ||
            ((Number(rightNode.freq) || 0) - (Number(leftNode.freq) || 0)) ||
            ((Number(rightNode.links) || 0) - (Number(leftNode.links) || 0)) ||
            left.localeCompare(right);
        });
        const chosen = ranked.slice(0, VIZ_FOCUS_LAYER_LIMIT);
        if (!chosen.length) break;
        chosen.forEach(function (id) {
          selected.add(id);
          const parent = bestParent.get(id);
          if (parent) parentEdges.add(edgeKey(parent.id, id));
        });
        layers.push(chosen);
      }
      return { layers: layers, parentEdges: parentEdges };
    }

    function focusEdges(ids, parentEdges) {
      const chosen = new Map();
      const incident = new Map();
      ids.forEach(function (id) { incident.set(id, []); });
      links.forEach(function (edge) {
        const left = typeof edge.source === "object" ? edge.source.id : edge.source;
        const right = typeof edge.target === "object" ? edge.target.id : edge.target;
        if (left === right || !ids.has(left) || !ids.has(right)) return;
        const key = edgeKey(left, right);
        if (parentEdges.has(key)) chosen.set(key, edge);
        const weight = Number(edge.weight) || 1;
        incident.get(left).push({ edge: edge, weight: weight, other: right });
        incident.get(right).push({ edge: edge, weight: weight, other: left });
      });
      incident.forEach(function (items, id) {
        items.sort(function (left, right) { return right.weight - left.weight; });
        items.slice(0, VIZ_FOCUS_EDGE_LIMIT).forEach(function (item) {
          chosen.set(edgeKey(id, item.other), item.edge);
        });
      });
      return Array.from(chosen.values());
    }

    function visibleEdges(ids) {
      return links.filter(function (edge) {
        const a = typeof edge.source === "object" ? edge.source.id : edge.source;
        const b = typeof edge.target === "object" ? edge.target.id : edge.target;
        return ids.has(a) && ids.has(b);
      });
    }

    function refreshVisible() {
      if (selectedId && nodeById.has(selectedId)) {
        const focus = focusNeighborhood(selectedId, depth);
        focusLayers = focus.layers;
        focusLayout = new Map();
        focusLayers.forEach(function (layer, level) {
          if (!layer.length) return;
          if (level === 0) {
            focusLayout.set(layer[0], { x: 0, y: 0 });
            return;
          }
          const phase = -Math.PI / 2 + (level - 1) * 0.38;
          const radius = VIZ_FOCUS_RING_GAP * level;
          layer.forEach(function (id, index) {
            const angle = phase + (index / layer.length) * Math.PI * 2;
            focusLayout.set(id, {
              x: Math.cos(angle) * radius,
              y: Math.sin(angle) * radius
            });
          });
        });
        visibleNodes = [];
        focusLayers.forEach(function (layer) {
          layer.forEach(function (id) {
            const node = nodeById.get(id);
            if (node) visibleNodes.push(node);
          });
        });
        visibleEdgesCache = focusEdges(new Set(focusLayout.keys()), focus.parentEdges);
      } else {
        selectedId = null;
        focusLayers = [];
        focusLayout = new Map();
        visibleNodes = topNodes.slice();
        const ids = new Set(visibleNodes.map(function (node) { return node.id; }));
        visibleEdgesCache = visibleEdges(ids);
      }
      updateStatus();
    }

    function updateStatus() {
      if (!layoutReady) {
        if (status) status.textContent = "正在展开关键词网络…";
        if (hint) hint.textContent = "布局在后台计算，页面仍然可以滚动和切换";
        canvas.setAttribute("aria-label", "关键词网络布局计算中");
        return;
      }
      if (status) {
        if (selectedId) {
          status.textContent =
            "DEPTH " + depth + " · " + Math.max(0, focusLayers.length - 1) +
            " 层 · " + visibleNodes.length + " NODES";
        } else {
          status.textContent =
            "TOP " + Math.min(topCount, sourceNodes.length) +
            " NODES · 悬停看详情 · 点击展开邻居";
        }
      }
      if (hint) {
        hint.textContent = selectedId
          ? "每层最多 " + VIZ_FOCUS_LAYER_LIMIT + " 个强关联关键词 · 点击焦点节点返回全局"
          : "悬停看详情 · 点击展开邻居 · 再次点击返回全局";
      }
      canvas.setAttribute(
        "aria-label",
        "记忆关键词交联网络图，当前显示 " + visibleNodes.length + " 个关键词节点"
      );
    }

    function resizeCanvas() {
      const rect = stage.getBoundingClientRect();
      width = Math.max(260, Math.round(rect.width));
      height = Math.max(280, Math.round(rect.height));
      const ratio = Math.min(3, window.devicePixelRatio || 1);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
    }

    function computeTransform(nodes) {
      if (!nodes.length || !width || !height) {
        transform = { scale: 1, offsetX: width / 2, offsetY: height / 2 };
        return;
      }
      let minX = Infinity;
      let maxX = -Infinity;
      let minY = Infinity;
      let maxY = -Infinity;
      nodes.forEach(function (node) {
        const x = nodeX(node);
        const y = nodeY(node);
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      });
      const spanX = Math.max(1, maxX - minX);
      const spanY = Math.max(1, maxY - minY);
      const padding = Math.min(54, Math.max(24, Math.min(width, height) * 0.08));
      const scale = Math.min(
        3.2,
        Math.max(0.06, Math.min((width - padding * 2) / spanX, (height - padding * 2) / spanY))
      );
      transform = {
        scale: scale,
        offsetX: width / 2 - ((minX + maxX) / 2) * scale,
        offsetY: height / 2 - ((minY + maxY) / 2) * scale
      };
    }

    function nodeX(node) {
      const focused = selectedId && focusLayout.get(node.id);
      return focused ? focused.x : (Number(node.x) || 0);
    }

    function nodeY(node) {
      const focused = selectedId && focusLayout.get(node.id);
      return focused ? focused.y : (Number(node.y) || 0);
    }

    function screenX(node) { return nodeX(node) * transform.scale + transform.offsetX; }
    function screenY(node) { return nodeY(node) * transform.scale + transform.offsetY; }

    function draw() {
      if (!layoutReady) return;
      resizeCanvas();
      computeTransform(visibleNodes);
      context.clearRect(0, 0, width, height);
      if (selectedId && focusLayers.length > 1) {
        context.save();
        context.strokeStyle = "rgba(72, 57, 36, 0.2)";
        context.lineWidth = 0.9;
        context.setLineDash([3, 5]);
        for (let level = 1; level < focusLayers.length; level += 1) {
          const radius = VIZ_FOCUS_RING_GAP * level * transform.scale;
          if (radius < 3) continue;
          context.beginPath();
          context.arc(transform.offsetX, transform.offsetY, radius, 0, Math.PI * 2);
          context.stroke();
        }
        context.restore();
      }
      const visibleIds = new Set(visibleNodes.map(function (node) { return node.id; }));

      context.lineCap = "round";
      visibleEdgesCache.forEach(function (edge) {
        const left = typeof edge.source === "object" ? edge.source : nodeById.get(edge.source);
        const right = typeof edge.target === "object" ? edge.target : nodeById.get(edge.target);
        if (!left || !right) return;
        const selectedEdge = selectedId && (left.id === selectedId || right.id === selectedId);
        const weight = Math.max(1, Number(edge.weight) || 1);
        context.beginPath();
        context.moveTo(screenX(left), screenY(left));
        context.lineTo(screenX(right), screenY(right));
        context.strokeStyle = selectedEdge
          ? "rgba(184, 135, 47, 0.5)"
          : "rgba(72, 57, 36, " + Math.min(0.44, 0.12 + weight * 0.013).toFixed(3) + ")";
        context.lineWidth = Math.min(2.4, 0.65 + weight * 0.065);
        context.stroke();
      });

      screenNodes = visibleNodes.map(function (node) {
        return { node: node, x: screenX(node), y: screenY(node), radius: radiusFor(node) };
      });
      screenNodes.forEach(function (entry) {
        const node = entry.node;
        const selected = node.id === selectedId;
        const hovered = node.id === hoveredId;
        const radius = entry.radius * (selected ? 1.25 : hovered ? 1.1 : 1);
        if (selected) {
          context.beginPath();
          context.arc(entry.x, entry.y, radius + 6, 0, Math.PI * 2);
          context.fillStyle = "rgba(196, 151, 59, 0.17)";
          context.fill();
        }
        context.beginPath();
        context.arc(entry.x, entry.y, radius, 0, Math.PI * 2);
        context.fillStyle = selected ? "#c3973e" : hovered ? "#5d4932" : "#7b684e";
        context.globalAlpha = selected ? 1 : 0.66 + Math.min(0.24, Math.sqrt(Math.max(1, node.freq)) / 42);
        context.fill();
        context.globalAlpha = 1;
        if (selected || hovered) {
          context.beginPath();
          context.arc(entry.x, entry.y, radius, 0, Math.PI * 2);
          context.strokeStyle = selected ? "rgba(255, 244, 217, 0.85)" : "rgba(48, 35, 21, 0.6)";
          context.lineWidth = 1.2;
          context.stroke();
        }
      });

      if (selectedId) {
        const selected = nodeById.get(selectedId);
        if (selected && visibleIds.has(selectedId)) {
          context.font = '600 13px "Huiwen Mincho", Georgia, serif';
          context.fillStyle = "#5d3f20";
          context.textAlign = "center";
          context.fillText("#" + selected.name, screenX(selected), screenY(selected) - radiusFor(selected) - 9);
        }
      }
    }

    function clamp(value, low, high) {
      return Math.max(low, Math.min(high, value));
    }

    function hideTip() {
      tip.hidden = true;
    }

    function showTip(node, x, y) {
      tipTitle.textContent = "#" + node.name;
      tipMeta.textContent =
        "#tag · freq " + formatNumber(node.freq) +
        " · 关联 " + formatNumber(node.links) + " 个";
      tip.hidden = false;
      const pad = 10;
      const tipWidth = tip.offsetWidth || 190;
      const tipHeight = tip.offsetHeight || 64;
      tip.style.left = clamp(x + 14, pad, width - tipWidth - pad) + "px";
      tip.style.top = clamp(y + 14, pad, height - tipHeight - pad) + "px";
    }

    function nodeAt(x, y) {
      let found = null;
      let best = Infinity;
      screenNodes.forEach(function (entry) {
        const dx = entry.x - x;
        const dy = entry.y - y;
        const distance = Math.sqrt(dx * dx + dy * dy);
        const limit = entry.radius + 7;
        if (distance <= limit && distance < best) {
          found = entry.node;
          best = distance;
        }
      });
      return found;
    }

    function pointerPosition(event) {
      const rect = canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    }

    function selectNode(node) {
      if (node && selectedId === node.id) {
        selectedId = null;
      } else if (node) {
        selectedId = node.id;
      } else {
        selectedId = null;
      }
      refreshVisible();
      draw();
      if (selectedId && node) {
        showTip(node, lastPointer.x, lastPointer.y);
      } else {
        hideTip();
      }
    }

    function resetView() {
      const current = nodeById.get(selectedId);
      selectedId = null;
      refreshVisible();
      draw();
      hideTip();
      return current;
    }

    canvas.addEventListener("pointermove", function (event) {
      const point = pointerPosition(event);
      lastPointer = point;
      const node = nodeAt(point.x, point.y);
      if (node) {
        if (hoveredId !== node.id) {
          hoveredId = node.id;
          draw();
        }
        showTip(node, point.x, point.y);
        canvas.style.cursor = "pointer";
      } else {
        if (hoveredId !== null) {
          hoveredId = null;
          draw();
        }
        hideTip();
        canvas.style.cursor = "default";
      }
    });

    canvas.addEventListener("pointerleave", function () {
      hoveredId = null;
      hideTip();
      draw();
    });

    canvas.addEventListener("click", function (event) {
      const point = pointerPosition(event);
      lastPointer = point;
      const node = nodeAt(point.x, point.y);
      if (!node) {
        resetView();
        return;
      }
      selectNode(node);
    });

    if (depthInput) {
      depthInput.addEventListener("input", function () {
        depth = Math.max(1, Math.min(4, Number(depthInput.value) || 4));
        if (depthValue) depthValue.textContent = String(depth);
        if (selectedId) {
          refreshVisible();
          draw();
        } else {
          updateStatus();
        }
      });
    }

    if (depthValue) depthValue.textContent = String(depth);
    refreshVisible();

    return {
      render: function () {
        refreshVisible();
        draw();
      },
      reset: function () {
        resetView();
      }
    };
  }

  /* --------------------------------------------------------------------
     Reader cards
     -------------------------------------------------------------------- */

  function readerCardFullHtml(profile) {
    const font = profile.fontFamily || "var(--font-script)";
    const avatar = profile.avatarUrl
      ? '<img class="reader-avatar__img" src="' + esc(profile.avatarUrl) + '" alt="">'
      : esc(profile.initial);
    return (
      '<article class="reader-card reader-card--' + esc(profile.id) + " " + esc(profile.fontClass) + '" data-reader="' + esc(profile.id) + '" style="--profile-color:' + esc(profile.color) + ";--profile-font:" + esc(font) + '" aria-label="' + esc(profile.name) + '的读者证">' +
        '<div class="reader-card__foil" aria-hidden="true"></div>' +
        '<header class="reader-card__top">' +
          '<div><p class="reader-card__library">记忆图书馆</p><p class="reader-card__kind">读者证</p></div>' +
          '<span class="reader-card__no">No. ' + esc(profile.number) + "</span>" +
        "</header>" +
        '<div class="reader-card__identity">' +
          '<span class="reader-avatar" aria-hidden="true">' + avatar + "</span>" +
          '<div class="reader-identity">' +
            '<h3 class="reader-name" title="' + esc(profile.name) + '">' + esc(profile.name) + "</h3>" +
            '<p class="reader-en">' + esc(profile.en) + "</p>" +
          "</div>" +
        "</div>" +
        '<dl class="reader-fields">' +
          '<div><dt>代表色</dt><dd><i class="reader-swatch" style="background:' + esc(profile.color) + '"></i>' + esc(profile.colorName) + "</dd></div>" +
          '<div><dt>手写体</dt><dd class="reader-sample">' + esc(profile.sample) + "</dd></div>" +
        "</dl>" +
        '<div class="reader-license"><span>记忆阅读许可证</span><span>MEMORY READING LICENSE</span></div>' +
        '<footer class="reader-card__foot"><span>VOL. I · SINCE 2026.01.01</span><span>读者 ' + esc(profile.number) + "</span></footer>" +
      "</article>"
    );
  }

  function profileEditHtml(profile) {
    const csrf = (window.MemoryLibraryData && window.MemoryLibraryData.CSRF_TOKEN) || "";
    const fonts = [
      ["yflqt", "手写一 · 流云"],
      ["qiji", "手写二 · 奇迹"],
      ["mincho", "宋体 · 记忆"]
    ];
    return (
      '<button class="reader-edit-toggle" id="readerEditToggle" type="button" aria-expanded="false">编辑我的读者证</button>' +
      '<form class="reader-edit-form" id="readerEditForm" enctype="multipart/form-data" hidden>' +
        '<label><span>头像</span><input type="file" name="avatar" accept="image/*"></label>' +
        '<label><span>代表色</span><input type="color" name="color" value="' + esc(profile.color || "#cf8b52") + '"></label>' +
        '<label><span>字体</span><select name="font">' +
          fonts.map(function (item) {
            return '<option value="' + item[0] + '"' + (item[0] === profile.fontKey ? " selected" : "") + ">" + esc(item[1]) + "</option>";
          }).join("") +
        "</select></label>" +
        '<button class="reader-edit-save" type="submit">保存</button>' +
        '<p class="reader-edit-msg" id="readerEditMsg" role="status"></p>' +
        '<input type="hidden" name="csrf_token" value="' + esc(csrf) + '">' +
      "</form>"
    );
  }

  function personalView() {
    const ownId = currentProfileId();
    const own = PROFILES[ownId];
    const body =
      '<div class="reader-room">' +
        '<div class="reader-stack" id="readerStack" data-front="owner">' +
          readerCardFullHtml(PROFILES.owner) +
          readerCardFullHtml(PROFILES.partner) +
        "</div>" +
        '<div class="reader-controls">' +
          '<div class="reader-tabs" role="group" aria-label="切换读者证">' +
            '<button type="button" data-swap-reader="owner" aria-pressed="true">' + esc(PROFILES.owner.name) + "</button>" +
            '<span aria-hidden="true">/</span>' +
            '<button type="button" data-swap-reader="partner" aria-pressed="false">' + esc(PROFILES.partner.name) + "</button>" +
          "</div>" +
          (own ? profileEditHtml(own) : "") +
        "</div>" +
      "</div>";
    return viewShell("view--personal", "05 / READERS", "个人 · 读者证", body, { frameClass: "view__frame--personal" });
  }

  function bindPersonal() {
    const stack = viewLayer.querySelector("#readerStack");
    if (!stack) return;
    const frame = viewLayer.querySelector(".view--personal .view__frame");
    const tabs = Array.prototype.slice.call(viewLayer.querySelectorAll("[data-swap-reader]"));
    const cards = Array.prototype.slice.call(stack.querySelectorAll(".reader-card"));
    function setFront(id) {
      if (!PROFILES[id]) return;
      stack.dataset.front = id;
      cards.forEach(function (card) {
        card.classList.toggle("is-front", card.dataset.reader === id);
        card.classList.toggle("is-back", card.dataset.reader !== id);
        card.setAttribute("aria-hidden", card.dataset.reader === id ? "false" : "true");
      });
      tabs.forEach(function (tab) {
        tab.setAttribute("aria-pressed", String(tab.dataset.swapReader === id));
      });
    }
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        setFront(tab.dataset.swapReader);
      });
    });
    cards.forEach(function (card) {
      card.addEventListener("click", function () {
        if (card.dataset.reader !== stack.dataset.front) setFront(card.dataset.reader);
      });
    });
    const ownId = currentProfileId();
    const toggle = viewLayer.querySelector("#readerEditToggle");
    const form = viewLayer.querySelector("#readerEditForm");
    if (toggle && form) {
      toggle.addEventListener("click", function () {
        const open = form.hidden;
        form.hidden = !open;
        toggle.setAttribute("aria-expanded", String(open));
        if (open) {
          const first = form.querySelector("input, select, button");
          if (first) first.focus();
        }
      });
      form.addEventListener("submit", async function (event) {
        event.preventDefault();
        const msg = form.querySelector("#readerEditMsg");
        const submit = form.querySelector(".reader-edit-save");
        if (submit) submit.disabled = true;
        if (msg) msg.textContent = "保存中…";
        try {
          const response = await fetch("/api/profile", {
            method: "POST",
            body: new FormData(form),
            credentials: "same-origin",
            headers: { Accept: "application/json" }
          });
          const result = await response.json();
          if (!response.ok || !result.ok) {
            if (msg) msg.textContent = (result && result.errors && result.errors.join(" ")) || "保存失败，请重试。";
            return;
          }
          if (result.profile && PROFILES[result.profile.id]) {
            Object.assign(PROFILES[result.profile.id], result.profile);
            if (shelfFrame && shelfFrame.contentWindow) {
              shelfFrame.contentWindow.postMessage(
                { type: "shelf:profile", profile: result.profile },
                "*"
              );
            }
          }
          openView("personal", {}, null, false);
        } catch (error) {
          if (msg) msg.textContent = "保存失败，请检查网络后重试。";
        } finally {
          if (submit) submit.disabled = false;
        }
      });
    }
    if (frame) {
      frame.addEventListener("click", function (event) {
        if (event.target.closest(".reader-card, .reader-controls")) return;
        closeView();
      });
    }
    setFront(ownId);
  }

  /* --------------------------------------------------------------------
     Boot
     -------------------------------------------------------------------- */

  renderShelf();
  renderMenu();
  migrateLegacyCountdownEvents();

  const params = new URLSearchParams(window.location.search);
  if (params.get("view")) {
    const initial = {
      open: params.get("view"),
      category: params.get("category") || "",
      memory: params.get("memory") || ""
    };
    window.setTimeout(function () {
      handleOpenData(initial, null);
    }, 80);
  }
})();
