const $ = (s) => document.querySelector(s),
  app = $("#app");
const mobileClient = document.documentElement.dataset.client === "android";
const state = {
  user: null,
  page: "home",
  meeting: null,
  thread: null,
  auth: "login",
  tab: "summary",
  quota: null,
  recordingId: null,
  recordingTab: "transcript",
  chatOpen: false,
  chatDrafts: {},
};
let downloadsOpen = !mobileClient && location.pathname === "/downloads";
let workspaceScrollY = 0;
let quotaPending = null,
  quotaTimer = null;
const appearance = { theme: "system", collapsed: false };
const themeModes = {
  system: { label: "跟随系统", icon: "monitor" },
  light: { label: "浅色", icon: "sun" },
  dark: { label: "深色", icon: "moon" },
};
function storedTheme(value) {
  return Object.keys(themeModes).includes(value) ? value : "system";
}
try {
  appearance.theme = storedTheme(localStorage.getItem("ef_theme"));
  appearance.collapsed =
    localStorage.getItem("ef_sidebar_collapsed") === "true";
} catch {}
const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
function applyTheme() {
  const resolved =
    appearance.theme === "system"
      ? (mobileClient ? window.androidSystemDark ?? systemTheme.matches : systemTheme.matches)
        ? "dark"
        : "light"
      : appearance.theme;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.style.colorScheme = resolved;
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", resolved === "dark" ? "#101620" : "#f5f7fb");
  for (const picker of document.querySelectorAll(".theme-picker")) {
    picker.querySelector("summary").innerHTML = themeIndicator();
    for (const option of picker.querySelectorAll("[data-mode]"))
      option.setAttribute("aria-pressed", String(option.dataset.mode === appearance.theme));
  }
}
function chooseTheme(button) {
  appearance.theme = button.dataset.mode;
  try {
    localStorage.setItem("ef_theme", appearance.theme);
  } catch {}
  applyTheme();
  closeThemePicker(button.closest(".theme-picker"));
}
function closeThemePicker(picker) {
  picker.open = false;
  picker.querySelector("summary").focus();
}
function onSystemThemeChange() {
  if (appearance.theme === "system") applyTheme();
}
if (systemTheme.addEventListener) systemTheme.addEventListener("change", onSystemThemeChange);
else systemTheme.addListener(onSystemThemeChange);
window.addEventListener("storage", (event) => {
  if (event.key !== "ef_theme" && event.key !== null) return;
  appearance.theme = storedTheme(event.newValue);
  applyTheme();
});
document.addEventListener("click", (event) => {
  const picker = document.querySelector(".theme-picker[open]");
  if (picker && !picker.contains(event.target)) picker.open = false;
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const picker = event.target.closest(".theme-picker[open]");
  if (picker) closeThemePicker(picker);
});
applyTheme();
function themeIndicator() {
  const mode = themeModes[document.documentElement.dataset.theme];
  const auto = appearance.theme === "system" ? '<small>跟随系统</small>' : "";
  return `${icon(mode.icon, 16)}<span>${mode.label}</span>${auto}${icon("chevron", 12)}`;
}
function themeControl() {
  const options = Object.entries(themeModes).map(([mode, { label, icon: glyph }]) =>
    `<button type="button" data-mode="${mode}" aria-pressed="${appearance.theme === mode}" onclick="chooseTheme(this)">${icon(glyph, 16)}${label}${icon("check", 15)}</button>`
  ).join("");
  return `<details class="theme-picker" onfocusout="if (event.relatedTarget && !this.contains(event.relatedTarget)) this.open = false"><summary title="外观模式">${themeIndicator()}</summary><div class="theme-options" role="group" aria-label="外观模式">${options}</div></details>`;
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
  if (mobileClient) o.headers["X-EvidenceFlow-Client"] = "android";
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
    const submitButton = el.querySelector('[type="submit"]');
    if (submitButton.disabled) return;
    submitButton.disabled = true;
    try {
      await onSubmit(new FormData(e.target));
      el.remove();
    } catch (err) {
      submitButton.disabled = false;
      toast(err.message);
    }
  };
}
function field(label, name, placeholder = "", type = "text", value = "") {
  return `<div class="field"><label for="field-${name}">${label}</label><input id="field-${name}" name="${name}" type="${type}" placeholder="${placeholder}" value="${esc(value)}" required></div>`;
}
function downloadLink(showPlatforms = false) {
  const platforms = showPlatforms ? "<small>Windows · macOS · Linux · Android</small>" : "";
  return `<a class="download-entry" href="/downloads" title="下载客户端" aria-label="下载客户端" onclick="openDownloads(event)">${icon("download", 20)}<span>下载客户端${platforms}</span></a>`;
}
function installerList(title, packages) {
  return `<section class="installer-section"><div class="section-head"><h2>${title}</h2></div><div class="card installer-list">${packages.map(([platform, name, detail]) =>
    `<div class="row"><div class="row-main"><div class="row-title">${name}</div><div class="row-sub">${detail}</div></div><a class="btn light small" href="/download/${platform}" download aria-label="下载 ${name} 安装包">${icon("download", 16)}下载</a></div>`
  ).join("")}</div></section>`;
}
function updateDownloadsView() {
  if (mobileClient) return;
  const original = $("#content") || $(".auth-box");
  if (!original) return;
  original.hidden = downloadsOpen;
  const panel = $("#downloadsPanel");
  if (downloadsOpen && !panel) {
    const back = state.live || state.startingLive ? "返回会议" : state.user ? "返回" : "返回登录";
    const action = `<button type="button" class="btn light" onclick="closeDownloads()">${back}</button>`;
    original.insertAdjacentHTML("afterend", `<section id="downloadsPanel" class="${state.user ? "content" : "auth-downloads"}" aria-label="下载客户端">
      ${head("", "下载客户端", "", action)}
      ${installerList("桌面端", [["windows", "Windows", "x64 · EXE"], ["macos", "macOS", "Apple 芯片及 Intel · DMG"], ["linux", "Linux", "Debian / Ubuntu · amd64 · DEB"]])}
      ${installerList("移动端", [["android", "Android", "Android 8.0 及以上 · APK"]])}
    </section>`);
    const heading = $("#downloadsPanel h1");
    heading.tabIndex = -1;
    heading.focus({preventScroll: true});
  } else if (!downloadsOpen) {
    panel?.remove();
  }
  const link = $(".sidebar-usage .download-entry");
  if (link) {
    if (downloadsOpen) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const selected = $("#primaryNav [aria-current], #primaryNav [data-underlying-page]");
  if (selected) {
    selected.classList.toggle("active", !downloadsOpen);
    selected.toggleAttribute("data-underlying-page", downloadsOpen);
    if (downloadsOpen) selected.removeAttribute("aria-current");
    else selected.setAttribute("aria-current", "page");
  }
  const crumb = $(".crumb b");
  if (crumb) {
    if (downloadsOpen) {
      crumb.dataset.workspaceTitle ??= crumb.textContent;
      crumb.textContent = "下载客户端";
    } else if (crumb.hasAttribute("data-workspace-title")) {
      crumb.textContent = crumb.dataset.workspaceTitle;
      delete crumb.dataset.workspaceTitle;
    }
  }
}
function downloadContext() {
  const {page, meeting, recordingId, tab, recordingTab, friendUid} = state;
  return {page, meeting, recordingId, tab, recordingTab, friendUid, owner: state.user?.id || null};
}
function openDownloads(event) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
  event.preventDefault();
  if (downloadsOpen) return;
  history.replaceState({downloadContext: downloadContext()}, "");
  history.pushState({fromWorkspace: true}, "", "/downloads");
  workspaceScrollY = window.scrollY;
  downloadsOpen = true;
  updateDownloadsView();
  window.scrollTo(0, 0);
}
function closeDownloads() {
  if (history.state?.fromWorkspace) return history.back();
  history.replaceState(null, "", "/");
  downloadsOpen = false;
  updateDownloadsView();
  if ($("#content")?.hasAttribute("data-deferred")) render();
  document.querySelector(".download-entry")?.focus({preventScroll: true});
}
window.addEventListener("popstate", (event) => {
  if (mobileClient || (!downloadsOpen && location.pathname !== "/downloads")) return;
  downloadsOpen = location.pathname === "/downloads";
  updateDownloadsView();
  if (downloadsOpen) {
    workspaceScrollY = window.scrollY;
    window.scrollTo(0, 0);
    return;
  }
  window.scrollTo(0, workspaceScrollY);
  document.querySelector(".download-entry")?.focus({preventScroll: true});
  const previous = event.state?.downloadContext;
  if (!state.user || state.live || state.startingLive) return;
  if (previous?.owner === state.user.id) {
    const current = downloadContext();
    if ($("#content")?.hasAttribute("data-deferred") || Object.keys(current).some(key => current[key] !== previous[key])) {
      const {owner, ...context} = previous;
      Object.assign(state, context);
      if (state.page === "friendShare") boot();
      else render();
    }
  } else {
    state.page = state.user.show_plans ? "billing" : "home";
    boot();
  }
});
function showAuth() {
  app.innerHTML = mobileClient ? mobileAuth() : `<div class="auth-page"><div class="auth-art"><div class="brand"><span class="mark"><img src="/static/logo.svg" width="27" height="27" alt=""></span> EvidenceFlow</div><div class="auth-hero"><h1>会议录音助手</h1><p>录音、转写、纪要。</p></div><small>© EvidenceFlow</small></div><div class="auth-form"><div class="auth-appearance">${themeControl()}</div><div class="auth-box"><h2>${state.auth === "login" ? "登录" : "注册"}</h2><p>${state.auth === "login" ? "" : "填写邮箱和密码。"}</p><form id="authForm">${state.auth === "register" ? field("昵称", "name", "昵称") : ""}${field("邮箱", "email", "you@example.com", "email")}${field("密码", "password", "至少 8 位", "password")}<button class="btn full">${state.auth === "login" ? "登录" : "注册账号"}</button></form><p style="margin-top:20px;text-align:center">${state.auth === "login" ? "还没有账号？" : "已有账号？"} <button class="link" onclick="switchAuth()">${state.auth === "login" ? "创建账号" : "登录"}</button></p>${downloadLink(true)}</div></div></div>`;
  updateDownloadsView();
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
  if (location.hash.startsWith("#share=")) {try{return await openShared(decodeURIComponent(location.hash.slice(7)))}catch(e){app.innerHTML=`<main class="shared-view"><h1>分享不可用</h1><p>${esc(e.message)}</p><button class="btn" onclick="location.assign(location.pathname)">返回</button></main>`;return;}}
  try {
    const user = await api("/api/me");
    if (state.user?.id !== user.id) {
      state.quota = state.billingData = state.billingKind = null;
      state.billingPeriod = 1;
      state.friendUid = state.shared = null;
      state.page = user.show_plans ? "billing" : "home";
    }
    state.user = user;
    if (mobileClient) mobileRestoreOrder();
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
    const peer = params.get("friend"), message = params.get("message");
    if (/^(?:[0-9]{8}|[a-f0-9]{32})$/.test(peer || "")) {
      state.friendUid = peer;
      if (/^[1-9]\d*$/.test(message || "")) return await openFriendShare(Number(message));
      state.page = "friends";
    }
    const mid=params.get("meeting"),rid=params.get("recording");
    if(/^[a-f0-9]{32}$/.test(mid||"")) {state.meeting=mid;state.page="meeting";state.tab="summary";if(/^[a-f0-9]{32}$/.test(rid||"")){state.recordingId=rid;state.page="recording";}}
    if (downloadsOpen) {
      shell();
      $("#content").setAttribute("data-deferred", "");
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
    settings: '<path d="m10 3-.6 2.2-2 .9L5.3 5.5l-2 3.4L5 10.4v2.8l-1.7 1.6 2 3.4 2.1-.6 2 .9.6 2.2h4l.6-2.2 2-.9 2.1.6 2-3.4-1.7-1.6v-2.8l1.7-1.5-2-3.4-2.1.6-2-.9L14 3z"/><circle cx="12" cy="12" r="3"/>',
    home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    history: '<path d="M3 11a9 9 0 1 1 3 7M3 4v7h7"/><path d="M12 7v5l3 2"/>',
    friends: '<circle cx="9" cy="8" r="3.5"/><path d="M2 21v-2a7 7 0 0 1 14 0v2m-1-16a3.5 3.5 0 0 1 0 7m3 3a6 6 0 0 1 4 6"/>',
    wallet:
      '<rect x="3" y="5" width="18" height="15" rx="3"/><path d="M3 8V5a2 2 0 0 1 2-2h12v2M16 11h5v5h-5z"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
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
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
    monitor: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M12 17v3m-4 0h8"/>',
    panel:
      '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    workspace:
      '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 21V9h6v12M7 6h1m8 0h1"/>',
    headphones:
      '<path d="M3 14v-3a9 9 0 0 1 18 0v3"/><rect x="3" y="12" width="4" height="9" rx="2"/><rect x="17" y="12" width="4" height="9" rx="2"/>',
  };
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.file}</svg>`;
}
function scoped(url) { return url; }
function sidebarQuota() {
  if (state.user?.developer) return `<button id="sidebarQuota" class="sidebar-quota" onclick="go('billing')" title="开发者 · 无限额度">${icon("spark",25)}<span class="quota-details"><strong>开发者</strong><span>∞ minutes · ∞ credits</span></span></button>`;
  const q = state.quota;
  const mp = q?.bucket_percent.subscription.minutes || 0, ap = q?.bucket_percent.subscription.tokens || 0;
  const track = (v, label) =>
    `<span class="quota-track" role="progressbar" aria-label="${label}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${v}"><i style="width:${v}%"></i></span>`;
  const ring = q?.has_subscription
    ? `<svg width="36" height="36" viewBox="0 0 36 36"><circle class="quota-ring-track" cx="18" cy="18" r="14"/><circle class="quota-ring-minutes" cx="18" cy="18" r="14" pathLength="100" stroke-dasharray="100" stroke-dashoffset="${100 - mp}"/><circle class="quota-ring-track" cx="18" cy="18" r="8"/><circle class="quota-ring-ai" cx="18" cy="18" r="8" pathLength="100" stroke-dasharray="100" stroke-dashoffset="${100 - ap}"/></svg>`
    : icon("wallet", 25);
  function group(kind, title) {
    const minutes = q ? formatMinutes(q.balance_breakdown[kind].minutes) : "—";
    const credits = q ? formatCredits(q.points[kind]) : "—";
    const bars = kind === "subscription" && q?.has_subscription;
    return `<span class="sidebar-bucket"><span class="quota-title">${title}</span>
      <span class="quota-resource"><span class="quota-resource-label"><span>转写</span><strong>${minutes}<small> minutes</small></strong></span>${bars ? track(mp,"订阅转写余额") : ""}</span>
      <span class="quota-resource"><span class="quota-resource-label"><span>AI</span><strong>${credits}<small> credits</small></strong></span>${bars ? track(ap,"订阅积分余额") : ""}</span></span>`;
  }
  const description = q ? ["subscription","package"].map((k,i)=>
    `${i ? "按量额度包" : "本期订阅"} ${formatMinutes(q.balance_breakdown[k].minutes)} minutes · ${formatCredits(q.points[k])} credits`).join(" / ") : "查看剩余额度";
  return `<button id="sidebarQuota" class="sidebar-quota" onclick="go('billing')" title="${description}" aria-label="${description}">
    <span class="quota-rings ${q?.has_subscription ? "" : "quota-absolute"}" aria-hidden="true">${ring}</span>
    <span class="quota-details">${group("subscription","本期订阅")}${group("package","按量额度包")}</span></button>`;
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
  pending.promise = api(scoped("/api/quota"))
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
  if (mobileClient) return mobileShell();
  const selected = state.page === "friendShare" ? "friends" : ["meeting", "recording"].includes(state.page) ? "meetings" : ["checkout", "purchaseHistory", "usageHistory"].includes(state.page) ? "billing" : state.page;
  app.innerHTML = `<div class="shell ${appearance.collapsed ? "sidebar-collapsed" : ""}"><aside class="sidebar"><div class="sidebar-heading"><button class="brand brand-button" onclick="go('home')"><span class="mark"><img src="/static/logo.svg" width="27" height="27" alt=""></span><span class="brand-text">EvidenceFlow</span></button><button id="sidebarToggle" class="collapse-toggle" aria-controls="primaryNav" aria-expanded="${!appearance.collapsed}" aria-label="${appearance.collapsed ? "展开侧栏" : "收起侧栏"}" title="${appearance.collapsed ? "展开侧栏" : "收起侧栏"}" onclick="toggleSidebar()"><span class="collapse-label">收起侧栏</span>${icon("panel", 18)}</button></div><nav class="nav" id="primaryNav" aria-label="主导航">${[
    ["home", "home", "开始会议"],
    ["meetings", "history", "会议记录"],
    ["friends", "friends", "好友"],
    ["billing", "wallet", "套餐与额度"],
    ...(state.user.developer ? [["admin", "workspace", "用户管理"]] : []),
  ]
    .map(
      ([p, i, n]) =>
        `<button class="${selected === p ? "active" : ""}" aria-label="${n}" title="${n}" ${selected === p ? 'aria-current="page"' : ""} onclick="go('${p}')">${icon(i, 20)}<span>${n}</span></button>`,
    )
    .join(
      "",
    )}</nav><div class="sidebar-usage">${downloadLink()}${sidebarQuota()}</div></aside><main class="main"><header class="topbar"><div class="crumb"><b>${{ home: "开始会议", friends: "好友", friendShare: "好友分享", meetings: "会议记录", meeting: "会议详情", recording: "录音详情", admin: "用户管理", billing: "套餐与额度", checkout: "确认购买", purchaseHistory: "购买记录", usageHistory: "使用记录" }[state.page] || ""}</b></div><div class="header-actions">${themeControl()}<button class="user account-button" aria-label="我的账号" onclick="accountMenu()">${profileAvatar(state.user)}<span class="account-name">${esc(state.user.name)}</span></button></div></header><div class="content" id="content"></div></main></div>`;
  updateDownloadsView();
  refreshSidebarQuota();
}

async function render() {
  window.scrollTo(0, 0);
  if (!state.user) return showAuth();
  shell();
  try {
    if (state.page === "home") await home();
    if (state.page === "meetings") await meetings();
    if (state.page === "friends") await friendsPage();
    if (state.page === "friendShare") await renderShared();
    if (state.page === "admin") await adminUsers();
    if (state.page === "recording") await recordingDetail();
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
  state.shared = null;
  state.page = p;
  state.meeting = null;
  if (downloadsOpen) {
    downloadsOpen = false;
    history.pushState({downloadContext: downloadContext()}, "", "/");
  } else {
    history.replaceState(null, "", location.pathname);
  }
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
  return `<div class="meeting-item-wrap"><button class="meeting-item" onclick="openMeeting('${m.id}')"><span class="meeting-symbol">${icon("file")}</span><span class="row-main"><span class="row-title">${esc(m.title)}</span><span class="row-sub">${fmt(m.created)} · ${m.recording_count || 0} 条录音${m.duration ? " · " + Math.ceil(m.duration / 60) + " 分钟" : ""}</span></span>${icon("chevron", 17)}</button>${m.tags?.length ? `<div class="meeting-row-tags">${tagChips(m.tags)}</div>` : ""}</div>`;
}
async function home() {
  const ms = await api(scoped("/api/meetings"));
  if (state.page !== "home") return;
  if (mobileClient) return mobileHome(ms);
  $("#content").innerHTML =
    `<section class="home-heading"><h1>会议录音</h1><button class="btn light" onclick="enterShare()">打开分享</button></section><div class="start-grid"><section class="start-card upload-start" id="homeDrop"><div class="start-icon">${icon("upload", 28)}</div><h2>上传录音</h2><p>多条录音，存入同一会议。</p><input hidden multiple type="file" id="homeAudio" accept="audio/*,video/*" onchange="uploadFromHome(this.files)"><button class="btn" id="homeUploadButton" onclick="$('#homeAudio').click()">选择文件</button><small>每条不超过 100 MB、2 小时</small></section><section class="start-card live-start"><div class="start-icon">${icon("mic", 28)}</div><h2>实时录入</h2><p>边录音边转写。</p><button class="btn" onclick="newLiveMeeting()">开始录入</button><small>需麦克风权限，并取得参会者同意</small></section></div><section><div class="section-head"><h2>最近会议</h2><button class="btn light small" onclick="go('meetings')">全部记录</button></div><div class="card meeting-list">${ms.length ? ms.slice(0, 5).map(meetingRow).join("") : empty("暂无会议")}</div></section>`;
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
  const ms = await api(scoped("/api/meetings"));
  modal(
    "上传录音",
    `<div class="field"><label>保存到</label><select name="meeting">${meetingOptions(ms, true)}</select></div>${field("新会议名称", "title", "会议名称", "text", items[0].name.replace(/\.[^.]+$/, "").slice(0, 200))}<p class="subtitle">已选择 ${items.length} 个文件</p>`,
    async (f) => {
      let mid = f.get("meeting");
      if (!mid)
        mid = (
          await api("/api/meetings", {
            method: "POST",
            body: {
              title: f.get("title"),
            },
          })
        ).id;
      await uploadFiles(mid, items);
      await openMeeting(mid,"recordings");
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
  const ms = await api(scoped("/api/meetings"));
  modal(
    "实时录入",
    `<div class="field"><label>保存到</label><select name="meeting">${meetingOptions(ms, true)}</select></div>${field("新会议名称", "title", "会议名称", "text", new Date().toLocaleDateString("zh-CN") + " 会议")}<p class="subtitle">实时录入按分钟扣费，精确转写另计。</p>`,
    async (f) => {
      let mid = f.get("meeting");
      if (!mid)
        mid = (
          await api("/api/meetings", {
            method: "POST",
            body: {
              title: f.get("title"),
            },
          })
        ).id;
      await openMeeting(mid,"recordings");
      await startRecording();
    },
    "开始录入",
  );
}
async function meetings() {
  state.historyMeetings = await api(scoped("/api/meetings"));
  if (state.page !== "meetings") return;
  const tags = [
    ...new Set(state.historyMeetings.flatMap((m) => m.tags || [])),
  ].sort();
  $("#content").innerHTML =
    (mobileClient ? mobileLibraryHeading() : head("", "会议记录", "", `<div class="controls">${button("打开分享","enterShare()")}${button("新建会议","newMeeting()","")}</div>`)) +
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

function goRecords() {
  return go("meetings");
}
async function openMeeting(mid, tab="summary") {
  if (state.live || state.startingLive) {
    toast("请先结束录音");
    return;
  }
  state.meeting = mid;
  history.replaceState(null,"", "?meeting="+mid);
  state.page = "meeting";
  state.tab = tab;
  state.chatOpen=false;
  state.recordingTag = "";
  await render();
}
function recordingCard(r) {
  const pending = r.has_audio && r.transcript_kind !== "final" && r.status !== "处理中";
  const actions = [
    pending ? button(r.transcript_kind === "live" ? "精确转写" : "转写", `transcribe('${r.id}')`, "small") : "",
    button("名称 / 标签", `editRecording('${r.id}')`, "light small"),
    button("移到…", `moveRecording('${r.id}')`, "light small"),
    button("分享给好友", `shareToFriend('recording','${r.id}')`, "light small"),
    button("复制到…", `copyRecording('${r.id}')`, "light small"),
    button("删除", `deleteRecording('${r.id}')`, "danger small"),
  ];
  return `<article class="recording-card">
    <div class="record-title-line"><button class="link recording-title" onclick="openRecording('${r.id}')">${esc(r.title || r.id.slice(0,8))}</button>${tagChips(r.tags)}</div>
    <div class="row-sub">${r.source_type === "live" ? "实时录入" : "上传文件"} · ${esc(r.status)}${r.duration ? " · " + time(r.duration*1000) : ""}</div>
    ${r.error ? `<p class="notice">${esc(r.error)}</p>` : ""}
    ${mobileClient ? mobileMenu("录音操作",actions.join("")) : `<div class="controls recording-buttons">${actions.join("")}</div>`}</article>`;
}

function exportLinks(base, query="") {
  return [["docx","导出 Word"],["md","导出 MD"]].map(([format,label]) =>
    `<a class="btn light small" href="${base}/${format}${query}" download>${label}</a>`).join("");
}

function tabs(options, active, handler) {
  return `<div class="tabs meeting-tabs" role="tablist">${options.map(([key,label]) =>
    `<button role="tab" aria-selected="${active===key}" class="${active===key?'active':''}" onclick="${handler}('${key}')">${esc(label)}</button>`).join("")}</div>`;
}

async function meeting() {
  const mid = state.meeting;
  if (!mid) return;
  const m = await api(`/api/meetings/${mid}`);
  if (state.meeting !== mid || state.page !== "meeting") return;
  state.currentMeeting = m;
  const records = m.recordings;
  const actions = button("返回记录","goRecords()")+button("分享码","shareMeeting()")+button("分享给好友",`shareToFriend('meeting','${mid}')`)+button("合并到…","mergeMeeting()")+button("删除","deleteMeeting()","danger");
  let body;
  if (state.tab==="recordings") {
    const tags = [...new Set(records.flatMap(r=>r.tags))].sort();
    const cards = records.filter(r=>!state.recordingTag || r.tags.includes(state.recordingTag)).map(recordingCard);
    body = `<div class="recording-actions"><input type="file" multiple id="meetingFiles" hidden accept="audio/*,video/*" onchange="addRecordingFiles(this.files)">
      ${button("上传录音","$('#meetingFiles').click()","")}${state.live?button("结束录入","stopRecording()"):button("实时录入","startRecording()")}
      <span id="recordStatus" role="status">${state.live?"正在录入…":""}</span></div>
      ${tags.length?`<div class="recording-filter"><select aria-label="筛选录音标签" onchange="state.recordingTag=this.value;meeting()"><option value="">全部标签</option>${tags.map(t=>`<option value="${esc(t)}" ${state.recordingTag===t?'selected':''}>${esc(t)}</option>`).join("")}</select></div>`:""}
      <div class="recording-list">${cards.join("")||empty(records.length?"暂无匹配的录音":"暂无录音")}</div>`;
  } else {
    const generating = m.summary_state==="queued";
    const generate = m.segments.length && !generating ? button(m.summary?"重新生成":"生成纪要","summarize()","small") : "";
    body = `<div class="document-toolbar"><div class="controls">${generate}${m.summary?button("编辑","editSummary()","light small")+exportLinks(`/api/meetings/${mid}/summary/export`):""}</div></div>
      ${m.summary?`<div class="summary">${renderSummary(m.summary,m.segments)}</div>`:empty(generating?"正在生成纪要":"暂无会议纪要")}`;
    if (!m.segments.length && !m.summary) body+=button("查看录音列表","switchTab('recordings')","light small");
  }
  const notice=m.error || (m.summary && m.summary_stale && state.tab==="summary" ? "逐字稿已更新，可重新生成会议纪要。" : "");
  $("#content").innerHTML = head("",esc(m.title),`${fmt(m.created)} · ${records.length} 条录音`,mobileClient ? mobileMenu("会议操作",actions) : `<div class="controls">${actions}</div>`)+
    (notice?`<p class="notice">${esc(notice)}</p>`:"")+tabs([["summary","会议纪要"],["recordings",`录音列表 (${records.length})`]],state.tab,"switchTab")+
    `<section class="card meeting-body">${body}</section>${chatDrawer()}`;
  if(state.chatOpen) await meetingChat(m);
  clearTimeout(state.meetingTimer);
  if ((records.some(r=>r.status==="处理中") || m.summary_state==="queued") && !state.live) {
    state.meetingTimer=setTimeout(()=>{if(state.page==="meeting" && state.meeting===mid) meeting()},6000);
  }
}

async function addRecordingFiles(files) {
  const mid = state.meeting;
  await uploadFiles(mid, files);
  if (state.meeting === mid) await meeting();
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
      await refreshMeetingView();
    },
    "保存",
  );
}
async function targetMeetingModal(title, callback) {
  const choices = (await api(scoped("/api/meetings"))).filter(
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
async function copyRecording(id) {
  await targetMeetingModal("复制录音", async target => {
    await api(`/api/recordings/${id}/copy`,{method:"POST",body:{target_meeting_id:target}});
    toast("已复制到目标会议");
  });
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
  if (state.meeting !== m.id || !$("#chatBody")) return;
  $("#chatBody").innerHTML =
    `<div class="document-toolbar"><div><strong>当前会议</strong></div><div class="controls">${threads.length ? `<select class="thread-picker" aria-label="选择会议对话" onchange="selectMeetingThread(this.value)">${threads.map((x) => `<option value="${x.id}" ${x.id === id ? "selected" : ""}>${esc(x.title)}</option>`).join("")}</select>` : ""}${button("新对话", "newMeetingThread()", "light small")}</div></div><div class="chat" id="meetingChatLog">${t?.messages.length ? t.messages.map((x) => `<div class="bubble ${x.role}">${x.role === "assistant" ? renderSummary(x.content, m.segments) : esc(x.content)}</div>`).join("") : `<div class="document-empty compact">${icon("spark", 28)}<h3>暂无对话</h3><p>${m.segments.length ? "输入会议问题。" : "请先转写或实时录入。"}</p></div>`}</div>${(t?.proposals || []).map((p) => `<div class="notice">待确认的纪要修改建议<div class="summary">${esc(p.content)}</div>${button("确认应用", `applyMeetingProposal('${p.id}')`, "small")}</div>`).join("")}<form id="meetingChatForm" class="meeting-chat-form"><textarea name="text" oninput="state.chatDrafts[state.meeting]=this.value" rows="3" maxlength="4000" placeholder="输入会议问题或纪要修改要求" aria-label="会议问题" required ${m.segments.length ? "" : "disabled"}></textarea><div class="controls"><button class="btn" ${m.segments.length ? "" : "disabled"}>发送问题</button><button type="button" class="btn light" onclick="proposeMeeting()" ${m.summary ? "" : "disabled"}>建议修改纪要</button><span class="muted small-copy">按实际 AI 用量结算</span></div></form>`;
  $("#meetingChatForm textarea").value=state.chatDrafts[m.id] || "";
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
  if (state.chatBusy) return;
  btn.disabled = true;
  state.chatBusy = true;
  try {
    const id = await ensureMeetingThread();
    await api(`/api/threads/${id}/messages`, {
      method: "POST",
      body: { text: e.target.elements.text.value },
    });
    state.chatDrafts[state.meeting]="";
    await meetingChat(state.currentMeeting);
  } catch (err) {
    toast(err.message);
    btn.disabled = false;
  } finally { state.chatBusy=false; }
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
    await refreshMeetingView();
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
  showSelectionCount();
}
function renderSummary(content, segments) {
  const safe = esc(content).replace(
    /\[([a-f0-9]{8})[^\]\n]{0,120}\]/g,
    (all, id) => {
      const matches=segments.filter((s)=>s.id.startsWith(id));
      if(matches.length!==1)return all;
      const segment=matches[0], seconds=Math.floor(segment.start_ms/1000);
      const label=segment.recording_title?.trim() || id;
      return `<a href="#" onclick="showEvidence('${id}');return false">[${esc(label)} ${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}]</a>`;
    },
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
  if(state.shared) {const seg=state.sharedMeeting.segments.find(x=>x.id.startsWith(id));if(seg)await sharedSeek(seg.start_ms,seg.recording_id,seg.id);return;}
  const m = await api(`/api/meetings/${state.meeting}`),
    s = m.segments.find((x) => x.id.startsWith(id));
  if (!s) return toast("原文已更新");
  if (s.recording_id) { state.recordingTab="transcript"; await openRecording(s.recording_id, false); }
  else return toast("未找到对应录音");
  $("#seg-"+s.id)?.scrollIntoView({block:"center"});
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
    await goRecords();
  } catch (e) {
    toast(e.message);
  }
}
async function transcribe(rid) {
  if (!confirm("按这条音频的时长扣除分钟额度，是否转写？")) return;
  try {
    await api(`/api/recordings/${rid}/transcribe`, { method: "POST" });
    await refreshMeetingView();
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
      await refreshMeetingView();
    },
    "保存",
  );
}
function seek(ms) {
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
    if (mobileClient) mobileKeepScreen();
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
      if (mobileClient) mobileReleaseScreen();
      if (state.meeting === live.meeting) await refreshMeetingView();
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

const money = (fen) => (fen / 100).toFixed(2).replace(/\.00$/, "");
const periodName = (months) =>
  ({ 1: "月付", 6: "半年付", 12: "年付" })[months] || `${months} 个月`;
const aiPercent = (n) =>
  n > 0 && n < 1 ? "不足 1%" : `${Math.round(n || 0)}%`;
const tierRank = {
  lite: 1,
  standard: 2,
  pro: 3,
};
const currentSubscription = (b) => b.periods.find((p) => p.active);
function formatMinutes(value) {
  return value.toLocaleString("zh-CN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}
function formatCredits(value) {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}
function points(tokens) {
  return formatCredits(tokens / (state.billingData?.tokens_per_point || 1000));
}
async function billing() {
  const owner = state.user;
  const data = await api("/api/billing");
  if (state.page !== "billing" || state.user !== owner) return;
  if (downloadsOpen) {
    $("#content").setAttribute("data-deferred", "");
    return;
  }
  state.billingData = data;
  renderBilling();
  if (owner.show_plans) {
    // Keep the catalog usable if recording this first visit has to be retried.
    try {
      await api("/api/me/billing-welcome", { method: "POST" });
      owner.show_plans = false;
    } catch {}
  }
}
function setBillingPeriod(n) {
  state.billingPeriod = n;
  renderCatalog();
}
function setBillingKind(kind) {
  state.billingKind = kind;
  renderCatalog();
}
function balancePanel(b, kind) {
  const sub = kind === "subscription", active = currentSubscription(b);
  const balance = b.balance_breakdown[kind], pct = b.ai_remaining_percent.subscription;
  return `<section class="card balance-card ${sub ? "subscription-balance" : ""}">
    <div class="balance-card-label"><strong>${sub ? "本期订阅" : "按量额度包"}</strong><span class="pill">${sub ? "优先使用" : "永久有效 · 可叠加"}</span></div>
    <div class="absolute-balances"><div><strong>${formatMinutes(balance.minutes)}</strong><span>分钟</span></div><div><strong>${formatCredits(b.points[kind])}</strong><span>AI 积分</span></div></div>
    ${sub ? `<div class="ai-meter-label"><span>${active ? `本期至 ${fmt(active.ends)}` : "暂无有效订阅"}</span>${active ? `<span>AI 剩余 ${aiPercent(pct)}</span>` : ""}</div>${active ? `<div class="ai-meter"><i style="width:${pct}%"></i></div>` : ""}` : ""}</section>`;
}
function refillPanel(card) {
  const hint = !card.count ? "每张可补满一次本期订阅额度。" : !card.period_id ? "订阅生效后可使用。" : card.can_use ? "补满本期转写和 AI 积分，到期日不变。" : "本期额度已满。";
  return `<section class="card refill-panel"><div><strong>额度充值卡 · ${card.count} 张</strong><p class="row-sub">${hint}</p></div>
    <button class="btn light small" ${card.can_use ? "" : "disabled"} onclick="useRefill()">使用一张</button></section>`;
}
function useRefill() {
  const card = state.billingData.refill_cards;
  if (!card.can_use) return;
  modal("使用一张充值卡", `<p>本期余额将恢复到 ${formatMinutes(card.minutes)} 分钟和 ${formatCredits(card.points)} AI 积分，到期日仍为 ${fmt(card.ends)}。</p>`, async () => {
    try {
      await api(`/api/me/refill-cards/${card.next_id}/redeem`,{method:"POST",body:{period_id:card.period_id,revision:card.revision}});
      toast("本期额度已补满");
    } finally {
      if (state.page === "billing") await billing();
      await refreshSidebarQuota();
    }
  }, "确认使用");
}
function providerAmounts(row) {
  const amounts = row.amounts.map(({value, unit}) => {
    const display = unit === "分钟" ? formatMinutes(Number(value)) : value;
    return `<strong>${esc(display)} <small>${esc(unit)}</small></strong>`;
  }).join("");
  return `<div class="provider-amount">${amounts}</div>${row.note ? `<p class="provider-note">${esc(row.note)}</p>` : ""}`;
}
function providerCards(rows) {
  const speech = rows.filter(row => row.key === "stream" || row.key === "file");
  return rows.map(row => {
    if (row.key === "file") return "";
    if (row.key === "stream") {
      const resources = speech.map(part => `<div><h4>${esc(part.label)}</h4>${providerAmounts(part)}
        <p>${esc(part.scope)}</p></div>`).join("");
      return `<article class="card provider-card"><h3>转写资源包</h3><div class="speech-resources">${resources}</div></article>`;
    }
    return `<article class="card provider-card"><h3>${esc(row.label)}</h3><p>${esc(row.model)}</p>
      ${providerAmounts(row)}<p class="provider-scope">${esc(row.scope)}</p></article>`;
  }).join("");
}
function userQuotaTable(report) {
  const rows = [
    ["sold_package", "累计购买额度包"], ["sold_subscription", "累计购买订阅"],
    ["available_package", "额度包剩余"], ["available_subscription", "本期订阅剩余"],
    ["scheduled_subscription", "订阅待生效"],
  ].map(([key, label]) => {
    const bucket = report.buckets[key], amount = Number(bucket.ai_cny);
    const cost = bucket.ai_cny == null ? "—" : amount > 0 && amount < 0.01 ? "&lt;0.01" :
      amount.toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
    return `<tr><th scope="row">${label}</th><td>${formatMinutes(bucket.minutes)}</td><td>${cost}</td></tr>`;
  }).join("");
  const rate = report.cny_per_point ? `按高峰输出价估算，1 积分 ≈ ${esc(report.cny_per_point)} CNY。` : "当前模型暂无估算单价。";
  return `<section class="card sold-quota"><h3>用户额度</h3>
    <table><thead><tr><th scope="col">额度来源</th><th scope="col">转写（分钟）</th><th scope="col">问答与纪要<br>（估算 CNY）</th></tr></thead><tbody>${rows}</tbody></table>
    <p>两种转写共用分钟。累计购买仅计实付订单，剩余和待生效额度含赠送。</p>
    <p>${rate}${report.unresolved_orders ? ` 有 ${esc(report.unresolved_orders)} 笔历史订单缺少套餐信息，未计入累计购买。` : ""}</p></section>`;
}
async function loadProviderBalances(panel) {
  const refresh = panel.querySelector("button"), status = panel.querySelector("[role=status]");
  const rows = panel.querySelector(".provider-rows");
  refresh.disabled = true;
  status.textContent = "正在查询…";
  try {
    const data = await api("/api/admin/provider-balances");
    if (!panel.isConnected) return;
    rows.innerHTML = providerCards(data.rows);
    panel.querySelector(".user-quota-report").innerHTML = userQuotaTable(data.user_quota);
    status.textContent = "查询于 " + new Date(data.checked_at).toLocaleTimeString("zh-CN");
  } catch (e) {
    status.textContent = "查询失败，可点击刷新重试";
  } finally {
    refresh.disabled = false;
  }
}
function renderBilling() {
  if (state.page !== "billing") return;
  const target = mobileClient ? mobileSettings() : $("#content");
  if (state.billingData.unlimited) {
    target.innerHTML = head("","当前剩余额度","",button("使用记录","go('usageHistory')")) +
      `<section class="card"><h2>开发者</h2><div class="absolute-balances"><div><strong>∞</strong><span>转写分钟</span></div><div><strong>∞</strong><span>AI 积分</span></div></div></section>
      <section id="providerBalances" aria-labelledby="providerTitle"><header class="section-head">
        <h2 id="providerTitle">模型服务余额</h2><div class="controls"><span class="row-sub" role="status"></span><button class="btn light small">刷新</button></div>
      </header><div class="provider-rows"></div><div class="user-quota-report"></div></section>`;
    const panel = $("#providerBalances");
    panel.querySelector("button").onclick = () => loadProviderBalances(panel);
    loadProviderBalances(panel);
    return;
  }
  const b = state.billingData;
  const history = `<div class="controls">${button("购买记录","go('purchaseHistory')")}${button("使用记录","go('usageHistory')")}</div>`;
  const schedule = b.periods.length ? `<section><div class="section-head"><h2>订阅安排</h2></div><div class="card">${b.periods.slice(0,24).map(p=>
    `<div class="row"><div class="row-main"><div class="row-title">${esc(p.name)}</div><div class="row-sub">${fmt(p.starts)} 至 ${fmt(p.ends)}</div></div><span class="badge">${p.active ? "生效中" : "待生效"}</span></div>`
  ).join("")}</div></section>` : "";
  target.innerHTML = head("","当前剩余额度","",history) +
    `<div class="balance-grid account-balances">${balancePanel(b,"subscription")}${balancePanel(b,"package")}</div>` +
    refillPanel(b.refill_cards) + '<div id="planCatalog"></div>' + schedule;
  renderCatalog();
}
function renderCatalog() {
  const b = state.billingData, months = state.billingPeriod || 1;
  const kind = state.billingKind || (!b.has_subscription && (b.balance.minutes || b.balance.tokens) ? "package" : "subscription");
  const active = currentSubscription(b);
  const highest = Math.max(0, ...b.periods.map(p => tierRank[p.tier] || 0));
  const plans = Object.entries(b.plans).filter(
    ([, p]) =>
      p.kind === kind && (kind !== "subscription" || p.months === months),
  );
  $("#planCatalog").innerHTML =
    `<div class="billing-type-switch ${kind === "package" ? "show-packages" : ""}" role="tablist" aria-label="购买类型"><span class="switch-thumb"></span><button role="tab" aria-selected="${kind === "subscription"}" onclick="setBillingKind('subscription')">月度订阅</button><button role="tab" aria-selected="${kind === "package"}" onclick="setBillingKind('package')">按量额度包</button></div>${!b.can_purchase ? '<p class="notice">当前账户不可购买。</p>' : !b.payment_enabled ? '<p class="notice">收款暂不可用。</p>' : b.payment_sandbox ? '<p class="notice">沙箱测试环境。</p>' : ""}<section class="billing-module"><div class="section-head module-heading"><h2>${kind === "subscription" ? "月度订阅" : "按量额度包"}</h2>${kind === "subscription" ? `<div class="period-switch" role="group" aria-label="订阅付款周期">${[1, 6, 12].map((n) => `<button class="${n === months ? "active" : ""}" aria-pressed="${n === months}" onclick="setBillingPeriod(${n})">${periodName(n)}</button>`).join("")}</div>` : '<span class="pill">不设有效期</span>'}</div><div class="grid plan-grid flexible-plans">${plans
      .map(([id, p], i) => {
        const rank = tierRank[p.tier] || 0,
          disabled =
            !b.can_purchase || (kind === "subscription" && rank < highest),
          renew =
            kind === "subscription" &&
            active &&
            rank === (tierRank[active.tier] || 0),
          upgrade =
            kind === "subscription" &&
            active &&
            rank > (tierRank[active.tier] || 0);
        return `<article class="card plan-card ${i === plans.length - 1 ? "recommended" : ""}"><div class="plan-topline"><span class="pill">${kind === "subscription" ? periodName(months) : "永久有效"}</span></div><h3>${esc(p.name)}</h3><div class="price">¥${money(p.price)} <small>/ ${kind === "subscription" ? (months === 1 ? "月" : months === 6 ? "半年" : "年") : "包"}</small></div><p class="price-equivalent">${kind === "subscription" && months > 1 ? `折合 ¥${(p.price / 100 / months).toFixed(2)} / 月` : "一次性支付"}</p><ul class="plan-benefits"><li>${icon("check", 17)}${kind === "subscription" ? "每月 " : ""}${formatMinutes(p.minutes)} 分钟转写</li><li>${icon("check", 17)}${kind === "subscription" ? "每月 " : ""}${points(p.tokens)} AI 积分</li><li>${icon("check", 17)}${kind === "subscription" ? (p.ai_multiplier === 1 ? "可与 AI 交流会议细节" : `AI 用量为轻享的 ${p.ai_multiplier} 倍`) : "可叠加，永久有效"}</li></ul><button class="btn ${i === plans.length - 1 ? "" : "light"} full" ${disabled ? "disabled" : ""} onclick="openCheckout('${id}')">${disabled ? (b.can_purchase ? "低于当前档位" : "联系管理员") : renew ? "延长订阅" : upgrade ? "升级订阅" : kind === "subscription" ? "选择订阅" : "购买额度包"}</button></article>`;
      })
      .join(
        "",
      )}</div><p class="module-note">${kind === "subscription" ? "按月发放，余量不结转。同档续订延长有效期，不自动续费。" : "先用订阅，再用额度包。可多次购买并叠加。"}</p></section>`;
}
async function purchaseHistory() {
  const b = await api(scoped("/api/billing"));
  $("#content").innerHTML =
    head("", "购买记录", "", button("返回额度", "go('billing')")) +
    `<div class="card">${b.orders.length ? b.orders.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.plan_name)} · ¥${money(x.amount)}</div><div class="row-sub">${fmt(x.created)} · ${esc(x.id)}</div>${x.fulfillment_note ? `<p class="notice">${esc(x.fulfillment_note)}</p>` : ""}</div><span class="badge">${x.status === "paid" ? "已支付" : x.status === "closed" ? "已关闭" : "待支付"}</span>${x.status === "pending" && b.payment_enabled ? button("刷新", `refreshOrder('${x.id}')`, "light small") + button("继续支付", `retryPay('${x.id}')`, "light small") : ""}</div>`).join("") : empty("暂无购买记录")}</div>`;
}
async function usageHistory() {
  const b = await api(scoped("/api/billing"));
  $("#content").innerHTML =
    head("", "使用记录", "", button("返回额度", "go('billing')")) +
    `<div class="card">${b.usage.length ? b.usage.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.description)}</div><div class="row-sub">${fmt(x.created)}${x.refunded ? ` · 已退还 ${x.kind === "minutes" ? formatMinutes(x.refunded) + " 分钟" : points(x.refunded) + " 积分"}` : ""}</div></div><span>−${x.kind === "minutes" ? formatMinutes(x.amount) + " 分钟" : points(x.amount) + " 积分"}</span></div>`).join("") : empty("暂无使用记录")}</div>`;
}
async function openCheckout(plan) {
  if (mobileClient) return mobilePurchaseNotice();
  state.plan = plan;
  state.checkoutMode = "auto";
  state.checkoutQuote = null;
  await go("checkout");
}
async function changeCheckoutMode(mode) {
  state.checkoutMode = mode;
  await checkout();
}
async function checkout() {
  if (mobileClient) {
    await go("billing");
    return mobilePurchaseNotice();
  }
  const b = await api(scoped("/api/billing")),
    p = b.plans[state.plan];
  if (!p) return go("billing");
  const active = currentSubscription(b),
    higher =
      p.kind === "subscription" &&
      active &&
      (tierRank[p.tier] || 0) > (tierRank[active.tier] || 0);
  let q;
  try {
    q = await api("/api/checkout/quote", {
      method: "POST",
      body: {
        plan: state.plan,
        mode: state.checkoutMode || "auto",
      },
    });
  } catch (e) {
    $("#content").innerHTML =
      head("", "确认购买", "", button("返回额度", "go('billing')")) +
      `<p class="notice">${esc(e.message)}</p>${higher ? button("重开新周期", "changeCheckoutMode('restart')", "") : ""}`;
    return;
  }
  state.checkoutQuote = q.id;
  const d = q.details,
    sub = p.kind === "subscription",
    upgrade = q.mode === "upgrade",
    restart = q.mode === "restart";
  const notice =
    q.mode === "renew"
      ? `这是延长订阅，不会立即刷新额度。预计 ${fmt(d.starts)} 开始，至 ${fmt(d.ends)}。`
      : upgrade
        ? `升级本期，至 ${fmt(d.ends)}。仅增加剩余时间对应的额度；后续已购周期保持原档位。`
        : restart
          ? `付款后重开 ${q.months} 个月。当前未用分钟和积分转入额度包；已付的后续月份顺延。余量按付款到账时计算，不重复折抵金额。`
          : sub
            ? `预计 ${fmt(d.starts)} 开始，按月发放，不自动续费。`
            : "付款后叠加到账，永久有效。";
  $("#content").innerHTML =
    head("", "确认购买", "", button("返回额度", "go('billing')")) +
    `<div class="detail-grid checkout-grid"><div class="card"><span class="pill">${sub ? "月度订阅" : "按量额度包"}</span><h2>${esc(q.name)}</h2>${higher ? `<div class="field"><label>升级方式</label><select aria-label="升级方式" onchange="changeCheckoutMode(this.value)"><option value="upgrade" ${upgrade ? "selected" : ""}>本期补差价 · 保留到期日</option><option value="restart" ${restart ? "selected" : ""}>全款重开周期 · 保留余量</option></select></div>` : ""}<div class="row"><strong>${upgrade ? "新增转写" : "录音转写"}</strong><span class="row-main"></span><span>${formatMinutes(upgrade ? d.add_minutes : q.minutes)} 分钟${sub && !upgrade ? " / 月" : ""}</span></div><div class="row"><strong>${upgrade ? "新增 AI" : "AI 额度"}</strong><span class="row-main"></span><span>${upgrade ? points(d.add_tokens) : formatCredits(q.points)} 积分${sub && !upgrade ? " / 月" : ""}</span></div>${restart ? `<div class="row"><strong>预计结转</strong><span class="row-main"></span><span>${formatMinutes(d.carry_minutes)} 分钟 · ${points(d.carry_tokens)} 积分</span></div>` : ""}<p class="notice checkout-notice">${notice}</p>${upgrade ? '<p class="module-note">差价按剩余时间计算，预付折扣按实付均摊。最低差价 ¥1；分钟向下取至 0.5 分钟。报价有效期 15 分钟。</p>' : ""}</div><aside class="card payment-card"><h3>${upgrade ? "本期补差" : "实付金额"}</h3><div class="price">¥${money(q.amount)}</div><p class="subtitle">支付宝支付</p><button class="btn full" ${b.payment_enabled && b.can_purchase ? "" : "disabled"} onclick="buy(state.plan)">${b.payment_sandbox ? "沙箱支付" : "前往支付宝"}</button></aside></div>`;
}
async function buy(plan) {
  if (mobileClient) return mobilePurchaseNotice();
  try {
    const o = await api("/api/orders", {
      method: "POST",
      body: {
        plan,
        quote_id: state.checkoutQuote,
      },
    });
    location.assign(o.url);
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
  if (mobileClient) return mobilePurchaseNotice();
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

function chatDrawer() {
  return `<aside class="qa-drawer ${state.chatOpen?'is-open':''}" aria-label="会议问答"><button class="qa-toggle" aria-label="AI 问答" onclick="toggleChat()" aria-controls="chatBody" aria-expanded="${state.chatOpen}"><strong class="ai-ball">AI</strong><span class="ai-caption">会议问答</span><span class="ai-minimize" aria-hidden="true">−</span></button><div id="chatBody" class="qa-body"></div></aside>`;
}
function toggleChat() {
  state.chatOpen=!state.chatOpen;
  if(state.chatOpen) meetingChat(state.currentMeeting).catch(e=>toast(e.message));
  const el=$('.qa-drawer'); el?.classList.toggle('is-open',state.chatOpen);
  el?.querySelector('.qa-toggle').setAttribute('aria-expanded',String(state.chatOpen));
}
async function refreshMeetingView() { return state.page==='recording' ? recordingDetail() : meeting(); }
async function openRecording(id, reset=true) {
  state.recordingId=id; state.page='recording';
  if(reset) state.recordingTab='transcript';
  history.replaceState(null,'',`?meeting=${state.meeting}&recording=${id}`);
  await render();
}
async function backToMeeting() { state.page='meeting'; history.replaceState(null,'',`?meeting=${state.meeting}`); await render(); }
function transcriptRows(segments, shared=false) {
  const rows=segments.map(s=>{
    const speaker=shared ? `<b>${esc(s.speaker)}</b>` :
      `<button class="link speaker-name" title="修改说话人" onclick="editSpeakerHere('${s.id}')">${esc(s.speaker)} ✎</button>`;
    return `<div id="seg-${s.id}" class="segment" data-search="${esc((s.speaker+" "+s.text).toLowerCase())}">
      <div class="segment-meta">${shared?"":`<input class="segment-select" type="checkbox" aria-label="选择 ${time(s.start_ms)} 的发言" value="${s.id}" onchange="showSelectionCount()">`}
      <button class="link timestamp" onclick="${shared?'sharedSeek':'seek'}(${s.start_ms},'${s.recording_id}')">${time(s.start_ms)}</button>
      ${speaker}${shared?"":button("校对文字",`editSegment('${s.id}')`,"light small")}</div><p>${esc(s.text)}</p></div>`;
  });
  return `<div class="field"><input aria-label="搜索转写" placeholder="搜索发言" oninput="filterSegments(this.value)"></div>
    ${!shared && segments.length?`<div class="batch-tools"><label><input type="checkbox" id="selectVisible" onchange="selectVisibleSegments(this.checked)"> 选择当前结果</label><button class="btn light small" id="batchSpeaker" disabled onclick="editSelectedSpeakers()">修改所选说话人</button></div>`:""}
    <div class="transcript">${rows.join("")||empty("暂无逐字稿")}</div>`;
}
function chosenSegments() { return Array.from(document.querySelectorAll(".segment-select:checked"), n=>n.value); }
function showSelectionCount() {
  const btn=$("#batchSpeaker");
  if(!btn)return;
  const count=chosenSegments().length;
  btn.disabled=!count;
  btn.textContent=count?`修改所选说话人（${count}）`:"修改所选说话人";
  const visible=[...document.querySelectorAll(".segment-select")].filter(box=>box.closest(".segment").style.display!=="none");
  $("#selectVisible").checked=visible.length>0 && visible.every(box=>box.checked);
  $("#selectVisible").indeterminate=!$("#selectVisible").checked && visible.some(box=>box.checked);
}
function selectVisibleSegments(selected) {
  document.querySelectorAll(".segment-select").forEach(box=>{if(box.closest(".segment").style.display!=="none")box.checked=selected});
  showSelectionCount();
}
function assignSelected(rid, ids, name) {
  return api(`/api/recordings/${rid}/segments/speaker`,{method:"PATCH",body:{name,segment_ids:ids}});
}
function editSelectedSpeakers() {
  const ids=chosenSegments(),rid=state.recordingId;
  if(!ids.length)return;
  modal(`修改 ${ids.length} 段发言的说话人`,field("姓名","name"),async form=>{
    await assignSelected(rid,ids,form.get("name"));
    await recordingDetail();
  },"保存");
}
function editSpeakerHere(id) {
  const recording=state.currentRecording;
  const segment=recording.segments.find(s=>s.id===id);
  document.querySelector(".inline-speaker")?.remove();
  const form=document.createElement("form");
  form.className="inline-speaker";
  form.innerHTML=`<input name="name" aria-label="说话人姓名" value="${esc(segment.speaker)}" maxlength="80" required>
    ${segment.speaker_id?`<select name="scope" aria-label="应用范围"><option value="one">仅此段</option><option value="group">此录音内同一声纹</option></select>`:""}
    <button class="btn small">保存</button><button type="button" class="btn light small" onclick="this.form.remove()">取消</button>`;
  $("#seg-"+id).querySelector(".segment-meta").after(form);
  form.elements.name.focus();
  form.elements.name.select();
  form.onsubmit=async e=>{
    e.preventDefault();
    const name=form.elements.name.value.trim();
    if(!name)return;
    try {
      if(form.elements.scope?.value==="group")
        await api(`/api/recordings/${recording.id}/speakers/${encodeURIComponent(segment.speaker_id)}`,{method:"PUT",body:{name,anchor_id:id}});
      else await assignSelected(recording.id,[id],name);
      await recordingDetail();
    }catch(error){toast(error.message)}
  };
}
function audioPlayer(src) {
  return `<div class="card audio-panel"><audio id="audio" class="audio" controls preload="metadata" src="${src}"></audio></div>`;
}
function selectRecordingTab(tab) {
  state.recordingTab=tab;
  renderRecordingBody(state.currentRecording);
}
function renderRecordingBody(r) {
  const target=$("#recordDocument");
  if(!target)return;
  let body;
  if(state.recordingTab==="summary") {
    const controls=button(r.summary?"重新生成":"生成纪要","recordSummary('generate')","small")+
      (r.summary?button("编辑","recordSummary('edit')","light small")+exportLinks(`/api/recordings/${r.id}/summary/export`):"");
    body=`<div class="document-toolbar"><span>${r.summary_stale&&r.summary?"逐字稿已更新":""}</span><div class="controls">${controls}</div></div>
      ${r.summary?`<div class="summary">${renderSummary(r.summary,r.segments)}</div>`:empty("暂无纪要")}`;
  } else {
    const pending=r.has_audio && r.transcript_kind!=="final" && r.status!=="处理中";
    const stop=state.live?.recording===r.id ? button("结束录入","stopRecording()","light small") : "";
    body=`<div class="document-toolbar"><strong>${r.segments.length} 段发言</strong>${stop}${pending?button("精确转写",`transcribe('${r.id}')`,"small"):""}</div>
      ${r.status==="录音中"?`<p id="liveText" aria-live="polite">${esc(r.live_text || "等待语音…")}</p>`:""}${transcriptRows(r.segments)}`;
  }
  target.innerHTML=tabs([["transcript","逐字稿"],["summary","纪要"]],state.recordingTab,"selectRecordingTab")+`<section class="card meeting-body">${body}</section>`;
}
async function recordingDetail() {
  const rid=state.recordingId,mid=state.meeting;
  const [r,m]=await Promise.all([api(`/api/recordings/${rid}`),api(`/api/meetings/${mid}`)]);
  if(state.page!=="recording" || state.recordingId!==rid)return;
  if(r.meeting_id!==mid)throw Error("该录音已移至其他会议");
  state.currentMeeting=m;state.currentRecording=r;
  const existing=$("#recordDocument");
  if(!existing || existing.dataset.rid!==rid || !!$("#audio")!==r.has_audio) {
    $("#content").innerHTML=head("",esc(r.title||rid.slice(0,8)),`${esc(r.status)} · ${time((r.duration||0)*1000)}`,`<div class="controls">${button("返回会议","backToMeeting()")}${button("分享给好友",`shareToFriend('recording','${rid}')`)}</div>`)+
      (r.has_audio?audioPlayer(`/api/recordings/${rid}/audio`):"")+`<div id="recordDocument" data-rid="${rid}"></div>${chatDrawer()}`;
  }
  renderRecordingBody(r);
  if(state.chatOpen)await meetingChat(m);
  clearTimeout(state.meetingTimer);
  if(r.status==="处理中")state.meetingTimer=setTimeout(()=>{if(state.recordingId===rid&&state.page==="recording")recordingDetail()},6000);
}

async function recordSummary(action) {
  const rid=state.recordingId, url=`/api/recordings/${rid}/summary`;
  try {
    if(action==='generate') { if(!confirm('按实际 AI 用量结算，继续生成？'))return;toast('正在生成纪要…');await api(url,{method:'POST'});await recordingDetail(); }
    if(action==='edit') modal('编辑录音纪要',`<div class="field"><textarea name="text" rows="18" required>${esc(state.currentRecording.summary)}</textarea></div>`,async f=>{await api(url,{method:'PUT',body:{text:f.get('text')}});await recordingDetail()},'保存');
  }catch(e){toast(e.message)}
}

async function shareMeeting() {
  try {
    const shares=await api(`/api/meetings/${state.meeting}/shares`);
    modal('分享会议',`<p class="module-note">持码者可查看录音、逐字稿和纪要。最长 14 天，可提前撤销。</p><div class="field"><label>有效期</label><select name="hours">${[[24,'1 天'],[72,'3 天'],[168,'7 天'],[336,'14 天']].map(([v,t])=>`<option value="${v}" ${v===168?'selected':''}>${t}</option>`).join('')}</select></div><div id="shareResult"></div><div class="share-list">${shares.filter(x=>!x.revoked&&Date.parse(x.expires)>Date.now()).map(x=>`<div class="row"><span class="row-main">到期：${new Date(x.expires).toLocaleString('zh-CN')}</span><button class="btn danger small" type="button" onclick="revokeShare('${x.id}',this)">撤销</button></div>`).join('')}</div>`,async f=>{
      const x=await api(`/api/meetings/${state.meeting}/shares`,{method:'POST',body:{hours:Number(f.get('hours'))}}),link=location.origin+location.pathname+'#share='+x.code;
      setTimeout(()=>modal('分享码',`<p class="share-code">${esc(x.code)}</p><p>有效期至 ${new Date(x.expires).toLocaleString('zh-CN')}</p><div class="field"><label>分享链接</label><input id="shareLink" readonly value="${esc(link)}"></div><button type="button" class="btn light" onclick="navigator.clipboard.writeText($('#shareLink').value).then(()=>toast('已复制'))">复制链接</button>`,async()=>{},'完成'),0);
    },'生成分享码');
  }catch(e){toast(e.message)}
}
async function revokeShare(id,btn) {try{await api(`/api/meetings/${state.meeting}/shares/${id}`,{method:'DELETE'});btn.closest('.row').remove();toast('已撤销')}catch(e){toast(e.message)}}
function enterShare() {modal('打开分享',field('分享码','code','输入分享码'),async f=>{await openShared(f.get('code'))},'打开')}
async function openShared(code) {
  const share=await api('/api/shares/redeem',{method:'POST',body:{code}});state.shared=share;state.sharedRecording=null;state.sharedTab="summary";
  history.replaceState(null,'',location.pathname+'#share='+encodeURIComponent(code));
  await renderShared();
}
function sharedTabs(tab) {
  state.sharedTab=tab;
  paintShared(state.sharedMeeting);
}
async function openSharedRecording(id) {
  state.sharedRecording=id;
  state.sharedTab=id?"transcript":"recordings";
  await renderShared();
}
function sharedBase() {
  return (state.shared.direct ? "/api/friend-shares/" : "/api/shared/") + state.shared.id;
}
function paintShared(m) {
  const r=m.recordings.find(x=>x.id===state.sharedRecording);
  const options=r?[["transcript","逐字稿"],["summary","纪要"]]:[["summary","会议纪要"],["recordings",`录音列表 (${m.recordings.length})`]];
  const tab=state.sharedTab || "summary";
  let body;
  if(tab==="recordings"){
    body=m.recordings.map(x=>`<article class="recording-card"><button class="link recording-title" onclick="openSharedRecording('${x.id}')">${esc(x.title||x.id.slice(0,8))}</button></article>`).join("")||empty("暂无录音");
  }else if(tab==="transcript" && r){
    body=transcriptRows(m.segments.filter(s=>s.recording_id===r.id),true);
  }else{
    const content=(r||m).summary;
    body=content?`<div class="document-toolbar"><div class="controls">${exportLinks(`${sharedBase()}/summary/export`,r?'?recording_id='+r.id:'')}</div></div><div class="summary">${renderSummary(content,m.segments)}</div>`:empty("暂无纪要");
  }
  const doc=$("#sharedDocument");
  if(!doc || doc.dataset.rid!==(r?.id||"")) {
    const direct = state.shared.direct;
    const back = (r && !m.only_recording ? button("返回会议","openSharedRecording(null)") : "") +
      (direct ? button("返回对话","backToFriends()") : "");
    const title = (r||m).title || (r||m).id?.slice(0,8) || "录音";
    const body = head("",esc(title),direct ? "好友分享 · 只读" : `有效期至 ${new Date(state.shared.expires).toLocaleString("zh-CN")}`,`<div class="controls">${back}</div>`) +
      (r?.has_audio ? audioPlayer(`${sharedBase()}/recordings/${r.id}/audio`) : "") + `<div id="sharedDocument" data-rid="${r?.id||''}"></div>`;
    if (direct) $("#content").innerHTML = body;
    else if (mobileClient) app.innerHTML = `<main class="phone-content"><button class="link phone-back" onclick="location.assign(location.pathname)">‹ 返回</button>${body}</main>`;
    else app.innerHTML = `<main class="shared-page"><header class="shared-header"><a class="brand" href="/">EvidenceFlow</a>${themeControl()}<span class="pill">只读分享</span></header>${body}</main>`;
  }
  $("#sharedDocument").innerHTML=tabs(options,tab,"sharedTabs")+`<section class="card">${body}</section>`;
}
async function renderShared() {
  const share = state.shared;
  const m = await api(sharedBase()+"/meeting");
  if (state.shared !== share) return;
  if (m.only_recording && state.sharedRecording !== m.only_recording) {
    state.sharedRecording = m.only_recording;
    state.sharedTab = "transcript";
  }
  state.sharedMeeting=m;
  paintShared(m);
}
async function sharedSeek(ms,rid,id) {
  if(state.sharedRecording!==rid || state.sharedTab!=="transcript")await openSharedRecording(rid);
  if(id)$("#seg-"+id)?.scrollIntoView({block:"center"});
  seek(ms);
}
async function adminUsers(offset=0) {
  if(!state.user.developer)return;
  const q=state.adminSearch||'',r=await api(`/api/admin/users?q=${encodeURIComponent(q)}&offset=${offset}`);state.adminUsers=r.users; state.grantPlans=r.subscription_plans; state.adminOffset=offset;
  $('#content').innerHTML=head('','用户管理',`${r.total} 位用户`,button('操作记录','adminAudit()'))+`<form id="userSearch" class="history-toolbar"><input name="q" aria-label="搜索用户" value="${esc(q)}" placeholder="UID、邮箱或昵称"><button class="btn">搜索</button></form><div class="card admin-list">${r.users.map(u=>`<article class="admin-user"><div><strong>${esc(u.name)}</strong><p>${esc(u.email)} · UID ${esc(u.uid)}</p><small>${u.developer?'开发者 · 无限额度':`${formatMinutes(u.balance.minutes)} 分钟 · ${formatCredits(u.points)} 积分`}${u.disabled?' · 已停用':''}</small></div><div class="controls">${!u.developer?button('发放权益',`adminGrant('${u.id}')`,'small'):''}${button('修改昵称',`adminRename('${u.id}')`,'light small')}${!u.developer?button(u.disabled?'启用':'停用',`adminToggle('${u.id}',${!u.disabled})`,'light small'):''}${button('退出所有设备',`adminRevoke('${u.id}')`,'light small')}${button('重置密码',`adminPassword('${u.id}')`,'light small')}</div></article>`).join('')}</div><div class="controls">${offset?button('上一页',`adminUsers(${Math.max(0,offset-50)})`):''}${offset+50<r.total?button('下一页',`adminUsers(${offset+50})`):''}</div>`;
  $('#userSearch').onsubmit=e=>{e.preventDefault();state.adminSearch=e.target.elements.q.value;adminUsers()};
}
function adminGrant(id) {
  const person = state.adminUsers.find(u => u.id === id), key = crypto.randomUUID();
  const plans = state.grantPlans.map(p => `<option value="${esc(p.id)}">${esc(p.name)} · ${p.months} 个月</option>`).join("");
  modal("发放权益", `<p>${esc(person.name)} · UID ${esc(person.uid)}</p>
    <div class="field"><label for="grantKind">发放类型</label><select name="kind" id="grantKind">
    <option value="credits">按量额度</option><option value="subscription">周期订阅</option><option value="refill">额度充值卡</option></select></div>
    <div id="grantFields"></div>${field("备注","reason","","text","管理员发放")}`, async form => {
    const kind = form.get("kind"), reason = form.get("reason");
    const body = {request_key:key, reason};
    let endpoint = "benefits", message;
    if (kind === "credits") {
      endpoint = "credits";
      Object.assign(body,{minutes:form.get("minutes"),points:form.get("points")});
      message = "按量额度已发放";
    } else if (kind === "subscription") {
      Object.assign(body,{kind, plan:form.get("plan")});
    } else {
      Object.assign(body,{kind, quantity:Number(form.get("quantity"))});
      message = `已发放 ${body.quantity} 张充值卡`;
    }
    const result = await api(`/api/admin/users/${id}/${endpoint}`,{method:"POST",body});
    toast(message || `订阅已发放，${fmt(result.starts)} 至 ${fmt(result.ends)}`);
    await adminUsers(state.adminOffset);
  },"确认发放");
  const selector = $("#grantKind");
  function fields() {
    const container = $("#grantFields");
    if (selector.value === "subscription") {
      container.innerHTML = `<div class="field"><label for="grantPlan">档位与时长</label><select name="plan" id="grantPlan">${plans}</select></div>
        <p class="row-sub">无订阅时立即生效，已有订阅时从已排定的最后一个周期结束后生效。</p>`;
    } else if (selector.value === "refill") {
      container.innerHTML = field("张数","quantity","","number","1");
      const quantity = $("#field-quantity"); quantity.min = 1; quantity.max = 100; quantity.step = 1;
    } else {
      container.innerHTML = field("转写分钟","minutes","","number","0") + field("AI 积分","points","","number","0");
      $("#field-minutes").min = 0; $("#field-minutes").step = "0.5";
      $("#field-points").min = 0; $("#field-points").step = "0.001";
    }
  }
  selector.onchange = fields;
  fields();
}
function adminRename(id) {const u=state.adminUsers.find(x=>x.id===id);modal('修改昵称',field('昵称','name','','text',u.name),async f=>{await api(`/api/admin/users/${id}`,{method:'PATCH',body:{name:f.get('name')}});await adminUsers()},'保存')}
async function adminToggle(id,disabled) {if(!confirm(disabled?'停用该用户并退出其全部设备？':'重新启用该用户？'))return;try{await api(`/api/admin/users/${id}`,{method:'PATCH',body:{disabled}});await adminUsers()}catch(e){toast(e.message)}}
async function adminRevoke(id) {if(!confirm('退出该用户的全部设备？'))return;try{await api(`/api/admin/users/${id}/revoke-sessions`,{method:'POST'});if(id===state.user.id)return boot();toast('已退出全部设备')}catch(e){toast(e.message)}}
function adminPassword(id) {modal('重置用户密码',field('新密码','password','至少 8 位','password')+'<p class="module-note">保存后，该用户的全部设备将退出登录。</p>',async f=>{await api(`/api/admin/users/${id}/password`,{method:'POST',body:{password:f.get('password')}});if(id===state.user.id)return boot();toast('已重置密码')},'重置')}
async function adminAudit() {try{const rows=await api('/api/admin/audit');modal('操作记录',rows.map(r=>`<div class="version-entry"><b>${esc(r.target_email)}</b><p>${esc(({grant:'发放额度',grant_subscription:'发放订阅',grant_refill:'发放充值卡',edit:'修改用户',reset_password:'重置密码',revoke_sessions:'退出设备',developer_role:'开发者权限'})[r.action]||r.action)} · ${new Date(r.created).toLocaleString('zh-CN')}</p><small>${esc(r.details)}</small></div>`).join('')||empty('暂无记录'),async()=>{},'关闭')}catch(e){toast(e.message)}}

window.addEventListener("hashchange",()=>{if(location.hash.startsWith("#share="))boot()});
