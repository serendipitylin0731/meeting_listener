const $ = (s) => document.querySelector(s),
  app = $("#app");
const state = {
  user: null,
  page: "home",
  meeting: null,
  thread: null,
  auth: "login",
  tab: "summary",
  quota: null,
};
let quotaPending = null,
  quotaTimer = null;
const appearance = { theme: "system", collapsed: false };
try {
  appearance.theme = ["light", "dark", "system"].includes(
    localStorage.getItem("ef_theme"),
  )
    ? localStorage.getItem("ef_theme")
    : "system";
  appearance.collapsed =
    localStorage.getItem("ef_sidebar_collapsed") === "true";
} catch {}
const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
function applyTheme() {
  const resolved =
    appearance.theme === "system"
      ? systemTheme.matches
        ? "dark"
        : "light"
      : appearance.theme;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.style.colorScheme = resolved;
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", resolved === "dark" ? "#101620" : "#f5f7fb");
}
function setTheme(mode) {
  if (!["system", "light", "dark"].includes(mode)) return;
  appearance.theme = mode;
  try {
    localStorage.setItem("ef_theme", mode);
  } catch {}
  applyTheme();
  document.querySelectorAll(".theme-select").forEach((s) => (s.value = mode));
}
if (systemTheme.addEventListener)
  systemTheme.addEventListener("change", () => {
    if (appearance.theme === "system") applyTheme();
  });
applyTheme();
function themeControl() {
  return `<label class="theme-picker" title="外观模式">${icon("moon", 17)}<select class="theme-select" aria-label="外观模式" onchange="setTheme(this.value)">${[
    ["system", "跟随系统"],
    ["light", "浅色模式"],
    ["dark", "深色模式"],
  ]
    .map(
      ([v, t]) =>
        `<option value="${v}" ${appearance.theme === v ? "selected" : ""}>${t}</option>`,
    )
    .join("")}</select></label>`;
}
function toggleSidebar() {
  appearance.collapsed = !appearance.collapsed;
  try {
    localStorage.setItem("ef_sidebar_collapsed", String(appearance.collapsed));
  } catch {}
  document
    .querySelector(".shell")
    ?.classList.toggle("sidebar-collapsed", appearance.collapsed);
  const btn = $("#sidebarToggle");
  if (btn) {
    btn.setAttribute("aria-expanded", String(!appearance.collapsed));
    btn.setAttribute(
      "aria-label",
      appearance.collapsed ? "展开侧栏" : "收起侧栏",
    );
    btn.title = appearance.collapsed ? "展开侧栏" : "收起侧栏";
  }
}
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const fmt = (x) =>
  x
    ? new Date(x).toLocaleString("zh-CN", {
        year: "numeric",
        month: "short",
        day: "numeric",
      })
    : "—";
const time = (x) =>
  `${Math.floor(x / 60000)
    .toString()
    .padStart(2, "0")}:${Math.floor((x / 1000) % 60)
    .toString()
    .padStart(2, "0")}`;
