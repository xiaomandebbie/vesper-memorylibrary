(function () {
  "use strict";

  const PROFILES = window.MemoryLibraryData.PROFILES;
  const MEMORIES = window.MemoryLibraryData.MEMORIES;
  const IS_ADMIN = Boolean(window.MemoryLibraryData.IS_ADMIN);
  const CSRF_TOKEN = window.MemoryLibraryData.CSRF_TOKEN || "";
  const CURRENT_USER = window.MemoryLibraryData.CURRENT_USER || {};
  const TOUCH_HOVER_SELECTOR = ".book-card, #detailSteps [data-memory-id], #readerBookContent .reader-note[data-memory-id]";
  let touchHoverTarget = null;
  let touchTargetStart = null;
  let suppressClickUntil = 0;

  function currentProfileId() {
    const found = Object.keys(PROFILES).find(function (key) {
      return PROFILES[key].user_id === CURRENT_USER.id;
    });
    if (found) return found;
    return CURRENT_USER.role === "owner" ? "owner" : "partner";
  }

  const books = window.MemoryLibraryData.BOOKS || {
    then: {
      title: "往期回顾",
      year: "2026",
      description: "把今天和过去叠在一起。",
      steps: [],
      prompt: "示例手册"
    },
    heart: {
      title: "心动书单",
      year: "2026",
      description: "把最近被想起的关键词排成一张记忆网格。",
      steps: [],
      prompt: "示例关键词"
    },
    hidden: {
      title: "小众独家",
      year: "2026",
      description: "那些很久没有被翻开的书。",
      steps: [],
      prompt: "示例手册"
    }
  };

  const categoryArt = {
    then: { image: "assets/covers/cover-compass.jpg", ink: "#31291e" },
    heart: { image: "assets/covers/cover-roots.jpg", ink: "#4b281a" },
    hidden: { image: "assets/covers/cover-arrow.jpg", ink: "#293024" }
  };

  const memoryArtByTheme = {
    ink: categoryArt.then,
    slate: categoryArt.hidden,
    moss: categoryArt.heart,
    clay: categoryArt.heart,
    wine: categoryArt.then,
    parchment: categoryArt.hidden
  };

  /* Break long memory titles at phrase boundaries instead of leaving an orphan character. */
  const coverTitleBreaks = {};

  const bookmarksKey = "memory-library-bookmarks-v1";

  const body = document.body;
  const stage = document.querySelector(".stage");
  const categoryGallery = document.querySelector("#categoryGallery");
  const memoryGallery = document.querySelector("#memoryGallery");
  const detailPanel = document.querySelector("#detailPanel");
  const detailTitle = document.querySelector("#detailTitle");
  const detailTabs = document.querySelector("#detailTabs");
  const detailScroll = document.querySelector("#detailScroll");
  const detailSteps = document.querySelector("#detailSteps");
  const memoriesLabel = document.querySelector("#memoriesLabel");
  const detailYear = document.querySelector("#detailYear");
  const categorySections = document.querySelector("#categorySections");
  const memorySections = document.querySelector("#memorySections");
  const memoryMeta = document.querySelector("#memoryMeta");
  const memoryStory = document.querySelector("#memoryStory");
  const memoryHistory = document.querySelector("#memoryHistory");
  const backButton = document.querySelector("#backButton");
  const clueButton = document.querySelector("#clueButton");
  const notesButton = document.querySelector("#notesButton");
  const editButton = document.querySelector("#editButton");
  const sealButton = document.querySelector("#sealButton");
  const guideButton = document.querySelector("#guideButton");
  const saveButton = document.querySelector("#saveButton");
  const toast = document.querySelector("#toast");
  const readerBook = document.querySelector("#readerBook");
  const readerBookObject = document.querySelector("#readerBookObject");
  const readerBookTitle = document.querySelector("#readerBookTitle");
  const readerBookNote = document.querySelector("#readerBookNote");
  const readerBookMobileTitle = document.querySelector("#readerBookMobileTitle");
  const readerBookContent = document.querySelector("#readerBookContent");
  const readerBookCoverTitle = document.querySelector("#readerBookCoverTitle");
  const noteLayer = document.querySelector("#noteLayer");
  const noteLayerStack = document.querySelector("#noteLayerStack");
  const editLayer = document.querySelector("#editLayer");
  const editForm = document.querySelector("#editForm");
  const editShort = document.querySelector("#editShort");
  const editTitle = document.querySelector("#editTitle");
  const editShortEn = document.querySelector("#editShortEn");
  const editStory = document.querySelector("#editStory");
  const editDate = document.querySelector("#editDate");
  const editWeight = document.querySelector("#editWeight");
  const editTags = document.querySelector("#editTags");
  const editCsrf = document.querySelector("#editCsrf");
  const editError = document.querySelector("#editError");
  const editCancel = document.querySelector("#editCancel");
  const annotationLayer = document.querySelector("#annotationLayer");
  const annotationForm = document.querySelector("#annotationForm");
  const annotationQuote = document.querySelector("#annotationQuote");
  const annotationExisting = document.querySelector("#annotationExisting");
  const annotationNote = document.querySelector("#annotationNote");
  const annotationError = document.querySelector("#annotationError");
  const annotationIndex = document.querySelector("#annotationIndex");
  const annotationCsrf = document.querySelector("#annotationCsrf");
  const annotationCancel = document.querySelector("#annotationCancel");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const protoIndex = window.location.pathname.indexOf("/proto/");
  const appBase = protoIndex === -1 ? "" : window.location.pathname.slice(0, protoIndex);
  const loggedMemoryReads = new Set();

  function logActivity(action, targetType, targetId, title, detail) {
    try {
      const body = new URLSearchParams();
      body.set("csrf_token", CSRF_TOKEN);
      body.set("action", action);
      body.set("target_type", targetType || "");
      body.set("target_id", targetId == null ? "" : String(targetId));
      body.set("title", title || "");
      body.set("detail", detail || "");
      fetch(appBase + "/api/activity", {
        method: "POST",
        body: body,
        credentials: "same-origin",
        keepalive: true
      }).catch(function () {});
    } catch (error) {}
  }

  const params = new URLSearchParams(window.location.search);
  const requestedMemoryId = params.get("memory");
  const memoryMode = Boolean(requestedMemoryId && MEMORIES[requestedMemoryId]);
  if (!memoryMode) {
    document.documentElement.classList.remove("memory-entry");
  }
  const requestedCategoryId = params.get("category");
  const categoryOriginId = requestedCategoryId && books[requestedCategoryId] ? requestedCategoryId : null;
  const fromCategory = params.get("from") === "category";
  const categoryCards = Array.prototype.slice.call(document.querySelectorAll("#categoryGallery .book-card"));

  let cards = categoryCards.slice();
  let memoryCard = null;
  let selectedCard = null;
  let activeCategoryId = null;
  let activeMemoryId = null;
  let activeKind = null;
  let coverVideos = [];
  let toastTimer = 0;
  let frame = 0;
  let readerCloseTimer = 0;
  let readerPreviousFocus = null;
  let notePreviousFocus = null;
  let pointerX = 0;
  let pointerY = 0;
  let pointerClientX = -10000;
  let pointerClientY = -10000;
  const sealedMemoryIds = new Set();

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function coverTitleHtml(title) {
    const lines = coverTitleBreaks[title] || [title];
    return lines.map(esc).join("<br>");
  }

  function memoryArt(memory) {
    const fallback = memoryArtByTheme[memory.theme] || memoryArtByTheme.ink;
    if (memory.cover) {
      return { image: memory.cover, ink: fallback.ink, motion: false };
    }
    return fallback;
  }

  function getBookmarks() {
    try {
      const value = JSON.parse(window.localStorage.getItem(bookmarksKey) || "[]");
      return new Set(Array.isArray(value) ? value : []);
    } catch (error) {
      return new Set();
    }
  }

  function saveBookmarks(set) {
    try {
      window.localStorage.setItem(bookmarksKey, JSON.stringify(Array.from(set)));
    } catch (error) {
      // Local storage can be unavailable in some embedded contexts.
    }
  }

  function showToast(message) {
    window.clearTimeout(toastTimer);
    toast.textContent = message;
    toast.dataset.show = "true";
    toastTimer = window.setTimeout(function () {
      toast.dataset.show = "false";
    }, 1800);
  }

  function storyParagraphs(story) {
    const text = String(story || "")
      .replace(/\{\{hl\}\}|\{\{\/hl\}\}/g, "")
      .replace(/\r\n/g, "\n")
      .replace(/\r/g, "\n");
    return text
      .split("\n")
      .map(function (paragraph) {
        return (paragraph.match(/[^。！？!?]+[。！？!?]*/g) || []).filter(function (chunk) {
          return chunk.trim();
        });
      })
      .filter(function (paragraph) {
        return paragraph.length;
      });
  }

  function storySentences(story) {
    return storyParagraphs(story).reduce(function (all, paragraph) {
      return all.concat(paragraph);
    }, []);
  }

  function latestAnnotations(memory) {
    const map = {};
    (memory.annotations || []).forEach(function (annotation) {
      if (annotation.isLatest) map[annotation.sentenceIndex] = annotation;
    });
    return map;
  }

  function storyHtml(memory) {
    const latest = latestAnnotations(memory);
    let index = 0;
    const html = storyParagraphs(memory.story)
      .map(function (paragraph) {
        return (
          "<p>" +
          paragraph
            .map(function (sentence) {
              const sentenceIndex = index++;
              const latestAnnotation = latest[sentenceIndex];
              const profile = latestAnnotation ? PROFILES[latestAnnotation.author] : null;
              const color = latestAnnotation
                ? (profile && profile.color) || "#c9a24a"
                : "";
              return (
                '<span class="story-sentence' +
                (latestAnnotation ? " is-annotated" : "") +
                '" data-sentence-index="' + sentenceIndex + '"' +
                (color ? ' style="--sentence-color:' + esc(color) + '"' : "") +
                ' tabindex="0" role="button" aria-label="给这句话加批注">' +
                esc(sentence) +
                "</span>"
              );
            })
            .join("") +
          "</p>"
        );
      })
      .join("");
    return html || "<p></p>";
  }

  function memoryCardHtml(memory, memoryId) {
    const art = memoryArt(memory);
    const tags = memory.tags.join(" · ");
    const coverMotion = art.motion === false
      ? ""
      : (
        '<video class="cover-motion" autoplay muted loop playsinline preload="metadata" poster="' + art.image + '">' +
          '<source src="' + art.image.replace(/\.jpg$/, ".mp4") + '" type="video/mp4">' +
        "</video>"
      );
    return (
      '<button class="book-card book-card--memory" type="button" data-book="memory" data-memory-id="' + esc(memoryId) + '" aria-label="翻开《' + esc(memory.title) + '》" style="--cover-color:#eadfc7; --cover:url(\'../' + art.image + '\');">' +
        '<span class="book" aria-hidden="true">' +
          '<span class="book-shadow"></span>' +
          '<span class="book-back"></span>' +
          '<span class="page-block"></span>' +
          '<span class="page-fan"><i></i><i></i><i></i><i></i></span>' +
          '<span class="front-cover">' +
            coverMotion +
            '<span class="cover-copy" style="--cover-ink:' + art.ink + '">' +
              '<span class="cover-kicker">MEMORY · ' + esc(memory.date) + "</span>" +
              '<span class="cover-title">' + coverTitleHtml(memory.title) + "</span>" +
              '<span class="cover-subtitle">' + esc(memory.en) + "</span>" +
              "<span></span>" +
              '<span class="cover-footer">' + esc(tags) + "</span>" +
            "</span>" +
          "</span>" +
          '<span class="open-badge">翻开</span>' +
        "</span>" +
      "</button>"
    );
  }

  function refreshCoverVideos() {
    coverVideos = Array.prototype.slice.call(document.querySelectorAll(".cover-motion"));
    coverVideos.forEach(function (video) {
      const reveal = function () { video.dataset.ready = "true"; };
      if (video.readyState >= 2) reveal();
      else video.addEventListener("loadeddata", reveal, { once: true });
    });
    syncCoverMotion();
  }

  function syncCoverMotion() {
    coverVideos.forEach(function (video) {
      const card = video.closest(".book-card");
      const isVisibleBook = card && card.offsetParent !== null &&
        (body.dataset.mode === "gallery" ||
          (body.dataset.mode === "detail" && card === selectedCard));
      const shouldPlay = !reducedMotion.matches && !document.hidden && isVisibleBook;
      if (!shouldPlay) {
        video.pause();
        return;
      }
      const playRequest = video.play();
      if (playRequest) playRequest.catch(function () {});
    });
  }

  function updateParallax() {
    frame = 0;
    if (reducedMotion.matches) return;

    if (body.dataset.mode === "detail" && selectedCard) {
      const bounds = selectedCard.getBoundingClientRect();
      const bookCenterX = bounds.left + bounds.width / 2;
      const bookCenterY = bounds.top + bounds.height / 2;
      const isPointerInViewport =
        pointerClientX >= 0 &&
        pointerClientX <= window.innerWidth &&
        pointerClientY >= 0 &&
        pointerClientY <= window.innerHeight;
      const horizontalReach = pointerClientX < bookCenterX
        ? Math.max(bookCenterX, 1)
        : Math.max(window.innerWidth - bookCenterX, 1);
      const verticalReach = pointerClientY < bookCenterY
        ? Math.max(bookCenterY, 1)
        : Math.max(window.innerHeight - bookCenterY, 1);
      const viewportX = isPointerInViewport
        ? Math.max(-1, Math.min(1, (pointerClientX - bookCenterX) / horizontalReach))
        : -5 / 16;
      const viewportY = isPointerInViewport
        ? Math.max(-1, Math.min(1, (pointerClientY - bookCenterY) / verticalReach))
        : 0;
      selectedCard.style.setProperty("--detail-yaw", viewportX * 16 + "deg");
      selectedCard.style.setProperty("--detail-pitch", viewportY * -10 + "deg");
      selectedCard.dataset.orbiting = String(isPointerInViewport);
      return;
    }

    if (body.dataset.mode !== "gallery") return;

    document.documentElement.style.setProperty("--mx", pointerX * 11 + "px");
    document.documentElement.style.setProperty("--my", pointerY * 8 + "px");

    cards.forEach(function (card, index) {
      const depth = cards.length === 3 && index === 1 ? 1 : 0.58;
      card.style.setProperty("--local-x", pointerX * 15 * depth + "px");
      card.style.setProperty("--local-y", pointerY * 9 * depth + "px");
    });
  }

  function docStepItem(step) {
    const item = document.createElement("li");
    const copy = document.createElement("span");
    const title = document.createElement("strong");
    const bodyCopy = document.createElement("span");
    copy.className = "doc-step-copy";
    title.textContent = step.title;
    bodyCopy.textContent = step.body;
    copy.append(title, bodyCopy);
    item.append(copy);
    item.dataset.memoryId = step.memoryId;
    item.classList.add("is-clickable");
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    item.setAttribute("aria-label", "翻开记忆：" + step.title);
    return item;
  }

  function setCategoryTabs(activeId) {
    if (!detailTabs) return;
    detailTabs.hidden = !activeId;
    Array.prototype.forEach.call(
      detailTabs.querySelectorAll("[data-switch-book]"),
      function (button) {
        const active = button.dataset.switchBook === activeId;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", String(active));
      }
    );
  }

  function renderCategoryDetail(card) {
    const data = books[card.dataset.book];
    if (!data) return false;
    activeCategoryId = card.dataset.book;
    activeMemoryId = null;
    activeKind = "category";

    detailTitle.textContent = data.title;
    detailYear.textContent = data.year;
    categorySections.hidden = false;
    memorySections.hidden = true;
    if (data.groups) {
      const labels = data.groups.map(function (group) { return group.label; });
      if (memoriesLabel) memoriesLabel.textContent = labels.join(" · ");
      detailSteps.replaceChildren();
      data.groups.forEach(function (group) {
        const heading = document.createElement("li");
        heading.className = "doc-group-label";
        heading.textContent = group.label + " · " + group.date.replace(/-/g, ".");
        detailSteps.append(heading);
        if (!group.steps.length) {
          const empty = document.createElement("li");
          empty.className = "doc-group-empty";
          empty.textContent = "这一天没有留下记忆。";
          detailSteps.append(empty);
        } else {
          group.steps.forEach(function (step) {
            detailSteps.append(docStepItem(step));
          });
        }
      });
    } else {
      if (memoriesLabel) memoriesLabel.textContent = data.steps.length + "条记忆";
      detailSteps.replaceChildren.apply(detailSteps, data.steps.map(docStepItem));
    }
    setCategoryTabs(activeCategoryId);
    if (editButton) editButton.hidden = true;
    if (sealButton) sealButton.hidden = true;
    detailPanel.dataset.kind = "category";
    detailPanel.dataset.category = activeCategoryId;
    saveButton.setAttribute("aria-pressed", "false");
    saveButton.setAttribute("aria-label", "收藏这本书");
    return true;
  }

  function historyHtml(memory) {
    const items = memory.history || [];
    let rows = "";
    if (!items.length) {
      rows = '<p class="memory-history__empty">还没有修改记录。</p>';
    } else {
      rows = items.map(function (item) {
        return (
          '<li class="memory-history__item">' +
          '<span class="memory-history__dot" style="background:' + esc(item.color || "#9c8a70") + '"></span>' +
          '<span class="memory-history__name">' + esc(item.name || "管理员") + "</span>" +
          '<span class="memory-history__time">' + esc(item.time || "") + "</span>" +
          "</li>"
        );
      }).join("");
      rows = '<ul class="memory-history__list">' + rows + "</ul>";
    }
    return '<h3 class="memory-history__heading">修改记录</h3>' + rows;
  }

  function renderMemoryDetail(card) {
    const memoryId = card.dataset.memoryId;
    const memory = memoryId ? MEMORIES[memoryId] : null;
    if (!memory) return false;
    if (!loggedMemoryReads.has(memoryId)) {
      loggedMemoryReads.add(memoryId);
      logActivity("read_memory", "memory", memory.id, memory.title, "");
    }
    activeMemoryId = memoryId;
    activeCategoryId = null;
    activeKind = "memory";
    setSealState(sealedMemoryIds.has(memoryId));

    detailTitle.textContent = memory.title;
    detailYear.textContent = memory.date.slice(0, 4);
    categorySections.hidden = true;
    memorySections.hidden = false;
    setCategoryTabs(null);
    if (editButton) editButton.hidden = false;
    if (sealButton) sealButton.hidden = !IS_ADMIN;
    const chatSource = memory.hasChatSource
      ? '<a class="memory-source-link" href="' +
        esc(appBase + "/chats?memory=" + encodeURIComponent(memory.id)) +
        '" target="_top">查看聊天原句</a>'
      : "";
    const effectiveWeight = Number(memory.effectiveWeight || memory.weight) || 0;
    const weightMeta = effectiveWeight
      ? '<span title="手动 ' + esc(String(memory.weight || 5)) +
        ' · 查看 ' + Math.max(0, Number(memory.viewCount) || 0) +
        ' 次 · 搜索命中 ' + Math.max(0, Number(memory.searchCount) || 0) +
        ' 次 · 对话反馈 ' + Math.trunc(Number(memory.feedbackScore) || 0) +
        '">当前权重 ' + effectiveWeight.toFixed(1) + "/10</span>"
      : "";
    memoryMeta.innerHTML =
      "<span>" + esc(memory.date) + '</span><span>' + esc(memory.tags.join(" / ")) + "</span>" +
      weightMeta + chatSource;
    memoryStory.innerHTML = storyHtml(memory);
    if (memoryHistory) memoryHistory.innerHTML = historyHtml(memory);
    detailPanel.dataset.kind = "memory";
    detailPanel.dataset.memoryId = memoryId;

    const saved = getBookmarks().has(memoryId);
    saveButton.setAttribute("aria-pressed", String(saved));
    saveButton.setAttribute("aria-label", saved ? "取消收藏这段记忆" : "收藏这段记忆");
    return true;
  }

  function setSealState(sealed) {
    if (sealButton) {
      sealButton.textContent = sealed ? "撤销封存" : "封存";
      sealButton.setAttribute("aria-label", sealed ? "撤销封存，恢复这条记忆" : "封存这条记忆");
      sealButton.classList.toggle("is-sealed", sealed);
    }
    if (editButton) editButton.disabled = sealed;
  }

  function updateMemoryCardCover(memory, memoryId) {
    if (!selectedCard || selectedCard.dataset.memoryId !== memoryId) return;
    const titleEl = selectedCard.querySelector(".cover-title");
    const kicker = selectedCard.querySelector(".cover-kicker");
    const subtitle = selectedCard.querySelector(".cover-subtitle");
    const footer = selectedCard.querySelector(".cover-footer");
    if (titleEl) titleEl.innerHTML = coverTitleHtml(memory.title);
    if (kicker) kicker.textContent = "MEMORY · " + memory.date;
    if (subtitle) subtitle.textContent = memory.en || "";
    if (footer) footer.textContent = (memory.tags || []).join(" · ");
    selectedCard.setAttribute("aria-label", "翻开《" + memory.title + "》");
  }

  function selectBook(card) {
    if (!renderCategoryDetail(card) && !renderMemoryDetail(card)) return;

    selectedCard = card;
    selectedCard.style.setProperty("--detail-yaw", "-5deg");
    selectedCard.style.setProperty("--detail-pitch", "0deg");
    selectedCard.dataset.orbiting = "false";
    detailScroll.scrollTop = 0;
    detailPanel.scrollTop = 0;
    cards.forEach(function (item) {
      item.classList.toggle("selected", item === card);
      item.tabIndex = -1;
    });
    body.dataset.mode = "detail";
    detailPanel.setAttribute("aria-hidden", "false");
    detailPanel.inert = false;
    syncCoverMotion();
    window.setTimeout(function () {
      if (body.dataset.mode === "detail") {
        detailScroll.focus({ preventScroll: true });
      }
      if (window.innerWidth > 900) stage.scrollTop = 0;
    }, reducedMotion.matches ? 0 : 700);
  }

  function closeDetail() {
    if (body.dataset.mode !== "detail") return;
    body.dataset.mode = "gallery";
    detailPanel.setAttribute("aria-hidden", "true");
    detailPanel.inert = true;
    const lastCard = selectedCard;
    if (lastCard) {
      lastCard.style.setProperty("--detail-yaw", "-5deg");
      lastCard.style.setProperty("--detail-pitch", "0deg");
      lastCard.dataset.orbiting = "false";
    }
    syncCoverMotion();
    window.setTimeout(function () {
      if (body.dataset.mode === "detail") return;
      cards.forEach(function (card) {
        card.classList.remove("selected");
        card.tabIndex = 0;
      });
      selectedCard = null;
      if (lastCard) lastCard.focus({ preventScroll: true });
      if (window.innerWidth > 900) stage.scrollTop = 0;
    }, reducedMotion.matches ? 0 : 700);
  }

  function requestClose() {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage({ type: "memory-float:close" }, "*");
      return;
    }
    window.location.href = "home.html";
  }

  function leaveMemoryBook() {
    if (memoryMode && fromCategory && categoryOriginId) {
      window.location.href = "float.html?category=" + encodeURIComponent(categoryOriginId);
      return;
    }
    requestClose();
  }

  function notesForCategory(categoryId) {
    const category = books[categoryId];
    if (!category) return [];
    const result = [];
    category.steps.forEach(function (step) {
      const memory = MEMORIES[step.memoryId];
      if (!memory) return;
      (memory.notes || []).forEach(function (note) {
        result.push({ author: note.author, text: note.text, memoryTitle: memory.title, memoryId: step.memoryId });
      });
    });
    return result;
  }

  function notesForMemory(memory, memoryId) {
    return (memory.notes || []).map(function (note) {
      return { author: note.author, text: note.text, memoryTitle: memory.title, memoryId: memoryId };
    });
  }

  function renderNotesBook(notes, emptyText) {
    if (!notes.length) return '<p class="reader-empty">' + esc(emptyText) + "</p>";
    return (
      '<ol class="reader-notes-list">' +
      notes.map(function (note) {
        const profile = PROFILES[note.author] || PROFILES.owner;
        const fontStyle = profile.fontFamily
          ? ' style="font-family:' + esc(profile.fontFamily) + '"'
          : "";
        return (
          '<li class="reader-note' + (note.memoryId ? " is-clickable" : "") + '"' +
          (note.memoryId ? ' data-memory-id="' + esc(note.memoryId) + '" tabindex="0" role="button"' : "") +
          '>' +
            '<span class="reader-note__dot" style="background:' + esc(profile.color) + '"></span>' +
            '<div class="reader-note__body">' +
              '<div class="reader-note__head">' +
                '<span class="reader-note__author"' + fontStyle + ">" + esc(profile.name) + "</span>" +
                '<span class="reader-note__source">' + esc(note.memoryTitle) + "</span>" +
              "</div>" +
              '<p class="reader-note__text"' + fontStyle + ">" + esc(note.text) + "</p>" +
            "</div>" +
          "</li>"
        );
      }).join("") +
      "</ol>"
    );
  }

  function paperSlipHtml(options) {
    const modifier = options.modifier ? " " + options.modifier : "";
    const fontStyle = options.fontFamily
      ? ' style="font-family:' + esc(options.fontFamily) + '"'
      : "";
    const author = options.author
      ? (
        '<div class="paper-slip__author">' +
          '<span class="paper-slip__dot" style="background:' + esc(options.color || "#cf8b52") + '"></span>' +
          '<span' + fontStyle + '>' + esc(options.author) + "</span>" +
        "</div>"
      )
      : '<div class="paper-slip__label">' + esc(options.label || "") + "</div>";
    return (
      '<article class="paper-slip' + modifier + '">' +
        '<span class="paper-slip__tape" aria-hidden="true"></span>' +
        author +
        '<p class="paper-slip__text"' + fontStyle + ">" + options.text + "</p>" +
        '<span class="paper-slip__mark">' + esc(options.mark || "") + "</span>" +
      "</article>"
    );
  }

  function noteSlipHtml(note) {
    const profile = PROFILES[note.author] || PROFILES.owner;
    return paperSlipHtml({
      modifier: "paper-slip--" + esc(note.author),
      author: profile.name,
      color: profile.color,
      fontFamily: profile.fontFamily,
      text: esc(note.text),
      mark: (note.memoryTitle ? note.memoryTitle + " · " : "") + "批注 · NOTE"
    });
  }

  function openNoteSlips(kind) {
    if (!noteLayer || !noteLayerStack) return;
    const category = activeCategoryId ? books[activeCategoryId] : null;
    const memory = activeMemoryId ? MEMORIES[activeMemoryId] : null;
    if (!category && !memory) return;

    let slips = "";
    let label = "记忆图书馆";
    let heading = "批注";

    if (kind === "clue" && category) {
      const clues = category.prompt.split("/").map(function (part) { return part.trim(); }).filter(Boolean);
      heading = "浮现线索";
      label = category.title;
      slips = paperSlipHtml({
        modifier: "paper-slip--plain paper-slip--clue",
        label: heading,
        text: esc(clues.join(" · ")),
        mark: category.title + " · CLUE"
      });
    } else if (kind === "guide" && category) {
      heading = "翻页指南";
      label = category.title;
      slips = paperSlipHtml({
        modifier: "paper-slip--plain paper-slip--guide",
        label: heading,
        text: esc(category.description),
        mark: category.title + " · GUIDE"
      });
    } else if (kind === "notes") {
      const notes = category ? notesForCategory(activeCategoryId) : notesForMemory(memory, activeMemoryId);
      heading = "读批注";
      label = category ? category.title : memory.title;
      slips = notes.length
        ? notes.map(noteSlipHtml).join("")
        : paperSlipHtml({
            modifier: "paper-slip--plain",
            label: "批注",
            text: "这一页还没有留下批注。",
            mark: label
          });
    } else {
      return;
    }

    noteLayerStack.innerHTML = slips;
    noteLayer.setAttribute("aria-label", heading + " · " + label);
    notePreviousFocus = document.activeElement;
    noteLayer.hidden = false;
    document.body.classList.add("note-open");
    window.requestAnimationFrame(function () {
      noteLayerStack.scrollTop = 0;
      noteLayerStack.focus({ preventScroll: true });
    });
  }

  function closeNoteSlips() {
    if (!noteLayer || noteLayer.hidden) return;
    noteLayer.hidden = true;
    document.body.classList.remove("note-open");
    if (notePreviousFocus && typeof notePreviousFocus.focus === "function") {
      notePreviousFocus.focus({ preventScroll: true });
    }
  }

  let annotationSentenceIndex = -1;

  function showAnnotationError(message) {
    if (!annotationError) return;
    annotationError.textContent = message || "";
    annotationError.hidden = !message;
  }

  function closeAnnotation() {
    if (!annotationLayer) return;
    annotationLayer.hidden = true;
    annotationSentenceIndex = -1;
    showAnnotationError("");
  }

  function annotationExistingHtml(annotations) {
    return annotations
      .map(function (annotation) {
        const profile = PROFILES[annotation.author] || PROFILES.owner;
        const font = profile.fontFamily || "var(--font-serif)";
        return (
          '<div class="annotation-existing__item">' +
            '<span class="annotation-existing__dot" style="background:' + esc(profile.color || "#cf8b52") + '"></span>' +
            '<div>' +
              '<strong style="font-family:' + esc(font) + '">' + esc(profile.name) + "</strong>" +
              '<p style="font-family:' + esc(font) + '">' + esc(annotation.text) + "</p>" +
            "</div>" +
          "</div>"
        );
      })
      .join("");
  }

  function openAnnotationForSentence(sentenceIndex) {
    const memory = activeMemoryId ? MEMORIES[activeMemoryId] : null;
    if (!memory || !annotationLayer) return;
    const sentences = storySentences(memory.story);
    if (!sentences[sentenceIndex]) return;
    annotationSentenceIndex = sentenceIndex;
    annotationQuote.textContent = sentences[sentenceIndex];
    annotationIndex.value = String(sentenceIndex);
    annotationCsrf.value = CSRF_TOKEN;
    showAnnotationError("");
    const existing = (memory.annotations || []).filter(function (annotation) {
      return annotation.sentenceIndex === sentenceIndex;
    });
    const own = existing.find(function (annotation) {
      return annotation.author === currentProfileId();
    });
    annotationNote.value = own ? own.text : "";
    annotationExisting.innerHTML = annotationExistingHtml(existing);
    annotationExisting.hidden = !existing.length;
    annotationLayer.hidden = false;
    window.requestAnimationFrame(function () {
      annotationNote.focus({ preventScroll: true });
    });
  }

  async function submitAnnotation(event) {
    event.preventDefault();
    const memory = activeMemoryId ? MEMORIES[activeMemoryId] : null;
    if (!memory || annotationSentenceIndex < 0 || !annotationForm) return;
    const submit = annotationForm.querySelector('button[type="submit"]');
    if (submit) submit.disabled = true;
    showAnnotationError("");
    try {
      const response = await fetch(
        appBase + "/api/memories/" + encodeURIComponent(memory.id) + "/annotations",
        {
          method: "POST",
          body: new FormData(annotationForm),
          headers: { Accept: "application/json" },
          credentials: "same-origin"
        }
      );
      let result = null;
      try {
        result = await response.json();
      } catch (error) {
        result = null;
      }
      if (!response.ok || !result || !result.ok) {
        showAnnotationError(
          (result && result.errors && result.errors.join(" ")) ||
          "批注没有保存成功，请重试。"
        );
        return;
      }
      memory.annotations = result.annotations || [];
      memory.notes = memory.annotations.map(function (annotation) {
        return {
          author: annotation.author,
          text: annotation.text,
          sentenceIndex: annotation.sentenceIndex,
          sentenceText: annotation.sentenceText
        };
      });
      if (memoryStory) memoryStory.innerHTML = storyHtml(memory);
      closeAnnotation();
      showToast("批注已保存。");
    } catch (error) {
      showAnnotationError("批注没有保存成功，请检查网络后重试。");
    } finally {
      if (submit) submit.disabled = false;
    }
  }

  function openReaderBook(kind) {
    if (!readerBook) return;
    const category = activeCategoryId ? books[activeCategoryId] : null;
    const memory = activeMemoryId ? MEMORIES[activeMemoryId] : null;
    if (!category && !memory) return;

    let bookTitle = "";
    let subtitle = "";
    let coverTitle = "";
    let coverImage = "";
    let coverInk = "#31291e";
    let content = "";

    if (category) {
      coverTitle = category.title;
      coverImage = categoryArt[activeCategoryId].image;
      coverInk = categoryArt[activeCategoryId].ink;
    } else {
      const art = memoryArt(memory);
      coverTitle = memory.title;
      coverImage = art.image;
      coverInk = art.ink;
    }

    if (kind === "clue" && category) {
      bookTitle = "浮现线索";
      subtitle = category.title;
      const clues = category.prompt.split("/").map(function (part) { return part.trim(); }).filter(Boolean);
      content =
        '<ul class="reader-clue-list">' +
        clues.map(function (clue) {
          return '<li><span>' + esc(clue) + "</span></li>";
        }).join("") +
        "</ul>";
    } else if (kind === "guide" && category) {
      bookTitle = "翻页指南";
      subtitle = category.title;
      content = '<p class="reader-prose">' + esc(category.description) + "</p>";
    } else if (kind === "notes") {
      const notes = category ? notesForCategory(activeCategoryId) : notesForMemory(memory, activeMemoryId);
      bookTitle = "读批注";
      subtitle = category ? category.title : memory.title;
      content = renderNotesBook(notes, "这本书里还没有批注。");
    } else {
      return;
    }

    readerBookTitle.textContent = bookTitle;
    readerBookNote.textContent = subtitle;
    readerBookMobileTitle.textContent = bookTitle;
    readerBookCoverTitle.innerHTML = coverTitleHtml(coverTitle);
    readerBookCoverTitle.style.color = coverInk;
    readerBookContent.innerHTML = content;
    readerBookObject.style.setProperty("--reader-cover-image", "url('../" + coverImage + "')");
    readerBookObject.style.setProperty("--reader-cover-ink", coverInk);
    readerBook.setAttribute("aria-label", bookTitle + " · " + subtitle);
    readerBook.dataset.kind = kind;

    window.clearTimeout(readerCloseTimer);
    readerPreviousFocus = document.activeElement;
    readerBook.hidden = false;
    document.body.classList.add("reader-open");
    // Force a reflow so the cover takes its closed position before the flip starts.
    void readerBookObject.offsetWidth;
    window.requestAnimationFrame(function () {
      readerBook.classList.add("is-open");
      readerBookObject.focus({ preventScroll: true });
    });
  }

  function closeReader() {
    if (!readerBook || readerBook.hidden) return;
    readerBook.classList.remove("is-open");
    document.body.classList.remove("reader-open");
    window.clearTimeout(readerCloseTimer);
    readerCloseTimer = window.setTimeout(function () {
      if (!readerBook.classList.contains("is-open")) readerBook.hidden = true;
    }, reducedMotion.matches ? 0 : 650);
    if (readerPreviousFocus && typeof readerPreviousFocus.focus === "function") {
      readerPreviousFocus.focus({ preventScroll: true });
    }
  }

  function bindCard(card) {
    card.addEventListener("click", function () {
      selectBook(card);
    });
    card.addEventListener("pointerenter", function () {
      card.dataset.hovered = "true";
    });
    card.addEventListener("pointerleave", function (event) {
      if (event.pointerType === "touch" && touchHoverTarget === card) return;
      card.dataset.hovered = "false";
    });
  }

  function applyTouchHover(target) {
    if (target.classList.contains("book-card")) target.dataset.hovered = "true";
    else target.classList.add("is-touch-hover");
    touchHoverTarget = target;
  }

  function clearTouchHover() {
    if (!touchHoverTarget) return;
    if (touchHoverTarget.classList.contains("book-card")) {
      touchHoverTarget.dataset.hovered = "false";
    }
    touchHoverTarget.classList.remove("is-touch-hover");
    touchHoverTarget = null;
  }

  /* Set up the relevant gallery. */
  if (memoryMode) {
    body.classList.add("memory-view");
    categoryGallery.hidden = true;
    memoryGallery.hidden = false;
    memoryCard = document.createElement("div");
    memoryCard.innerHTML = memoryCardHtml(MEMORIES[requestedMemoryId], requestedMemoryId);
    memoryCard = memoryCard.firstElementChild;
    memoryGallery.appendChild(memoryCard);
    cards = [memoryCard];
    document.title = MEMORIES[requestedMemoryId].title + " · 记忆图书馆";
  } else {
    memoryGallery.hidden = true;
  }

  cards.forEach(bindCard);

  document.addEventListener("pointerdown", function (event) {
    if (event.pointerType === "touch") {
      const target = event.target.closest ? event.target.closest(TOUCH_HOVER_SELECTOR) : null;
      if (!target) {
        clearTouchHover();
        suppressClickUntil = 0;
        touchTargetStart = null;
        return;
      }
      touchTargetStart = { target: target, x: event.clientX, y: event.clientY };
      return;
    }
    clearTouchHover();
    suppressClickUntil = 0;
    touchTargetStart = null;
  }, true);

  document.addEventListener("pointerup", function (event) {
    if (event.pointerType !== "touch") return;
    const start = touchTargetStart;
    touchTargetStart = null;
    if (!start) return;
    const distance = Math.abs(event.clientX - start.x) + Math.abs(event.clientY - start.y);
    if (distance > 18) {
      clearTouchHover();
      suppressClickUntil = Date.now() + 700;
      return;
    }
    const target = event.target.closest ? event.target.closest(TOUCH_HOVER_SELECTOR) : null;
    if (target !== start.target) return;
    if (touchHoverTarget === start.target) {
      clearTouchHover();
      suppressClickUntil = 0;
      start.target.click();
      suppressClickUntil = Date.now() + 900;
    } else {
      clearTouchHover();
      applyTouchHover(start.target);
      suppressClickUntil = Date.now() + 900;
    }
  }, true);

  document.addEventListener("pointercancel", function (event) {
    if (event.pointerType !== "touch") return;
    touchTargetStart = null;
  }, true);

  document.addEventListener("click", function (event) {
    if (Date.now() < suppressClickUntil) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  window.addEventListener("pointermove", function (event) {
    if (event.pointerType === "touch") return;
    pointerX = event.clientX / window.innerWidth - 0.5;
    pointerY = event.clientY / window.innerHeight - 0.5;
    pointerClientX = event.clientX;
    pointerClientY = event.clientY;
    if (!frame) frame = window.requestAnimationFrame(updateParallax);
  }, { passive: true });

  window.addEventListener("pointerleave", function () {
    pointerX = 0;
    pointerY = 0;
    pointerClientX = -10000;
    pointerClientY = -10000;
    if (!frame) frame = window.requestAnimationFrame(updateParallax);
  });

  if (clueButton) {
    clueButton.addEventListener("click", function () {
      openNoteSlips("clue");
    });
  }

  if (notesButton) {
    notesButton.addEventListener("click", function () {
      openNoteSlips("notes");
    });
  }

  if (guideButton) {
    guideButton.addEventListener("click", function () {
      openNoteSlips("guide");
    });
  }

  if (saveButton) {
    saveButton.addEventListener("click", function () {
      if (activeMemoryId) {
        const bookmarks = getBookmarks();
        const saved = !bookmarks.has(activeMemoryId);
        if (saved) bookmarks.add(activeMemoryId);
        else bookmarks.delete(activeMemoryId);
        saveBookmarks(bookmarks);
        saveButton.setAttribute("aria-pressed", String(saved));
        saveButton.setAttribute("aria-label", saved ? "取消收藏这段记忆" : "收藏这段记忆");
        showToast(saved ? "已收藏这段记忆，权重 +1。" : "已取消收藏。");
      } else {
        const saved = saveButton.getAttribute("aria-pressed") !== "true";
        saveButton.setAttribute("aria-pressed", String(saved));
        showToast(saved ? "已收藏这本记忆手册。" : "已从收藏里移出。");
      }
    });
  }

  document.addEventListener("click", function (event) {
    const toastTarget = event.target.closest("[data-toast]");
    if (toastTarget) {
      event.preventDefault();
      showToast(toastTarget.dataset.toast);
    }
  });

  if (readerBook) {
    readerBook.addEventListener("click", function (event) {
      if (!event.target.closest(".reader-book__object")) closeReader();
    });
  }

  if (noteLayer) {
    noteLayer.addEventListener("click", function (event) {
      if (!event.target.closest(".note-layer__stack")) closeNoteSlips();
    });
  }

  function openMemoryPage(memoryId) {
    if (!memoryId || !MEMORIES[memoryId]) return;
    const origin = activeCategoryId || (memoryMode ? categoryOriginId : null);
    const suffix = origin ? "&from=category&category=" + encodeURIComponent(origin) : "";
    window.location.href = "float.html?memory=" + encodeURIComponent(memoryId) + suffix;
  }

  if (detailSteps) {
    detailSteps.addEventListener("click", function (event) {
      const item = event.target.closest("[data-memory-id]");
      if (item) openMemoryPage(item.dataset.memoryId);
    });
    detailSteps.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      const item = event.target.closest("[data-memory-id]");
      if (!item) return;
      event.preventDefault();
      openMemoryPage(item.dataset.memoryId);
    });
  }

  if (readerBookContent) {
    readerBookContent.addEventListener("click", function (event) {
      const note = event.target.closest(".reader-note[data-memory-id]");
      if (note) openMemoryPage(note.dataset.memoryId);
    });
    readerBookContent.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      const note = event.target.closest(".reader-note[data-memory-id]");
      if (!note) return;
      event.preventDefault();
      openMemoryPage(note.dataset.memoryId);
    });
  }

  if (memoryStory) {
    memoryStory.addEventListener("click", function (event) {
      const sentence = event.target.closest(".story-sentence");
      if (sentence) openAnnotationForSentence(Number(sentence.dataset.sentenceIndex));
    });
    memoryStory.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      const sentence = event.target.closest(".story-sentence");
      if (!sentence) return;
      event.preventDefault();
      openAnnotationForSentence(Number(sentence.dataset.sentenceIndex));
    });
  }

  function showEditError(message) {
    if (!editError) return;
    editError.textContent = message || "";
    editError.hidden = !message;
  }

  function closeEdit() {
    if (editLayer) editLayer.hidden = true;
    showEditError("");
  }

  function openEdit() {
    const memory = activeMemoryId ? MEMORIES[activeMemoryId] : null;
    if (!memory || !editLayer) return;
    editShort.value = memory.title || "";
    editTitle.value = memory.fullTitle || memory.title || "";
    editShortEn.value = memory.en || "";
    editStory.value = memory.story || "";
    editDate.value = memory.dateISO || "";
    editWeight.value = String(memory.weight || 5);
    editTags.value = (memory.tags || []).join(", ");
    if (editCsrf) editCsrf.value = CSRF_TOKEN;
    showEditError("");
    editLayer.hidden = false;
    window.setTimeout(function () {
      if (editShort) editShort.focus();
    }, 40);
  }

  async function submitEdit(event) {
    event.preventDefault();
    if (!activeMemoryId || !editForm) return;
    const shortTitle = (editShort.value || "").trim();
    if (!shortTitle) {
      showEditError("封面标题不能为空。");
      return;
    }
    if (shortTitle.length > 8) {
      showEditError("封面标题最多 8 个字。");
      return;
    }
    showEditError("");
    const formData = new FormData(editForm);
    const saveButton = editForm.querySelector('button[type="submit"]');
    if (saveButton) saveButton.disabled = true;
    try {
      const memory = MEMORIES[activeMemoryId];
      const response = await fetch(
        appBase + "/api/memories/" + encodeURIComponent(memory ? memory.id : activeMemoryId),
        {
          method: "POST",
          body: formData,
          headers: { Accept: "application/json" },
          credentials: "same-origin"
        }
      );
      let result = null;
      try {
        result = await response.json();
      } catch (error) {
        result = null;
      }
      if (!response.ok || !result || !result.ok) {
        const errors = result && Array.isArray(result.errors)
          ? result.errors.join(" ")
          : "保存没有成功，请稍后再试。";
        showEditError(errors);
        return;
      }
      if (!memory || !result.memory) {
        window.location.reload();
        return;
      }
      Object.assign(memory, result.memory);
      updateMemoryCardCover(memory, activeMemoryId);
      renderMemoryDetail(selectedCard);
      document.title = memory.title + " · 记忆图书馆";
      closeEdit();
      showToast("修改已保存。");
    } catch (error) {
      showEditError("保存没有成功，请检查网络后重试。");
    } finally {
      if (saveButton) saveButton.disabled = false;
    }
  }

  async function sealCurrentMemory() {
    if (!activeMemoryId || !IS_ADMIN || !sealButton) return;
    const memory = MEMORIES[activeMemoryId];
    const wasSealed = sealedMemoryIds.has(activeMemoryId);
    sealButton.disabled = true;
    const formData = new FormData();
    formData.append("csrf_token", CSRF_TOKEN);
    try {
      const response = await fetch(
        appBase + "/api/memories/" + encodeURIComponent(memory ? memory.id : activeMemoryId) + (wasSealed ? "/unseal" : "/seal"),
        {
          method: "POST",
          body: formData,
          headers: { Accept: "application/json" },
          credentials: "same-origin"
        }
      );
      let result = null;
      try {
        result = await response.json();
      } catch (error) {
        result = null;
      }
      if (!response.ok || !result || !result.ok) {
        const errors = result && Array.isArray(result.errors)
          ? result.errors.join(" ")
          : "操作没有成功，请稍后再试。";
        showToast(errors);
        return;
      }
      if (wasSealed) {
        sealedMemoryIds.delete(activeMemoryId);
        setSealState(false);
        showToast("已恢复。");
      } else {
        sealedMemoryIds.add(activeMemoryId);
        setSealState(true);
        showToast("已封存。再点一下“撤销封存”恢复。");
      }
    } catch (error) {
      showToast("操作没有成功，请检查网络后重试。");
    } finally {
      sealButton.disabled = false;
    }
  }

  function goBack() {
    if (annotationLayer && !annotationLayer.hidden) {
      closeAnnotation();
    } else if (editLayer && !editLayer.hidden) {
      closeEdit();
    } else if (noteLayer && !noteLayer.hidden) {
      closeNoteSlips();
    } else if (readerBook && !readerBook.hidden) {
      closeReader();
    } else if (memoryMode) {
      leaveMemoryBook();
    } else if (body.dataset.mode === "detail") {
      closeDetail();
    } else {
      requestClose();
    }
  }

  if (backButton) {
    backButton.addEventListener("click", goBack);
  }
  if (detailTabs) {
    detailTabs.addEventListener("click", function (event) {
      const button = event.target.closest("[data-switch-book]");
      if (!button) return;
      const targetCard = cards.find(function (card) {
        return card.dataset.book === button.dataset.switchBook;
      });
      if (targetCard) selectBook(targetCard);
    });
  }
  if (editButton) {
    editButton.addEventListener("click", openEdit);
  }
  if (sealButton) {
    sealButton.addEventListener("click", sealCurrentMemory);
  }
  if (editForm) {
    editForm.addEventListener("submit", submitEdit);
  }
  if (editLayer) {
    editLayer.addEventListener("click", function (event) {
      if (event.target.closest("[data-edit-close]")) closeEdit();
    });
  }
  if (editCancel) {
    editCancel.addEventListener("click", closeEdit);
  }
  if (annotationForm) {
    annotationForm.addEventListener("submit", submitAnnotation);
  }
  if (annotationLayer) {
    annotationLayer.addEventListener("click", function (event) {
      if (event.target.closest("[data-annotation-close]")) closeAnnotation();
    });
  }
  if (annotationCancel) {
    annotationCancel.addEventListener("click", closeAnnotation);
  }

  /*
   * 书本外面是“空白”的世界：在画廊里点空白处回到书架，
   * 在详情里点空白处合上这本书。没有任何显眼的关闭按钮。
   */
  stage.addEventListener("click", function (event) {
    if (event.target.closest(".book-card, .detail-panel, .nav-actions, .toast")) return;
    if (memoryMode) {
      leaveMemoryBook();
    } else if (body.dataset.mode === "detail") {
      closeDetail();
    } else {
      requestClose();
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    goBack();
  });

  refreshCoverVideos();
  document.addEventListener("visibilitychange", syncCoverMotion);
  if (reducedMotion.addEventListener) {
    reducedMotion.addEventListener("change", syncCoverMotion);
  } else if (reducedMotion.addListener) {
    reducedMotion.addListener(syncCoverMotion);
  }

  if (memoryMode) {
    if (!selectedCard && memoryCard && body.dataset.mode === "gallery") {
      selectBook(memoryCard);
    }
  }

  if (!memoryMode && categoryOriginId) {
    window.setTimeout(function () {
      if (selectedCard || body.dataset.mode !== "gallery") return;
      const categoryCard = cards.find(function (card) {
        return card.dataset.book === categoryOriginId;
      });
      if (categoryCard) selectBook(categoryCard);
    }, reducedMotion.matches ? 0 : 350);
  }

  function shanghaiDateStamp(date) {
    const shifted = new Date(date.getTime() + 8 * 60 * 60 * 1000);
    return (
      shifted.getUTCFullYear() +
      "-" +
      String(shifted.getUTCMonth() + 1).padStart(2, "0") +
      "-" +
      String(shifted.getUTCDate()).padStart(2, "0")
    );
  }

  function refreshDailySurfacingIfNeeded() {
    if (document.visibilityState !== "visible" || memoryMode) return;
    if (
      (editLayer && !editLayer.hidden) ||
      (annotationLayer && !annotationLayer.hidden) ||
      (noteLayer && !noteLayer.hidden)
    ) {
      return;
    }
    const data = window.MemoryLibraryData || {};
    const loadedDay = data.TODAY;
    if (!loadedDay || loadedDay === shanghaiDateStamp(new Date())) return;
    try {
      const now = Date.now();
      const last = Number(window.sessionStorage.getItem("surfacing-refresh-at") || 0);
      if (last && now - last < 5 * 60 * 1000) return;
      window.sessionStorage.setItem("surfacing-refresh-at", String(now));
    } catch (error) {
      // If storage is unavailable, the day check alone is still safe.
    }
    window.location.reload();
  }

  window.setInterval(refreshDailySurfacingIfNeeded, 30000);
  document.addEventListener("visibilitychange", refreshDailySurfacingIfNeeded);
})();