function toast(s) {
  const t = $("#toast");
  t.textContent = s;
  t.style.display = "block";
  clearTimeout(window.toastTimer);
  window.toastTimer = setTimeout(() => (t.style.display = "none"), 5000);
}
async function api(url, options = {}) {
  let o = { ...options, headers: { ...(options.headers || {}) } };
  if (o.body && !(o.body instanceof FormData)) {
    o.headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(url, o);
  let data = await r.json().catch(() => ({ detail: "服务暂时不可用" }));
  if (o.method && o.method !== "GET" && state.user) {
    clearTimeout(quotaTimer);
    quotaTimer = setTimeout(refreshSidebarQuota, 100);
  }
  if (!r.ok)
    throw Error(typeof data.detail === "string" ? data.detail : "请求失败");
  return data;
}
function button(label, action, klass = "light") {
  return `<button class="btn ${klass}" onclick="${action}">${label}</button>`;
}
function head(eyebrow, title, subtitle = "", action = "") {
  return `<div class="pagehead"><div><h1>${title}</h1>${subtitle ? `<p class="subtitle">${subtitle}</p>` : ""}</div>${action}</div>`;
}
function empty(text) {
  return `<div class="empty">${text}</div>`;
}
function modal(title, body, onSubmit, submit = "确认") {
  document.querySelector(".modal-wrap")?.remove();
  const el = document.createElement("div");
  el.className = "modal-wrap";
  el.innerHTML = `<form class="modal"><h2>${title}</h2>${body}<div class="modal-actions"><button type="button" class="btn light cancel">取消</button><button class="btn" type="submit">${submit}</button></div></form>`;
  document.body.append(el);
  el.querySelector(".cancel").onclick = () => el.remove();
  el.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await onSubmit(new FormData(e.target));
      el.remove();
    } catch (err) {
      toast(err.message);
    }
  };
}
function field(label, name, placeholder = "", type = "text", value = "") {
  return `<div class="field"><label for="field-${name}">${label}</label><input id="field-${name}" name="${name}" type="${type}" placeholder="${placeholder}" value="${esc(value)}" required></div>`;
}
function showAuth() {
  app.innerHTML = `<div class="auth-page"><div class="auth-art"><div class="brand"><span class="mark"><img src="/static/logo.svg" width="27" height="27" alt=""></span> EvidenceFlow</div><div class="auth-hero"><h1>会议录音助手</h1><p>录音、转写、纪要。</p></div><small>© EvidenceFlow</small></div><div class="auth-form"><div class="auth-appearance">${themeControl()}</div><div class="auth-box"><h2>${state.auth === "login" ? "登录" : "注册"}</h2><p>${state.auth === "login" ? "" : "填写邮箱和密码。"}</p><form id="authForm">${state.auth === "register" ? field("昵称", "name", "昵称") : ""}${field("邮箱", "email", "you@example.com", "email")}${field("密码", "password", "至少 8 位", "password")}<button class="btn full">${state.auth === "login" ? "登录" : "注册账号"}</button></form><p style="margin-top:20px;text-align:center">${state.auth === "login" ? "还没有账号？" : "已有账号？"} <button class="link" onclick="switchAuth()">${state.auth === "login" ? "创建账号" : "登录"}</button></p></div></div></div>`;
  $("#authForm").onsubmit = async (e) => {
    e.preventDefault();
    let d = Object.fromEntries(new FormData(e.target));
    try {
      await api("/api/" + state.auth, { method: "POST", body: d });
      await boot();
    } catch (err) {
      toast(err.message);
    }
  };
}
function switchAuth() {
  state.auth = state.auth === "login" ? "register" : "login";
  showAuth();
}
async function boot() {
  try {
    const user = await api("/api/me");
    if (state.user?.id !== user.id) state.quota = null;
    state.user = user;
    const params = new URLSearchParams(location.search),
      order = params.get("order");
    if (
      params.get("payment") === "return" &&
      /^[a-f0-9]{32}$/.test(order || "")
    ) {
      state.page = "billing";
      history.replaceState(null, "", location.pathname);
      await render();
      await refreshOrder(order);
      return;
    }
    await render();
  } catch (e) {
    state.user = null;
    state.quota = null;
    showAuth();
  }
}
function icon(name, size = 22) {
  const paths = {
    home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    history: '<path d="M3 11a9 9 0 1 1 3 7M3 4v7h7"/><path d="M12 7v5l3 2"/>',
    wallet:
      '<rect x="3" y="5" width="18" height="15" rx="3"/><path d="M3 8V5a2 2 0 0 1 2-2h12v2M16 11h5v5h-5z"/>',
    upload:
      '<path d="M12 16V3m-5 5 5-5 5 5M4 15v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5"/>',
    mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/>',
    file: '<path d="M14 2H5v20h14V7zM14 2v5h5M8 12h8m-8 4h6"/>',
    spark:
      '<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    chevron: '<path d="m9 5 7 7-7 7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    moon: '<path d="M20.5 13A8.5 8.5 0 0 1 11 3.5 8.5 8.5 0 1 0 20.5 13z"/>',
    panel:
      '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    headphones:
      '<path d="M3 14v-3a9 9 0 0 1 18 0v3"/><rect x="3" y="12" width="4" height="9" rx="2"/><rect x="17" y="12" width="4" height="9" rx="2"/>',
  };
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.file}</svg>`;
}
function sidebarQuota() {
  const q = state.quota,
    minutes = q
      ? Number(q.balance.minutes).toLocaleString("zh-CN", {
          maximumFractionDigits: 1,
        })
      : "—",
    mp = q?.remaining_percent.minutes || 0,
    ap = q?.remaining_percent.tokens || 0,
    ai = q ? aiPercent(ap) : "—",
    description = q
      ? `转写剩余 ${minutes} 分钟，AI 剩余 ${ai}。查看套餐与额度`
      : "查看套餐与额度";
  const track = (value, label) =>
    `<span class="quota-track" role="progressbar" aria-label="${label}" aria-valuemin="0" aria-valuemax="100" ${q ? `aria-valuenow="${value}"` : ""}><i style="width:${value}%"></i></span>`;
  return `<button id="sidebarQuota" class="sidebar-quota" onclick="go('billing')" aria-label="${description}" title="${description}"><span class="quota-rings" aria-hidden="true"><svg width="36" height="36" viewBox="0 0 36 36"><circle class="quota-ring-track" cx="18" cy="18" r="14"/><circle class="quota-ring-minutes" cx="18" cy="18" r="14" pathLength="100" stroke-dasharray="100" stroke-dashoffset="${100 - mp}"/><circle class="quota-ring-track" cx="18" cy="18" r="8"/><circle class="quota-ring-ai" cx="18" cy="18" r="8" pathLength="100" stroke-dasharray="100" stroke-dashoffset="${100 - ap}"/></svg></span><span class="quota-details"><span class="quota-title">剩余用量${icon("chevron", 14)}</span><span class="quota-resource"><span class="quota-resource-label"><span>转写</span><strong>${minutes}<small> 分钟</small></strong></span>${track(mp, "转写剩余比例")}</span><span class="quota-resource"><span class="quota-resource-label"><span>AI 额度</span><strong>${ai}</strong></span>${track(ap, "AI 剩余比例")}</span></span></button>`;
}
function renderSidebarQuota() {
  const card = $("#sidebarQuota");
  if (card) {
    const focused = document.activeElement === card;
    card.outerHTML = sidebarQuota();
    if (focused) $("#sidebarQuota").focus({ preventScroll: true });
  }
}
async function refreshSidebarQuota() {
  if (!state.user) return;
  const owner = state.user.id;
  if (quotaPending?.owner === owner) return quotaPending.promise;
  const pending = { owner };
  pending.promise = api("/api/quota")
    .then((data) => {
      if (state.user?.id !== owner) return;
      state.quota = data;
      renderSidebarQuota();
    })
    .catch(() => {})
    .finally(() => {
      if (quotaPending === pending) quotaPending = null;
    });
  quotaPending = pending;
  return pending.promise;
}
function shell() {
  const selected =
    state.page === "meeting"
      ? "meetings"
      : ["checkout", "purchaseHistory", "usageHistory"].includes(state.page)
        ? "billing"
        : state.page;
  app.innerHTML = `<div class="shell ${appearance.collapsed ? "sidebar-collapsed" : ""}"><aside class="sidebar"><div class="sidebar-heading"><button class="brand brand-button" onclick="go('home')"><span class="mark"><img src="/static/logo.svg" width="27" height="27" alt=""></span><span class="brand-text">EvidenceFlow</span></button><button id="sidebarToggle" class="collapse-toggle" aria-controls="primaryNav" aria-expanded="${!appearance.collapsed}" aria-label="${appearance.collapsed ? "展开侧栏" : "收起侧栏"}" title="${appearance.collapsed ? "展开侧栏" : "收起侧栏"}" onclick="toggleSidebar()"><span class="collapse-label">收起侧栏</span>${icon("panel", 18)}</button></div><nav class="nav" id="primaryNav" aria-label="主导航">${[
    ["home", "home", "开始会议"],
    ["meetings", "history", "会议记录"],
    ["billing", "wallet", "套餐与额度"],
  ]
    .map(
      ([p, i, n]) =>
        `<button class="${selected === p ? "active" : ""}" aria-label="${n}" title="${n}" ${selected === p ? 'aria-current="page"' : ""} onclick="go('${p}')">${icon(i, 20)}<span>${n}</span></button>`,
    )
    .join(
      "",
    )}</nav><div class="sidebar-usage">${sidebarQuota()}</div></aside><main class="main"><header class="topbar"><div class="crumb"><b>${{ home: "开始会议", meetings: "会议记录", meeting: "会议详情", billing: "套餐与额度", checkout: "确认购买", purchaseHistory: "购买记录", usageHistory: "使用记录" }[state.page] || ""}</b></div><div class="header-actions">${themeControl()}<button class="user account-button" onclick="accountMenu()"><span class="avatar">${esc(state.user.name[0] || "U")}</span><span>${esc(state.user.name)}</span></button></div></header><div class="content" id="content"></div></main></div>`;
  refreshSidebarQuota();
}

function accountMenu() {
  modal(
    "你的账号",
    `<p>${esc(state.user.name)}</p><p class="subtitle">${esc(state.user.email)}</p><div class="stack account-actions"><button type="button" class="btn light" onclick="document.querySelector('.modal-wrap').remove();logout()">退出登录</button><button type="button" class="btn danger" onclick="document.querySelector('.modal-wrap').remove();logoutAll()">退出所有设备</button></div>`,
    async () => {},
    "关闭",
  );
}

async function render() {
  window.scrollTo(0, 0);
  if (!state.user) return showAuth();
  shell();
  try {
    if (state.page === "home") await home();
    if (state.page === "meetings") await meetings();
    if (state.page === "meeting") await meeting();

    if (state.page === "billing") await billing();
    if (state.page === "purchaseHistory") await purchaseHistory();
    if (state.page === "usageHistory") await usageHistory();
    if (state.page === "checkout") await checkout();
  } catch (e) {
    $("#content").innerHTML = empty(esc(e.message));
    toast(e.message);
  }
}
async function go(p) {
  if (state.live || state.startingLive) {
    toast("请先结束录音");
    return;
  }
  state.page = p;
  state.meeting = null;
  await render();
}
async function logoutAll() {
  if (state.live || state.startingLive) return toast("请先结束录音");
  if (!confirm("确定退出所有设备？")) return;
  await api("/api/logout-all", { method: "POST" });
  state.user = null;
  state.quota = null;
  showAuth();
}
async function logout() {
  if (state.live || state.startingLive) return toast("请先结束录音");
  await api("/api/logout", { method: "POST" });
  state.user = null;
  state.quota = null;
  showAuth();
}
function tagChips(tags) {
  return (tags || [])
    .map(
      (t) =>
        `<button class="tag-chip" data-tag="${esc(t)}" onclick="filterTag(this.dataset.tag)">#${esc(t)}</button>`,
    )
    .join("");
}
function meetingRow(m) {
  return `<div class="meeting-item-wrap"><button class="meeting-item" onclick="openMeeting('${m.id}')"><span class="meeting-symbol">${icon("file")}</span><span class="row-main"><span class="row-title">${esc(m.title)}</span><span class="row-sub">${fmt(m.created)} · ${m.recording_count || 0} 条录音${m.duration ? " · " + Math.ceil(m.duration / 60) + " 分钟" : ""}</span></span><span class="badge">${esc(m.status)}</span>${icon("chevron", 17)}</button>${m.tags?.length ? `<div class="meeting-row-tags">${tagChips(m.tags)}</div>` : ""}</div>`;
}
async function home() {
  const ms = await api("/api/meetings");
  $("#content").innerHTML =
    `<section class="home-heading"><h1>会议录音</h1></section><div class="start-grid"><section class="start-card upload-start" id="homeDrop"><div class="start-icon">${icon("upload", 28)}</div><h2>上传录音</h2><p>多条录音，存入同一会议。</p><input hidden multiple type="file" id="homeAudio" accept="audio/*,video/*" onchange="uploadFromHome(this.files)"><button class="btn" id="homeUploadButton" onclick="$('#homeAudio').click()">选择文件</button><small>每条不超过 100 MB、2 小时</small></section><section class="start-card live-start"><div class="start-icon">${icon("mic", 28)}</div><h2>实时录入</h2><p>边录音边转写。</p><button class="btn" onclick="newLiveMeeting()">开始录入</button><small>需麦克风权限，并取得参会者同意</small></section></div><section><div class="section-head"><h2>最近会议</h2><button class="btn light small" onclick="go('meetings')">全部记录</button></div><div class="card meeting-list">${ms.length ? ms.slice(0, 5).map(meetingRow).join("") : empty("暂无会议")}</div></section>`;
  const drop = $("#homeDrop");
  drop.ondragover = (e) => {
    e.preventDefault();
    drop.classList.add("dragover");
  };
  drop.ondragleave = () => drop.classList.remove("dragover");
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.classList.remove("dragover");
    uploadFromHome(e.dataTransfer.files);
  };
}
function meetingOptions(ms, includeNew = false) {
  return (
    (includeNew ? '<option value="">新建会议</option>' : "") +
    ms.map((m) => `<option value="${m.id}">${esc(m.title)}</option>`).join("")
  );
}
async function uploadFromHome(files) {
  const items = Array.from(files || []);
  if (!items.length || state.uploading) return;
  const ms = await api("/api/meetings");
  modal(
    "上传录音",
    `<div class="field"><label>保存到</label><select name="meeting">${meetingOptions(ms, true)}</select></div>${field("新会议名称", "title", "会议名称", "text", items[0].name.replace(/\.[^.]+$/, "").slice(0, 200))}<p class="subtitle">已选择 ${items.length} 个文件</p>`,
    async (f) => {
      let mid = f.get("meeting");
      if (!mid)
        mid = (
          await api("/api/meetings", {
            method: "POST",
            body: { title: f.get("title") },
          })
        ).id;
      await uploadFiles(mid, items);
      await openMeeting(mid);
    },
    "上传",
  );
}
async function uploadFiles(mid, files) {
  if (state.uploading) return;
  state.uploading = true;
  let ok = 0,
    errors = [];
  try {
    for (const file of Array.from(files)) {
      if (file.size > 100 * 1024 * 1024) {
        errors.push(file.name + " 超过 100 MB");
        continue;
      }
      const form = new FormData();
      form.append("file", file);
      try {
        await api(`/api/meetings/${mid}/recordings`, {
          method: "POST",
          body: form,
        });
        ok++;
      } catch (e) {
        errors.push(file.name + "：" + e.message);
      }
    }
    toast(
      `已上传 ${ok} 条录音${errors.length ? "；" + errors.join("；") : ""}`,
    );
  } finally {
    state.uploading = false;
  }
}
async function newLiveMeeting() {
  const ms = await api("/api/meetings");
  modal(
    "实时录入",
    `<div class="field"><label>保存到</label><select name="meeting">${meetingOptions(ms, true)}</select></div>${field("新会议名称", "title", "会议名称", "text", new Date().toLocaleDateString("zh-CN") + " 会议")}<p class="subtitle">实时录入按分钟扣费，精确转写另计。</p>`,
    async (f) => {
      let mid = f.get("meeting");
      if (!mid)
        mid = (
          await api("/api/meetings", {
            method: "POST",
            body: { title: f.get("title") },
          })
        ).id;
      await openMeeting(mid);
      await startRecording();
    },
    "开始录入",
  );
}
async function meetings() {
  state.historyMeetings = await api("/api/meetings");
  const tags = [
    ...new Set(state.historyMeetings.flatMap((m) => m.tags || [])),
  ].sort();
  $("#content").innerHTML =
    head("", "会议记录", "", button("新建会议", "newMeeting()", "")) +
    `<div class="history-toolbar"><div class="search-field">${icon("search", 18)}<input id="historySearch" aria-label="搜索会议" placeholder="搜索会议" oninput="filterHistory()"></div><select id="historyTag" aria-label="筛选标签" onchange="state.historyTag=this.value;filterHistory()"><option value="">全部标签</option>${tags.map((t) => `<option value="${esc(t)}" ${state.historyTag === t ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div><div class="card meeting-list" id="historyList"></div>`;
  if (!tags.includes(state.historyTag)) state.historyTag = "";
  filterHistory();
}
function filterHistory() {
  const q = ($("#historySearch")?.value || "").trim().toLowerCase(),
    tag = state.historyTag || "";
  const ms = (state.historyMeetings || []).filter(
    (m) =>
      (!tag || m.tags?.includes(tag)) &&
      `${m.title} ${m.description || ""}`.toLowerCase().includes(q),
  );
  $("#historyList").innerHTML = ms.length
    ? ms.map(meetingRow).join("")
    : empty("暂无匹配的会议");
}
async function filterTag(tag) {
  state.historyTag = tag;
  await go("meetings");
}
function newMeeting() {
  modal(
    "新建会议",
    field("名称", "title", "会议名称"),
    async (f) => {
      const m = await api("/api/meetings", {
        method: "POST",
        body: { title: f.get("title") },
      });
      await openMeeting(m.id);
    },
    "创建",
  );
}

async function openMeeting(mid) {
  if (state.live || state.startingLive) {
    toast("请先结束录音");
    return;
  }
  state.meeting = mid;
  state.page = "meeting";
  state.tab = "recordings";
  state.selectedRecordingId = null;
  state.recordingTag = "";
  state.transcriptRecording = "";
  await render();
}
async function meeting() {
  const mid = state.meeting;
  if (!mid) return;
  const m = await api(`/api/meetings/${mid}`);
  if (state.meeting !== mid || state.page !== "meeting") return;
  state.currentMeeting = m;
  const rs = m.recordings || [];
  const audio = rs.filter((r) => r.has_audio);
  if (!audio.some((r) => r.id === state.selectedRecordingId))
    state.selectedRecordingId = audio[0]?.id || null;
  const selected = audio.find((r) => r.id === state.selectedRecordingId);
  let html = head(
    "",
    esc(m.title),
    `${fmt(m.created)} · ${rs.length} 条录音`,
    `<div class="controls">${button("返回记录", "go('meetings')")}${button("合并到…", "mergeMeeting()")}${button("删除", "deleteMeeting()", "danger small")}</div>`,
  );
  if (m.error)
    html += `<div class="notice meeting-notice">${esc(m.error)}</div>`;
  if (m.summary_stale && m.summary)
    html +=
      '<div class="notice meeting-notice">录音有更新，纪要待重新整理。</div>';
  html += `<div class="detail-grid"><section><div class="tabs meeting-tabs" role="tablist">${[
    ["recordings", "录音"],
    ["transcript", "逐字稿"],
    ["summary", "纪要"],
    ["chat", "AI 问答"],
    ["tasks", "任务"],
  ]
    .map(
      ([t, n]) =>
        `<button role="tab" aria-selected="${state.tab === t}" class="${state.tab === t ? "active" : ""}" onclick="switchTab('${t}')">${n}${t === "recordings" ? ` (${rs.length})` : ""}</button>`,
    )
    .join("")}</div><div class="card meeting-body" id="meetingBody">`;
  if (state.tab === "recordings") {
    const tags = [...new Set(rs.flatMap((r) => r.tags))].sort();
    html += `<div class="recording-actions"><input type="file" multiple id="meetingFiles" hidden accept="audio/*,video/*" onchange="addRecordingFiles(this.files)"><button class="btn" onclick="$('#meetingFiles').click()" ${state.uploading ? "disabled" : ""}>上传录音</button>${state.live ? button("结束录入", "stopRecording()", "light") : button("实时录入", "startRecording()", "light")}<span id="recordStatus" class="muted small-copy">${state.live ? "正在录入…" : ""}</span></div><div class="recording-filter"><select aria-label="筛选录音标签" onchange="state.recordingTag=this.value;meeting()"><option value="">全部标签</option>${tags.map((t) => `<option value="${esc(t)}" ${t === state.recordingTag ? "selected" : ""}>${esc(t)}</option>`).join("")}</select><span class="muted small-copy">按录音时长计费</span></div><div class="recording-list">${
      rs
        .filter(
          (r) => !state.recordingTag || r.tags.includes(state.recordingTag),
        )
        .map(
          (r) =>
            `<article class="recording-card"><div class="recording-card-head"><div class="row-main"><strong>${esc(r.title)}</strong><div class="row-sub">${r.source_type === "live" ? "实时录入" : "上传文件"} · ${esc(r.status)}${r.duration ? " · " + Math.ceil(r.duration / 60) + " 分钟" : ""}</div></div><button class="btn light small" onclick="editRecording('${r.id}')">名称 / 标签</button></div><div class="recording-tags">${tagChips(r.tags) || '<span class="muted small-copy">暂无标签</span>'}</div>${r.error ? `<p class="notice">${esc(r.error)}</p>` : ""}${state.live?.recording === r.id ? `<div id="liveText" class="live-transcript" style="white-space:pre-wrap">${esc(r.live_text || "等待语音…")}</div>` : r.live_text ? `<details class="live-text-details"><summary>实时录入文字</summary><p>${esc(r.live_text)}</p></details>` : ""}<div class="controls recording-buttons">${r.has_audio ? button("播放", `selectRecording('${r.id}',true)`, "light small") : ""}${r.has_audio && r.transcript_kind !== "final" && r.status !== "处理中" ? button(r.transcript_kind === "live" ? "精确转写" : "转写", `transcribe('${r.id}')`, "small") : ""}${r.status === "处理中" ? '<span class="badge">转写中</span>' : ""}${button("移到…", `moveRecording('${r.id}')`, "light small")}${button("删除", `deleteRecording('${r.id}')`, "danger small")}</div></article>`,
        )
        .join("") ||
      empty(rs.length ? "暂无匹配的录音" : "上传文件或开始实时录入。")
    }</div>`;
  }
  if (state.tab === "summary")
    html += m.summary
      ? `<div class="document-toolbar"><span></span><div class="controls">${button("编辑", "editSummary()", "light small")}${button("版本", "summaryVersions()", "light small")}${button("导出", "exportSummary()", "light small")}</div></div><div class="summary">${renderSummary(m.summary, m.segments)}</div>`
      : `<div class="document-empty">${icon("file", 30)}<h3>${m.summary_state === "queued" ? "正在生成纪要" : "暂无纪要"}</h3>${m.segments.length && m.summary_state !== "queued" ? button("生成纪要", "summarize()", "") : ""}</div>`;
  if (state.tab === "transcript") {
    const segs = m.segments.filter(
      (s) =>
        !state.transcriptRecording ||
        s.recording_id === state.transcriptRecording,
    );
    html += `<div class="field"><select aria-label="选择转写来源" onchange="state.transcriptRecording=this.value;meeting()"><option value="">全部录音</option>${rs.map((r) => `<option value="${r.id}" ${state.transcriptRecording === r.id ? "selected" : ""}>${esc(r.title)}</option>`).join("")}</select></div><div class="field"><input aria-label="搜索转写" placeholder="搜索发言" oninput="filterSegments(this.value)"></div><div class="transcript">${segs.map((s) => `<div class="segment" data-search="${esc((s.speaker + " " + s.text).toLowerCase())}"><div class="segment-meta"><button class="link timestamp" onclick="seek(${s.start_ms},'${s.recording_id || ""}')">${time(s.start_ms)}</button><span>${esc(s.recording_title || "录音")}</span><b>${esc(s.speaker)}</b><button class="link" onclick="editSegment('${s.id}')">校对</button></div><p>${esc(s.text)}</p></div>`).join("") || empty("暂无转写")}</div>`;
  }
  if (state.tab === "tasks")
    html += `<div class="document-toolbar"><strong>任务</strong>${button("添加", "newTask()", "light small")}</div>${m.tasks.length ? m.tasks.map(taskRow).join("") : empty("暂无任务")}`;
  if (state.tab === "chat") html += '<div class="loading-inline">加载中…</div>';
  html += `</div></section><aside class="stack meeting-aside"><div class="card"><h3>录音播放</h3>${audio.length ? `<select aria-label="选择播放录音" onchange="selectRecording(this.value)">${audio.map((r) => `<option value="${r.id}" ${r.id === state.selectedRecordingId ? "selected" : ""}>${esc(r.title)}</option>`).join("")}</select><audio class="audio" id="audio" controls preload="metadata" src="/api/recordings/${selected.id}/audio"></audio>` : '<p class="subtitle">暂无已保存的音频</p>'}</div><div class="card"><h3>会议纪要</h3>${m.summary_state === "queued" ? '<button class="btn full" disabled>生成中…</button>' : button("生成纪要", "summarize()", "full")}<p class="module-note">使用全部录音的转写。</p></div></aside></div>`;
  $("#content").innerHTML = html;
  if (state.tab === "chat") await meetingChat(m);
  if (
    (rs.some((r) => r.status === "处理中") || m.summary_state === "queued") &&
    !state.live &&
    state.tab !== "chat"
  ) {
    clearTimeout(state.meetingTimer);
    state.meetingTimer = setTimeout(() => {
      if (state.page === "meeting" && state.meeting === mid) meeting();
    }, 6000);
  }
}
async function addRecordingFiles(files) {
  const mid = state.meeting;
  await uploadFiles(mid, files);
  if (state.meeting === mid) await meeting();
}
async function selectRecording(id, play = false) {
  state.selectedRecordingId = id;
  const audio = $("#audio");
  if (audio) {
    audio.src = `/api/recordings/${id}/audio`;
    const select = document.querySelector('[aria-label="选择播放录音"]');
    if (select) select.value = id;
    if (play) audio.play().catch(() => {});
  }
}
function editRecording(id) {
  const r = state.currentMeeting.recordings.find((r) => r.id === id);
  modal(
    "编辑录音",
    field("名称", "title", "", "text", r.title) +
      `<div class="field"><label>标签</label><input name="tags" value="${esc(r.tags.join("，"))}" placeholder="多个标签用逗号分隔"></div>`,
    async (f) => {
      await api(`/api/recordings/${id}`, {
        method: "PUT",
        body: { title: f.get("title"), tags: f.get("tags").split(/[,，]/) },
      });
      await meeting();
    },
    "保存",
  );
}
async function targetMeetingModal(title, callback) {
  const choices = (await api("/api/meetings")).filter(
    (m) => m.id !== state.meeting,
  );
  if (!choices.length) return toast("请先创建另一场会议");
  modal(
    title,
    `<div class="field"><label>目标会议</label><select name="target">${meetingOptions(choices)}</select></div>`,
    async (f) => {
      await callback(f.get("target"));
    },
    "确认",
  );
}
async function moveRecording(id) {
  await targetMeetingModal("移动录音", async (target) => {
    await api(`/api/recordings/${id}/move`, {
      method: "POST",
      body: { target_meeting_id: target },
    });
    await meeting();
    toast("已移动");
  });
}
async function mergeMeeting() {
  await targetMeetingModal(
    "合并会议（原会议将移入目标会议）",
    async (target) => {
      await api(`/api/meetings/${state.meeting}/merge`, {
        method: "POST",
        body: { target_meeting_id: target },
      });
      await openMeeting(target);
      toast("已合并，纪要已保留");
    },
  );
}
async function deleteRecording(id) {
  if (!confirm("删除这条录音及对应转写？")) return;
  try {
    await api(`/api/recordings/${id}`, { method: "DELETE" });
    await meeting();
  } catch (e) {
    toast(e.message);
  }
}

async function meetingChat(m) {
  const threads = (await api(`/api/meetings/${state.meeting}/threads`)).filter(
    (t) => t.meeting_id === m.id,
  );
  state.meetingThreads = state.meetingThreads || {};
  let id = state.meetingThreads[m.id];
  if (!threads.some((t) => t.id === id)) id = threads[0]?.id;
  state.meetingThreads[m.id] = id || null;
  const t = id ? await api(`/api/threads/${id}`) : null;
  if (state.meeting !== m.id || state.tab !== "chat") return;
  $("#meetingBody").innerHTML =
    `<div class="document-toolbar"><div><strong>会议问答</strong></div><div class="controls">${threads.length ? `<select class="thread-picker" aria-label="选择会议对话" onchange="selectMeetingThread(this.value)">${threads.map((x) => `<option value="${x.id}" ${x.id === id ? "selected" : ""}>${esc(x.title)}</option>`).join("")}</select>` : ""}${button("新对话", "newMeetingThread()", "light small")}</div></div><div class="chat" id="meetingChatLog">${t?.messages.length ? t.messages.map((x) => `<div class="bubble ${x.role}">${x.role === "assistant" ? renderSummary(x.content, m.segments) : esc(x.content)}</div>`).join("") : `<div class="document-empty compact">${icon("spark", 28)}<h3>暂无对话</h3><p>${m.segments.length ? "输入会议问题。" : "请先转写或实时录入。"}</p></div>`}</div>${(t?.proposals || []).map((p) => `<div class="notice">待确认的纪要修改建议<div class="summary">${esc(p.content)}</div>${button("确认应用", `applyMeetingProposal('${p.id}')`, "small")}</div>`).join("")}<form id="meetingChatForm" class="meeting-chat-form"><textarea name="text" rows="3" maxlength="4000" placeholder="输入会议问题或纪要修改要求" aria-label="会议问题" required ${m.segments.length ? "" : "disabled"}></textarea><div class="controls"><button class="btn" ${m.segments.length ? "" : "disabled"}>发送问题</button><button type="button" class="btn light" onclick="proposeMeeting()" ${m.summary ? "" : "disabled"}>建议修改纪要</button><span class="muted small-copy">按实际 AI 用量结算</span></div></form>`;
  $("#meetingChatForm").onsubmit = sendMeetingChat;
  const box = $("#meetingChatLog");
  box.scrollTop = box.scrollHeight;
}
async function ensureMeetingThread() {
  const mid = state.meeting;
  state.meetingThreads = state.meetingThreads || {};
  if (!state.meetingThreads[mid]) {
    const t = await api(`/api/meetings/${state.meeting}/threads`, {
      method: "POST",
      body: { meeting_id: mid, title: "会议问答" },
    });
    state.meetingThreads[mid] = t.id;
  }
  return state.meetingThreads[mid];
}
async function selectMeetingThread(id) {
  state.meetingThreads[state.meeting] = id;
  await meetingChat(state.currentMeeting);
}
async function newMeetingThread() {
  try {
    const t = await api(`/api/meetings/${state.meeting}/threads`, {
      method: "POST",
      body: {
        meeting_id: state.meeting,
        title:
          "新对话 " +
          new Date().toLocaleTimeString("zh-CN", {
            hour: "2-digit",
            minute: "2-digit",
          }),
      },
    });
    state.meetingThreads[state.meeting] = t.id;
    await meetingChat(state.currentMeeting);
  } catch (e) {
    toast(e.message);
  }
}
async function sendMeetingChat(e) {
  e.preventDefault();
  const btn = e.submitter;
  btn.disabled = true;
  try {
    const id = await ensureMeetingThread();
    await api(`/api/threads/${id}/messages`, {
      method: "POST",
      body: { text: e.target.elements.text.value },
    });
    await meetingChat(state.currentMeeting);
  } catch (err) {
    toast(err.message);
    btn.disabled = false;
  }
}
async function proposeMeeting() {
  const text = $("#meetingChatForm textarea")?.value.trim();
  if (!text) return toast("先输入希望如何修改纪要");
  try {
    const id = await ensureMeetingThread();
    toast("正在生成修改建议…");
    await api(`/api/threads/${id}/proposals/${state.meeting}`, {
      method: "POST",
      body: { text },
    });
    await meetingChat(state.currentMeeting);
  } catch (e) {
    toast(e.message);
  }
}
async function applyMeetingProposal(id) {
  try {
    await api(`/api/proposals/${id}/apply`, { method: "POST" });
    toast("修改已保存到会议纪要");
    await meeting();
  } catch (e) {
    toast(e.message);
  }
}

function filterSegments(value) {
  document
    .querySelectorAll(".segment")
    .forEach(
      (el) =>
        (el.style.display = el.dataset.search.includes(value.toLowerCase())
          ? ""
          : "none"),
    );
}
function renderSummary(content, segments) {
  const safe = esc(content).replace(
    /\[([a-f0-9]{8})\s+(\d+)秒\]/g,
    (all, id) =>
      segments.some((s) => s.id.startsWith(id))
        ? `<a href="#" onclick="showEvidence('${id}');return false">${all}</a>`
        : all,
  );
  let code = false;
  const lines = safe.split("\n").map((line) => {
    if (line.startsWith("```")) {
      code = !code;
      return code ? "<pre><code>" : "</code></pre>";
    }
    if (code) return line + "\n";
    const h = line.match(/^(#{1,4})\s+(.+)$/);
    if (h)
      return `<h${Math.min(h[1].length + 1, 4)}>${h[2]}</h${Math.min(h[1].length + 1, 4)}>`;
    if (!line.trim()) return "";
    return `<p>${line.replace(/^[-*]\s+/, "• ").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")}</p>`;
  });
  return (
    '<div class="markdown-body">' +
    lines.join("") +
    (code ? "</code></pre>" : "") +
    "</div>"
  );
}
async function showEvidence(id) {
  const m = await api(`/api/meetings/${state.meeting}`),
    s = m.segments.find((x) => x.id.startsWith(id));
  if (!s) return toast("原文已更新");
  state.tab = "transcript";
  state.transcriptRecording = s.recording_id || "";
  state.selectedRecordingId = s.recording_id || null;
  await meeting();
  seek(s.start_ms, s.recording_id);
}
function switchTab(t) {
  state.tab = t;
  meeting();
}
async function deleteMeeting() {
  if (!confirm("确定删除会议及其录音、转写和纪要？")) return;
  try {
    await api(`/api/meetings/${state.meeting}`, { method: "DELETE" });
    await go("meetings");
  } catch (e) {
    toast(e.message);
  }
}
async function transcribe(rid) {
  if (!confirm("按这条音频的时长扣除分钟额度，是否转写？")) return;
  try {
    await api(`/api/recordings/${rid}/transcribe`, { method: "POST" });
    await meeting();
    toast("已提交转写");
  } catch (e) {
    toast(e.message);
  }
}
async function summarize() {
  try {
    const m = await api(`/api/meetings/${state.meeting}`);
    if (!m.summary_units) return toast("请先完成转写，且内容不超过处理上限");
    if (!confirm(`按实际 AI 用量结算；失败退还一半预留。继续？`)) return;
    toast("正在生成纪要…");
    await api(`/api/meetings/${state.meeting}/summary`, { method: "POST" });
    state.tab = "summary";
    await meeting();
    toast("纪要已生成");
  } catch (e) {
    toast(e.message);
  }
}
async function editSummary() {
  let m = await api(`/api/meetings/${state.meeting}`);
  modal(
    "编辑会议纪要",
    `<div class="field"><textarea name="text" rows="18" required>${esc(m.summary)}</textarea></div>`,
    async (f) => {
      await api(`/api/meetings/${state.meeting}/summary`, {
        method: "PUT",
        body: { text: f.get("text") },
      });
      await meeting();
    },
    "保存",
  );
}
async function summaryVersions() {
  try {
    let versions = await api(`/api/meetings/${state.meeting}/summary/versions`);
    modal(
      "纪要历史版本",
      versions.length
        ? versions
            .map(
              (v) =>
                `<div class="row"><div class="row-main"><div class="row-title">${fmt(v.created)}</div><div class="summary">${esc(v.content)}</div></div></div>`,
            )
            .join("")
        : empty("没有历史版本"),
      async () => {},
      "关闭",
    );
  } catch (e) {
    toast(e.message);
  }
}
async function editSegment(id) {
  let m = await api(`/api/meetings/${state.meeting}`),
    s = m.segments.find((x) => x.id === id);
  modal(
    "校对发言",
    field("说话人", "speaker", "说话人", "text", s.speaker) +
      `<div class="field"><label>发言内容</label><textarea name="text" rows="5" required>${esc(s.text)}</textarea></div>`,
    async (f) => {
      await api(`/api/segments/${id}`, {
        method: "PUT",
        body: Object.fromEntries(f),
      });
      await meeting();
    },
    "保存",
  );
}
function seek(ms, rid) {
  if (rid && state.selectedRecordingId !== rid) selectRecording(rid);
  const a = $("#audio");
  if (a) {
    const play = () => {
      a.currentTime = ms / 1000;
      a.play().catch(() => {});
    };
    if (a.readyState >= 1) play();
    else a.addEventListener("loadedmetadata", play, { once: true });
  } else toast("暂无对应音频");
}
async function exportSummary() {
  let m = await api(`/api/meetings/${state.meeting}`);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([m.summary], { type: "text/markdown" }),
  );
  a.download = "meeting-summary.md";
  a.click();
  URL.revokeObjectURL(a.href);
}
async function startRecording() {
  if (state.live || state.startingLive) return toast("正在录音");
  state.startingLive = true;
  let media, context;
  const mid = state.meeting;
  try {
    media = await navigator.mediaDevices.getUserMedia({ audio: true });
    context = new AudioContext();
    const source = context.createMediaStreamSource(media);
    const processor = context.createScriptProcessor(4096, 1, 1);
    await context.resume();
    const record = await api(`/api/meetings/${mid}/recordings/live`, {
      method: "POST",
    });
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(
      `${scheme}//${location.host}/api/recordings/${record.id}/live`,
    );
    socket.binaryType = "arraybuffer";
    state.live = {
      socket,
      media,
      context,
      processor,
      source,
      meeting: mid,
      recording: record.id,
    };
    socket.onopen = () => {
      if ($("#recordStatus")) $("#recordStatus").textContent = "正在录入…";
      processor.onaudioprocess = (e) => {
        if (socket.readyState !== WebSocket.OPEN) return;
        let input = e.inputBuffer.getChannelData(0),
          ratio = context.sampleRate / 16000,
          n = Math.floor(input.length / ratio),
          out = new Int16Array(n);
        for (let i = 0; i < n; i++) {
          let a = Math.floor(i * ratio),
            b = Math.min(Math.floor((i + 1) * ratio), input.length),
            sum = 0;
          for (let j = a; j < b; j++) sum += input[j];
          let x = Math.max(-1, Math.min(1, sum / Math.max(1, b - a)));
          out[i] = x < 0 ? x * 32768 : x * 32767;
        }
        socket.send(out.buffer);
      };
      source.connect(processor);
      processor.connect(context.destination);
    };
    socket.onmessage = (e) => {
      let m = JSON.parse(e.data);
      if (m.text && $("#liveText")) {
        $("#liveText").style.display = "block";
        $("#liveText").textContent = m.text;
      }
      if (m.error) toast(m.error);
      if (m.finished) toast("录音已保存");
    };
    socket.onerror = () => toast("实时录音连接失败，请检查额度与服务配置");
    socket.onclose = async () => {
      let live = state.live;
      if (!live || live.socket !== socket) return;
      live.processor.disconnect();
      live.source.disconnect();
      live.media.getTracks().forEach((t) => t.stop());
      await live.context.close();
      state.live = null;
      if (state.page === "meeting" && state.meeting === live.meeting)
        await meeting();
    };
    await meeting();
  } catch (e) {
    if (!state.live) {
      media?.getTracks().forEach((t) => t.stop());
      if (context && context.state !== "closed") await context.close();
    }
    toast(
      e.name === "NotAllowedError"
        ? "请允许使用麦克风"
        : e.message || "无法开始录入",
    );
  } finally {
    state.startingLive = false;
  }
}
async function stopRecording() {
  if (!state.live) return toast("请先开始录音");
  state.live.processor.onaudioprocess = null;
  if (state.live.socket.readyState === WebSocket.CONNECTING)
    state.live.socket.close();
  if (state.live.socket.readyState === WebSocket.OPEN)
    state.live.socket.send("stop");
  toast("正在保存录音…");
}

function taskRow(t) {
  return `<div class="row"><input type="checkbox" style="width:auto" ${t.done ? "checked" : ""} onchange="toggleTask('${t.id}',this.checked)"><div class="row-main"><div class="row-title" style="${t.done ? "text-decoration:line-through;color:#a5abb4" : ""}">${esc(t.title)}</div><div class="row-sub">${esc(t.meeting_title || t.owner || "会议行动项")}</div></div></div>`;
}
async function toggleTask(id, done) {
  try {
    await api(`/api/tasks/${id}`, { method: "PATCH", body: { done } });
    if (state.page === "meeting") await meeting();
    else if (state.page === "home") await home();
    else await meeting();
  } catch (e) {
    toast(e.message);
  }
}
function newTask() {
  modal(
    "添加行动任务",
    field("任务内容", "text", "任务内容"),
    async (f) => {
      await api(`/api/meetings/${state.meeting}/tasks`, {
        method: "POST",
        body: { text: f.get("text") },
      });
      await meeting();
    },
    "添加",
  );
}
const money = (fen) => (fen / 100).toFixed(2).replace(/\.00$/, "");
const periodName = (months) =>
  ({ 1: "月付", 6: "半年付", 12: "年付" })[months] || `${months} 个月`;
const aiCopy = (p) =>
  p.name === "临时支付测试包"
    ? "支付联调额度"
    : p.kind === "subscription"
      ? p.ai_multiplier === 1
        ? "可与 AI 交流会议细节"
        : `AI 用量为轻享的 ${p.ai_multiplier} 倍`
      : p.ai_multiplier === 1
        ? "用于纪要和 AI 问答"
        : `AI 用量为轻量包的 ${p.ai_multiplier} 倍`;
const aiPercent = (n) =>
  n > 0 && n < 1 ? "不足 1%" : `${Math.round(n || 0)}%`;
async function billing() {
  state.billingData = await api("/api/billing");
  renderBilling();
}
function setBillingPeriod(n) {
  state.billingPeriod = n;
  renderBilling();
}
function setBillingKind(kind) {
  state.billingKind = kind;
  renderBilling();
}
function renderBilling() {
  const b = state.billingData,
    months = state.billingPeriod || 1,
    kind = state.billingKind || "subscription",
    split = b.balance_breakdown,
    percent = b.ai_remaining_percent;
  const plans = Object.entries(b.plans).filter(
    ([, p]) =>
      p.kind === kind && (kind !== "subscription" || p.months === months),
  );
  $("#content").innerHTML =
    head(
      "",
      "当前剩余额度",
      "",
      `<div class="controls">${button("购买记录", "go('purchaseHistory')")}${button("使用记录", "go('usageHistory')")}</div>`,
    ) +
    `<div class="balance-grid">${[
      ["subscription", "订阅额度", "优先使用"],
      ["package", "额度包", "永久有效"],
    ]
      .map(
        ([key, label, hint]) =>
          `<div class="balance-card ${key === "subscription" ? "subscription-balance" : ""}"><div class="balance-card-label"><strong>${label}</strong><span class="pill">${hint}</span></div><div class="balance-numbers"><strong>${split[key].minutes}<small>分钟</small></strong></div><div class="ai-meter-label"><span>AI 额度剩余</span><strong>${aiPercent(percent[key])}</strong></div><div class="ai-meter"><i style="width:${percent[key] || 0}%"></i></div></div>`,
      )
      .join(
        "",
      )}</div><div class="billing-type-switch ${kind === "package" ? "show-packages" : ""}" role="tablist" aria-label="购买类型"><span class="switch-thumb"></span><button role="tab" aria-selected="${kind === "subscription"}" onclick="setBillingKind('subscription')">月度订阅</button><button role="tab" aria-selected="${kind === "package"}" onclick="setBillingKind('package')">按量额度包</button></div>${!b.payment_enabled ? '<div class="notice">收款暂不可用。</div>' : b.payment_sandbox ? '<div class="notice">沙箱测试环境。</div>' : ""}<section class="billing-module"><div class="section-head module-heading"><h2>${kind === "subscription" ? "月度订阅" : "按量额度包"}</h2>${kind === "subscription" ? `<div class="period-switch" role="group" aria-label="订阅付款周期">${[1, 6, 12].map((n) => `<button class="${n === months ? "active" : ""}" aria-pressed="${n === months}" onclick="setBillingPeriod(${n})">${periodName(n)}</button>`).join("")}</div>` : '<span class="pill">无有效期限制</span>'}</div><div class="grid plan-grid">${plans.map(([id, p], i) => `<article class="card plan-card ${i === 2 ? "recommended" : ""}"><div class="plan-topline"><span class="pill">${kind === "subscription" ? periodName(months) : "永久有效"}</span>${i === 2 ? '<span class="recommend-label">单位用量更优惠</span>' : ""}</div><h3>${esc(p.name)}</h3><div class="price">¥${money(p.price)} <small>/ ${kind === "subscription" ? (months === 1 ? "月" : months === 6 ? "半年" : "年") : "包"}</small></div><p class="price-equivalent">${kind === "subscription" && months > 1 ? `折合 ¥${(p.price / 100 / months).toFixed(2)} / 月` : "一次性支付"}</p><ul class="plan-benefits"><li>${icon("check", 17)}${kind === "subscription" ? "每月 " : ""}${p.minutes} 分钟录音转写</li><li>${icon("check", 17)}${aiCopy(p)}</li><li>${icon("check", 17)}纪要、问答、任务</li></ul><button class="btn ${i === 2 ? "" : "light"} full" onclick="openCheckout('${id}')">${kind === "subscription" ? "选择订阅" : "购买额度包"}</button></article>`).join("")}</div><p class="module-note">${kind === "subscription" ? "按月发放，余量不结转。续订顺延生效，不自动续费。" : "优先使用订阅额度，耗尽后再扣额度包。"}</p></section>${b.subscriptions.length ? `<section><div class="section-head"><h2>当前订阅</h2></div><div class="card">${b.subscriptions.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.plan_name)}</div><div class="row-sub">${fmt(x.subscription_start)} 至 ${fmt(x.subscription_end)}</div></div><span class="badge">${x.active ? "生效中" : "待生效"}</span></div>`).join("")}</div></section>` : ""}`;
}
async function purchaseHistory() {
  const b = await api("/api/billing");
  $("#content").innerHTML =
    head("", "购买记录", "", button("返回额度", "go('billing')")) +
    `<div class="card">${b.orders.length ? b.orders.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.plan_name)} · ¥${money(x.amount)}</div><div class="row-sub">${fmt(x.created)} · ${esc(x.id)}</div></div><span class="badge">${x.status === "paid" ? "已支付" : x.status === "closed" ? "已关闭" : "待支付"}</span>${x.status === "pending" && b.payment_enabled ? button("刷新", `refreshOrder('${x.id}')`, "light small") + button("继续支付", `retryPay('${x.id}')`, "light small") : ""}</div>`).join("") : empty("暂无购买记录")}</div>`;
}
async function usageHistory() {
  const b = await api("/api/billing");
  $("#content").innerHTML =
    head("", "使用记录", "", button("返回额度", "go('billing')")) +
    `<div class="card">${b.usage.length ? b.usage.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.description)}</div><div class="row-sub">${fmt(x.created)}${x.refunded ? (x.kind === "minutes" ? ` · 已退还 ${x.refunded} 分钟` : " · 已退还一半预留") : ""}</div></div><span>${x.kind === "minutes" ? `−${x.amount} 分钟` : `轻享月度 AI 用量的 ${((x.amount / 160000) * 100).toFixed(1)}%`}</span></div>`).join("") : empty("暂无使用记录")}</div>`;
}
async function openCheckout(plan) {
  state.plan = plan;
  await go("checkout");
}
async function checkout() {
  const b = await api("/api/billing"),
    p = b.plans[state.plan];
  if (!p) return go("billing");
  const sub = p.kind === "subscription",
    starts = b.subscriptions
      .map((x) => x.subscription_end)
      .sort()
      .at(-1);
  $("#content").innerHTML =
    head("", "确认购买", "", button("返回额度", "go('billing')")) +
    `<div class="detail-grid checkout-grid"><div class="card"><span class="pill">${sub ? periodName(p.months) : "按量额度包"}</span><h2>${esc(p.name)}</h2><div class="row"><strong>录音转写</strong><span class="row-main"></span><span>${p.minutes} 分钟${sub ? " / 月" : ""}</span></div><div class="row"><strong>AI 额度</strong><span class="row-main"></span><span>${aiCopy(p)}</span></div><div class="row"><strong>有效期</strong><span class="row-main"></span><span>${sub ? `${p.months} 个自然月，按月发放` : "永久有效"}</span></div><p class="notice checkout-notice">${sub ? (starts ? `预计 ${fmt(starts)} 后生效，实际以付款后记录为准。` : "付款后开始首个周期。") + "当月余量不结转，不自动续费。" : "付款后到账，先扣订阅额度。"}</p></div><aside class="card payment-card"><h3>实付金额</h3><div class="price">¥${money(p.price)}</div><p class="subtitle">支付宝支付</p><button class="btn full" ${b.payment_enabled ? "" : "disabled"} onclick="buy(state.plan)">${b.payment_sandbox ? "沙箱支付" : "前往支付宝"}</button></aside></div>`;
}

async function buy(plan) {
  try {
    const o = await api("/api/orders", { method: "POST", body: { plan } });
    window.location.assign(o.url);
  } catch (e) {
    toast(e.message);
  }
}
setInterval(() => {
  if (state.user && !document.hidden) refreshSidebarQuota();
}, 15000);
window.addEventListener("focus", () => refreshSidebarQuota());
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refreshSidebarQuota();
});
boot();

async function retryPay(id) {
  try {
    const o = await api(`/api/orders/${id}/pay`, { method: "POST" });
    location.assign(o.url);
  } catch (e) {
    toast(e.message);
  }
}

async function refreshOrder(id) {
  try {
    toast("正在向支付宝核实订单状态…");
    const result = await api(`/api/orders/${id}/refresh`, { method: "POST" });
    if (state.page === "purchaseHistory") await purchaseHistory();
    else await billing();
    toast(result.message);
  } catch (e) {
    toast(e.message);
  }
}
