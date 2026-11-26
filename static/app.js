const $ = (s) => document.querySelector(s),
  app = $("#app");
const state = {
  user: null,
  workspaces: [],
  wid: null,
  page: "home",
  meeting: null,
  thread: null,
  auth: "login",
  tab: "summary",
  recorder: null,
  recorded: [],
  stream: null,
};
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
function workspaceMenu() {
  modal(
    "切换工作区",
    `<div class="field"><label for="compactWorkspace">工作区</label><select id="compactWorkspace" name="workspace">${state.workspaces.map((w) => `<option value="${w.id}" ${w.id === state.wid ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select></div><div class="controls"><button type="button" class="btn light small" onclick="newWorkspace()">新建工作区</button><button type="button" class="btn light small" onclick="manageWorkspace()">管理工作区</button></div>`,
    async (f) => {
      await changeWorkspace(f.get("workspace"));
    },
    "切换",
  );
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
  if (!r.ok)
    throw Error(typeof data.detail === "string" ? data.detail : "请求失败");
  return data;
}
function button(label, action, klass = "light") {
  return `<button class="btn ${klass}" onclick="${action}">${label}</button>`;
}
function head(eyebrow, title, subtitle, action = "") {
  return `<div class="pagehead"><div><div class="eyebrow">${eyebrow}</div><h1>${title}</h1><p class="subtitle">${subtitle}</p></div>${action}</div>`;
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
  app.innerHTML = `<div class="auth-page"><div class="auth-art"><div class="brand"><span class="mark"><img src="/static/logo.svg" width="27" height="27" alt=""></span> EvidenceFlow</div><div class="auth-hero"><div class="eyebrow" style="color:#a4b3c9">YOUR MEETINGS, MOVING FORWARD</div><h1>让每一次讨论<br>都有迹可循。</h1><p>从会议录音到项目行动。<br>记录事实，连接上下文，让想法真正落地。</p></div><small>© EvidenceFlow · AI 会议与项目执行工作台</small></div><div class="auth-form"><div class="auth-appearance">${themeControl()}</div><div class="auth-box"><span class="eyebrow">WELCOME TO EVIDENCEFLOW</span><h2>${state.auth === "login" ? "欢迎回来" : "创建你的账号"}</h2><p>${state.auth === "login" ? "登录，继续你的工作。" : "开始沉淀你的每一次会议。"}</p><form id="authForm">${state.auth === "register" ? field("昵称", "name", "怎么称呼你") : ""}${field("邮箱", "email", "you@example.com", "email")}${field("密码", "password", "至少 8 位", "password")}<button class="btn full">${state.auth === "login" ? "登录" : "注册账号"}</button></form><p style="margin-top:20px;text-align:center">${state.auth === "login" ? "还没有账号？" : "已有账号？"} <button class="link" onclick="switchAuth()">${state.auth === "login" ? "创建账号" : "登录"}</button></p></div></div></div>`;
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
    state.user = await api("/api/me");
    state.workspaces = await api("/api/workspaces");
    if (!state.workspaces.some((x) => x.id === state.wid))
      state.wid = state.workspaces[0]?.id;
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
    workspace:
      '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    headphones:
      '<path d="M3 14v-3a9 9 0 0 1 18 0v3"/><rect x="3" y="12" width="4" height="9" rx="2"/><rect x="17" y="12" width="4" height="9" rx="2"/>',
  };
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.file}</svg>`;
}
function shell() {
  const workspace =
    state.workspaces.find((x) => x.id === state.wid)?.name || "工作区";
  const selected = ["meeting", "agent", "tasks"].includes(state.page)
    ? "meetings"
    : state.page === "checkout"
      ? "billing"
      : state.page;
  app.innerHTML = `<div class="shell ${appearance.collapsed ? "sidebar-collapsed" : ""}"><aside class="sidebar"><div class="sidebar-heading"><button class="brand brand-button" onclick="go('home')"><span class="mark"><img src="/static/logo.svg" width="27" height="27" alt=""></span><span class="brand-text">EvidenceFlow<small>让讨论有迹可循</small></span></button><button id="sidebarToggle" class="collapse-toggle" aria-controls="primaryNav" aria-expanded="${!appearance.collapsed}" aria-label="${appearance.collapsed ? "展开侧栏" : "收起侧栏"}" title="${appearance.collapsed ? "展开侧栏" : "收起侧栏"}" onclick="toggleSidebar()">${icon("panel", 18)}</button></div><div class="nav-label">我的会议空间</div><nav class="nav" id="primaryNav" aria-label="主导航">${[
    ["home", "home", "开始会议"],
    ["meetings", "history", "会议历史"],
    ["billing", "wallet", "套餐与额度"],
  ]
    .map(
      ([p, i, n]) =>
        `<button class="${selected === p ? "active" : ""}" ${selected === p ? 'aria-current="page"' : ""} aria-label="${n}" title="${n}" onclick="go('${p}')">${icon(i, 20)}<span>${n}</span></button>`,
    )
    .join(
      "",
    )}</nav><div class="sidebar-note">${icon("headphones", 26)}<strong>专注讨论，记录交给我们。</strong><p>从录音、原文到纪要和行动，<br>都保存在对应的会议中。</p></div><div class="sidebar-footer"><button class="compact-workspace" aria-label="切换工作区" title="切换工作区" onclick="workspaceMenu()">${icon("workspace", 20)}</button><label class="nav-label" for="workspaceSelect">当前工作区</label><select id="workspaceSelect" class="ws" onchange="changeWorkspace(this.value)">${state.workspaces.map((w) => `<option value="${w.id}" ${w.id === state.wid ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select><div class="controls workspace-actions"><button class="link" onclick="newWorkspace()">新建工作区</button><button class="link" onclick="manageWorkspace()">管理</button></div></div></aside><main class="main"><header class="topbar"><div class="crumb">${esc(workspace)}<span>/</span><b>${{ home: "开始会议", meetings: "会议历史", meeting: "会议详情", billing: "套餐与额度", checkout: "确认购买", agent: "跨会议问答", tasks: "全部行动任务" }[state.page] || ""}</b></div><div class="header-actions">${themeControl()}<button class="user account-button" onclick="accountMenu()"><span class="avatar">${esc(state.user.name[0] || "U")}</span><span>${esc(state.user.name)}</span></button></div></header><div class="content" id="content"></div></main></div>`;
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
    if (state.page === "agent") await agent();
    if (state.page === "tasks") await tasks();
    if (state.page === "billing") await billing();
    if (state.page === "checkout") await checkout();
  } catch (e) {
    $("#content").innerHTML = empty(esc(e.message));
    toast(e.message);
  }
}
async function go(p) {
  if (state.live) {
    toast("请先结束录音");
    return;
  }
  state.page = p;
  state.meeting = null;
  await render();
}
async function changeWorkspace(w) {
  if (state.live) {
    toast("请先结束录音");
    return;
  }
  state.wid = w;
  state.page = "home";
  state.thread = null;
  await render();
}
function newWorkspace() {
  modal(
    "新建工作区",
    field("名称", "name", "例如：产品研发"),
    async (f) => {
      await api("/api/workspaces", {
        method: "POST",
        body: { name: f.get("name") },
      });
      state.workspaces = await api("/api/workspaces");
      state.wid = state.workspaces[0].id;
      await go("home");
    },
    "创建",
  );
}
function manageWorkspace() {
  const w = state.workspaces.find((x) => x.id === state.wid);
  if (!w) return;
  modal(
    "管理工作区",
    field("名称", "name", "工作区名称", "text", w.name) +
      `<div class="field"><label>描述（选填）</label><textarea name="description" rows="3">${esc(w.description)}</textarea></div><button type="button" class="btn danger small" onclick="deleteWorkspace()">删除工作区</button><p class="muted">删除会同时删除其中的会议、录音和对话。</p>`,
    async (f) => {
      await api(`/api/workspaces/${w.id}`, {
        method: "PUT",
        body: Object.fromEntries(f),
      });
      state.workspaces = await api("/api/workspaces");
      await render();
    },
    "保存",
  );
}
async function deleteWorkspace() {
  if (!confirm("确定删除工作区及其中所有会议、录音与对话？此操作不可撤销。"))
    return;
  try {
    await api(`/api/workspaces/${state.wid}`, { method: "DELETE" });
    document.querySelector(".modal-wrap")?.remove();
    state.workspaces = await api("/api/workspaces");
    if (!state.workspaces.length) {
      await api("/api/workspaces", {
        method: "POST",
        body: { name: "我的工作区" },
      });
      state.workspaces = await api("/api/workspaces");
    }
    state.wid = state.workspaces[0].id;
    state.thread = null;
    await go("home");
  } catch (e) {
    toast(e.message);
  }
}
async function logoutAll() {
  if (!confirm("确定退出所有设备？")) return;
  await api("/api/logout-all", { method: "POST" });
  state.user = null;
  showAuth();
}
async function logout() {
  await api("/api/logout", { method: "POST" });
  state.user = null;
  showAuth();
}
function meetingRow(m) {
  return `<button class="meeting-item" onclick="openMeeting('${m.id}')"><span class="meeting-symbol">${icon("file")}</span><span class="row-main"><span class="row-title">${esc(m.title)}</span><span class="row-sub">${fmt(m.created)}${m.duration ? " · " + Math.ceil(m.duration / 60) + " 分钟" : ""}</span></span><span class="badge ${m.status === "处理中" ? "processing" : ""}">${esc(m.status)}</span>${icon("chevron", 17)}</button>`;
}
async function home() {
  const [ms, me] = await Promise.all([
    api(`/api/workspaces/${state.wid}/meetings`),
    api("/api/me"),
  ]);
  state.user = me;
  $("#content").innerHTML =
    `<section class="home-heading"><div class="eyebrow">A CLEARER WAY TO MEET</div><h1>每一次讨论，都有下一步。</h1><p>上传已有录音，或开始实时监听。其余的，交给 EvidenceFlow。</p></section><div class="start-grid"><section class="start-card upload-start" id="homeDrop"><div class="start-icon">${icon("upload", 28)}</div><span class="step-label">已有会议录音</span><h2>上传会议录音</h2><p>将录音拖到这里，自动整理成可检索的原文、<br class="desktop-only">清晰的纪要和行动任务。</p><input hidden type="file" id="homeAudio" accept="audio/*,video/*" onchange="uploadFromHome(this.files[0])"><button class="btn" id="homeUploadButton" onclick="document.getElementById('homeAudio').click()">选择录音文件</button><small>支持 MP3、WAV、M4A 等音视频文件 · 最大 100 MB</small></section><section class="start-card live-start"><div class="live-card-top"><div class="start-icon">${icon("mic", 28)}</div><span class="live-label">实时记录</span></div><span class="step-label">会议即将开始</span><h2>实时监听会议</h2><p>通过麦克风捕捉讨论，即时查看字幕。<br class="desktop-only">结束后保存录音，继续整理会议成果。</p><button class="btn" onclick="newLiveMeeting()">开始实时监听</button><small>请先取得参会者同意 · 需要浏览器麦克风权限</small><div class="wave-decoration" aria-hidden="true">${Array.from({ length: 24 }, (_, i) => `<i style="height:${[18, 30, 44, 26, 50, 34, 62, 42][i % 8]}px"></i>`).join("")}</div></section></div><div class="home-footnote"><span>${icon("check", 16)} 原文、纪要、问答与任务集中在每场会议中</span><button class="link" onclick="go('billing')">可用 ${me.balance.minutes} 分钟 / ${me.balance.requests} 次 AI</button></div><section class="recent-section"><div class="section-head"><div><h2>最近的会议</h2><p class="subtitle">从上次的讨论继续。</p></div><button class="btn light small" onclick="go('meetings')">查看全部历史</button></div><div class="card meeting-list">${ms.length ? ms.slice(0, 4).map(meetingRow).join("") : empty("还没有会议记录。上传一份录音，或开始你的第一场会议。")}</div></section>`;
  const drop = $("#homeDrop");
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("dragover");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("dragover"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("dragover");
    uploadFromHome(e.dataTransfer.files[0]);
  });
}
async function uploadFromHome(file) {
  if (!file || state.uploading) return;
  if (file.size > 100 * 1024 * 1024)
    return toast("文件超过 100 MB，请压缩后再上传");
  state.uploading = true;
  const btn = $("#homeUploadButton");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "正在上传…";
  }
  let created;
  try {
    created = await api(`/api/workspaces/${state.wid}/meetings`, {
      method: "POST",
      body: {
        title: file.name.replace(/\.[^.]+$/, "").slice(0, 200) || "上传的会议",
      },
    });
    const form = new FormData();
    form.append("file", file);
    await api(`/api/meetings/${created.id}/audio`, {
      method: "POST",
      body: form,
    });
    await openMeeting(created.id);
    toast("录音已上传，点击“开始转写”整理会议内容");
  } catch (e) {
    toast(e.message);
    if (created) await openMeeting(created.id);
    else if (btn) {
      btn.disabled = false;
      btn.textContent = "选择录音文件";
    }
  } finally {
    state.uploading = false;
  }
}
function newLiveMeeting() {
  modal(
    "开始一场实时会议",
    field(
      "会议名称",
      "title",
      "例如：产品方案讨论",
      "text",
      new Date().toLocaleDateString("zh-CN") + " 的会议",
    ) +
      `<div class="notice">请先取得参会者同意。实时字幕按分钟计费；录音结束后可另行提交完整转写，也会消耗转写分钟。</div>`,
    async (f) => {
      const m = await api(`/api/workspaces/${state.wid}/meetings`, {
        method: "POST",
        body: { title: f.get("title") },
      });
      await openMeeting(m.id);
      await startRecording();
    },
    "开始监听",
  );
}
async function meetings() {
  state.historyMeetings = await api(`/api/workspaces/${state.wid}/meetings`);
  $("#content").innerHTML =
    head(
      "MEETING LIBRARY",
      "会议历史",
      "找到一场会议，继续查看原文、纪要、问答与行动任务。",
      `<div class="controls">${button("跨会议问答", "go('agent')")}${button("全部行动任务", "go('tasks')")}</div>`,
    ) +
    `<div class="history-toolbar"><div class="search-field">${icon("search", 18)}<input id="historySearch" aria-label="搜索会议" placeholder="搜索会议名称或描述" oninput="filterHistory()"></div><select id="historyStatus" aria-label="会议状态" onchange="filterHistory()"><option value="">全部状态</option>${[...new Set(state.historyMeetings.map((m) => m.status))].map((s) => `<option>${esc(s)}</option>`).join("")}</select><button class="btn" onclick="go('home')">开始新会议</button></div><div class="card meeting-list" id="historyList"></div>`;
  filterHistory();
}
function filterHistory() {
  const q = ($("#historySearch")?.value || "").trim().toLowerCase(),
    status = $("#historyStatus")?.value;
  const ms = (state.historyMeetings || []).filter(
    (m) =>
      (!status || m.status === status) &&
      `${m.title} ${m.description || ""}`.toLowerCase().includes(q),
  );
  $("#historyList").innerHTML = ms.length
    ? ms.map(meetingRow).join("")
    : empty(
        q || status
          ? "没有匹配的会议，试试其他搜索条件。"
          : "暂无会议。回到“开始会议”，上传录音或实时监听。",
      );
}

function newMeeting() {
  modal(
    "新建会议",
    field("会议名称", "title", "例如：产品周会") +
      `<div class="field"><label>会议描述（选填）</label><textarea name="description" rows="3" placeholder="记录会议背景"></textarea></div>`,
    async (f) => {
      let r = await api(`/api/workspaces/${state.wid}/meetings`, {
        method: "POST",
        body: Object.fromEntries(f),
      });
      await openMeeting(r.id);
    },
    "创建会议",
  );
}
async function openMeeting(mid) {
  if (state.live) {
    toast("请先结束录音");
    return;
  }
  state.meeting = mid;
  state.page = "meeting";
  state.tab = "summary";
  await render();
}
async function meeting() {
  const mid = state.meeting;
  if (!mid) return;
  const m = await api(`/api/meetings/${mid}`);
  if (state.meeting !== mid || state.page !== "meeting") return;
  state.currentMeeting = m;
  let html = head(
    "MEETING WORKSPACE",
    esc(m.title),
    `${fmt(m.created)} · ${esc(m.status)}${m.duration ? " · " + Math.ceil(m.duration / 60) + " 分钟" : ""}`,
    `<div class="controls">${button("会议历史", "go('meetings')")}${button("删除会议", "deleteMeeting()", "danger small")}</div>`,
  );
  if (m.error)
    html += `<div class="notice meeting-notice">${esc(m.error)}</div>`;
  if (!m.has_audio && !m.segments.length)
    html += `<section class="card capture-panel"><div class="capture-intro"><div class="start-icon">${icon("mic", 24)}</div><div><h2>从声音开始，留下完整记录</h2><p class="subtitle">选择已有录音，或通过麦克风实时记录这场会议。</p></div></div><form id="uploadForm" class="capture-upload"><input type="file" name="file" accept="audio/*,video/*" aria-label="会议录音文件" required><button class="btn light">上传录音</button></form><div class="capture-live"><div class="controls">${button("开始监听", "startRecording()", "")}${button("结束并保存", "stopRecording()", "light")}<span id="recordStatus" class="muted">使用麦克风录制，实时生成字幕</span></div><div id="liveText" class="live-transcript" style="display:none;white-space:pre-wrap"></div><p class="muted small-copy">请先取得参会者同意。实时字幕与后续完整转写分别按分钟消耗额度。</p></div></section>`;
  html += `<div class="detail-grid"><section><div class="tabs meeting-tabs" role="tablist">${[
    ["summary", "会议纪要"],
    ["transcript", "逐字稿"],
    ["chat", "会议问答"],
    ["tasks", "行动任务"],
  ]
    .map(
      ([t, n]) =>
        `<button role="tab" aria-selected="${state.tab === t}" class="${state.tab === t ? "active" : ""}" onclick="switchTab('${t}')">${n}${t === "tasks" && m.tasks.length ? ` <span>${m.tasks.length}</span>` : ""}</button>`,
    )
    .join("")}</div><div class="card meeting-body" id="meetingBody">`;
  if (state.tab === "summary")
    html += m.summary
      ? `<div class="document-toolbar"><span class="muted">根据会议原文整理</span><div class="controls">${button("编辑", "editSummary()", "light small")}${button("版本记录", "summaryVersions()", "light small")}${button("导出纪要", "exportSummary()", "light small")}</div></div><div class="summary">${renderSummary(m.summary, m.segments)}</div>`
      : `<div class="document-empty">${icon("spark", 32)}<h3>${m.summary_state === "queued" ? "正在整理会议纪要" : "让讨论，成为可执行的计划"}</h3><p>${m.summary_state === "queued" ? "稍候片刻，纪要会自动出现在这里。" : "转写完成后，AI 会整理议题、决策、行动任务，并附上原文出处。"}</p>${m.segments.length && m.summary_state !== "queued" ? button("生成会议纪要", "summarize()", "") : ""}</div>`;
  if (state.tab === "transcript")
    html += m.segments.length
      ? `<div class="document-toolbar"><strong>完整逐字稿</strong><span class="muted">${m.segments.length} 段发言 · 点击时间定位录音</span></div><div class="field"><input aria-label="搜索转写" placeholder="搜索发言人或会议内容" oninput="filterSegments(this.value)"></div><div class="transcript">${m.segments.map((s) => `<div class="segment" data-search="${esc((s.speaker + " " + s.text).toLowerCase())}"><div class="segment-meta"><button class="link timestamp" onclick="seek(${s.start_ms})">${time(s.start_ms)}</button><b>${esc(s.speaker)}</b><button class="link" onclick="editSegment('${s.id}')">校对</button></div><p>${esc(s.text)}</p></div>`).join("")}</div>`
      : empty(
          m.status === "处理中"
            ? "正在转写录音，请稍后查看。"
            : "上传或录制音频后，点击“开始转写”生成逐字稿。",
        );
  if (state.tab === "tasks")
    html += `<div class="document-toolbar"><div><strong>会议行动任务</strong><p class="subtitle">让每一个决定都有着落。</p></div>${button("添加任务", "newTask()", "light small")}</div>${m.tasks.length ? m.tasks.map(taskRow).join("") : empty("纪要生成后会提取有原文依据的任务，你也可以手动添加。")}`;
  if (state.tab === "chat")
    html += '<div class="loading-inline">正在打开会议问答…</div>';
  html += `</div></section><aside class="stack meeting-aside"><div class="card"><div class="eyebrow">RECORDING</div><h3>会议录音</h3>${m.has_audio ? `<audio class="audio" id="audio" controls preload="metadata" src="/api/meetings/${m.id}/audio"></audio><p class="subtitle">${Math.ceil(m.duration / 60)} 分钟录音 · 保留讨论的完整现场</p>${!m.segments.length ? (m.status === "处理中" ? '<button class="btn full" disabled>正在转写录音…</button>' : button("开始转写", "transcribe()", "full")) : ""}` : '<p class="subtitle">完成上传或实时监听后，录音会保存在这里。</p>'}</div><div class="card workflow-card"><div class="eyebrow">MEETING FLOW</div><h3>会议整理进度</h3><div class="workflow-step ${m.has_audio ? "done" : ""}"><span>${icon("check", 14)}</span><div>保存会议录音<small>${m.has_audio ? "录音已就绪" : "上传录音或开始实时监听"}</small></div></div><div class="workflow-step ${m.segments.length ? "done" : ""}"><span>${icon("check", 14)}</span><div>生成完整逐字稿<small>${m.segments.length ? "可检索、校对并定位音频" : "将声音整理成文字"}</small></div></div><div class="workflow-step ${m.summary ? "done" : ""}"><span>${icon("check", 14)}</span><div>整理纪要与行动<small>${m.summary ? "纪要已生成，可继续编辑和问答" : "保留来源，让结论有据可查"}</small></div></div>${m.segments.length ? (m.summary_state === "queued" ? '<button class="btn light full" disabled>正在生成纪要…</button>' : button(m.summary ? "重新生成纪要" : "生成纪要", "summarize()", "light full")) : ""}<p class="muted small-copy">${m.segments.length ? `本次生成预计消耗 ${m.summary_units ?? "—"} 次 AI 额度。` : "实时字幕与完整转写分别按分钟扣费。"}处理失败退还一半额度。</p></div></aside></div>`;
  $("#content").innerHTML = html;
  $("#uploadForm")?.addEventListener("submit", uploadForm);
  if (state.tab === "chat") await meetingChat(m);
  if (
    (m.status === "处理中" || m.summary_state === "queued") &&
    state.tab !== "chat"
  ) {
    clearTimeout(state.meetingTimer);
    state.meetingTimer = setTimeout(() => {
      if (state.page === "meeting" && state.meeting === m.id) meeting();
    }, 10000);
  }
}
async function meetingChat(m) {
  const threads = (await api(`/api/workspaces/${state.wid}/threads`)).filter(
    (t) => t.meeting_id === m.id,
  );
  state.meetingThreads = state.meetingThreads || {};
  let id = state.meetingThreads[m.id];
  if (!threads.some((t) => t.id === id)) id = threads[0]?.id;
  state.meetingThreads[m.id] = id || null;
  const t = id ? await api(`/api/threads/${id}`) : null;
  if (state.meeting !== m.id || state.tab !== "chat") return;
  $("#meetingBody").innerHTML =
    `<div class="document-toolbar"><div><strong>只围绕这场会议回答</strong><p class="subtitle">回答会引用会议原文，修改纪要需要你确认。</p></div><div class="controls">${threads.length ? `<select class="thread-picker" aria-label="选择会议对话" onchange="selectMeetingThread(this.value)">${threads.map((x) => `<option value="${x.id}" ${x.id === id ? "selected" : ""}>${esc(x.title)}</option>`).join("")}</select>` : ""}${button("新对话", "newMeetingThread()", "light small")}</div></div><div class="chat" id="meetingChatLog">${t?.messages.length ? t.messages.map((x) => `<div class="bubble ${x.role}">${esc(x.content)}</div>`).join("") : `<div class="document-empty compact">${icon("spark", 28)}<h3>把会议里的问题，问清楚。</h3><p>${m.segments.length ? "试试：这次会议确定了哪些决策？下一步由谁负责？" : "先完成转写，就能向这场会议提问。"}</p></div>`}</div>${(t?.proposals || []).map((p) => `<div class="notice">待确认的纪要修改建议<div class="summary">${esc(p.content)}</div>${button("确认应用", `applyMeetingProposal('${p.id}')`, "small")}</div>`).join("")}<form id="meetingChatForm" class="meeting-chat-form"><textarea name="text" rows="3" maxlength="4000" placeholder="询问会议内容，或输入希望修改纪要的要求…" aria-label="会议问题" required ${m.segments.length ? "" : "disabled"}></textarea><div class="controls"><button class="btn" ${m.segments.length ? "" : "disabled"}>发送问题</button><button type="button" class="btn light" onclick="proposeMeeting()" ${m.summary ? "" : "disabled"}>生成纪要修改建议</button><span class="muted small-copy">每次 1 次 AI 额度 · 失败退还一半</span></div></form>`;
  $("#meetingChatForm").onsubmit = sendMeetingChat;
  const box = $("#meetingChatLog");
  box.scrollTop = box.scrollHeight;
}
async function ensureMeetingThread() {
  const mid = state.meeting;
  state.meetingThreads = state.meetingThreads || {};
  if (!state.meetingThreads[mid]) {
    const t = await api(`/api/workspaces/${state.wid}/threads`, {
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
    const t = await api(`/api/workspaces/${state.wid}/threads`, {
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
  state.tab = "transcript";
  await meeting();
  let m = await api(`/api/meetings/${state.meeting}`),
    s = m.segments.find((x) => x.id.startsWith(id));
  if (s) seek(s.start_ms);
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
async function uploadForm(e) {
  e.preventDefault();
  let b = e.submitter;
  b.disabled = true;
  b.textContent = "正在上传并处理…";
  try {
    await api(`/api/meetings/${state.meeting}/audio`, {
      method: "POST",
      body: new FormData(e.target),
    });
    toast("录音已保存，可以开始转写");
    await meeting();
  } catch (err) {
    toast(err.message);
    b.disabled = false;
    b.textContent = "上传录音";
  }
}
async function transcribe() {
  if (
    !confirm(
      "确认开始转写？按音频时长向上取整扣除分钟额度；转写成功后将自动生成纪要；较长内容按实际分段调用次数消耗 AI 额度，额度不足时可稍后手动生成；已开始处理后失败退还一半额度。",
    )
  )
    return;
  toast("正在提交后台转写，可以稍后回来查看结果");
  try {
    let p = api(`/api/meetings/${state.meeting}/transcribe`, {
      method: "POST",
    });
    await meeting();
    await p;
    await meeting();
    toast("转写已提交，稍后刷新页面查看结果");
  } catch (e) {
    toast(e.message);
    await meeting();
  }
}
async function summarize() {
  try {
    const m = await api(`/api/meetings/${state.meeting}`);
    if (!m.summary_units) return toast("请先完成转写，且内容不超过处理上限");
    if (
      !confirm(
        `生成纪要预计消耗 ${m.summary_units} 次 AI 额度；已开始处理后失败退还一半，是否继续？`,
      )
    )
      return;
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
function seek(ms) {
  const a = $("#audio");
  if (a) {
    a.currentTime = ms / 1000;
    a.play();
  } else toast("没有可播放的音频");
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
  try {
    if (state.live) return toast("正在录音");
    const media = await navigator.mediaDevices.getUserMedia({ audio: true });
    const context = new AudioContext();
    const source = context.createMediaStreamSource(media);
    const processor = context.createScriptProcessor(4096, 1, 1);
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(
      `${scheme}//${location.host}/api/meetings/${state.meeting}/live`,
    );
    socket.binaryType = "arraybuffer";
    state.live = {
      socket,
      media,
      context,
      processor,
      source,
      meeting: state.meeting,
    };
    socket.onopen = () => {
      $("#recordStatus").textContent = "正在录音并生成实时字幕…";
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
      if (m.finished) toast("录音已保存，可选择进行完整转写");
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
  } catch (e) {
    toast("无法启动录音，请检查麦克风权限和 HTTPS 设置");
  }
}
async function stopRecording() {
  if (!state.live) return toast("请先开始录音");
  state.live.processor.onaudioprocess = null;
  if (state.live.socket.readyState === WebSocket.OPEN)
    state.live.socket.send("stop");
  toast("正在保存录音…");
}

async function agent() {
  const threads = await api(`/api/workspaces/${state.wid}/threads`);
  if (state.thread && !threads.some((t) => t.id === state.thread))
    state.thread = null;
  let t = state.thread ? await api(`/api/threads/${state.thread}`) : null;
  $("#content").innerHTML =
    head(
      "AI ASSISTANT",
      "AI 助手",
      "向工作区里的会议提问，让每个回答都有来源。",
      button("＋ 新对话", "newThread()", ""),
    ) +
    `<div class="detail-grid"><div class="card">${t ? `<div class="controls"><strong>${esc(t.title)}</strong><span class="pill">${t.meeting_id ? "单场会议" : "整个工作区"}</span>${button("删除对话", "deleteThread()", "danger small")}</div><div class="chat" id="chat">${t.messages.length ? t.messages.map((m) => `<div class="bubble ${m.role}">${esc(m.content)}</div>`).join("") : empty("问问我：上次会议确定了哪些决策？")}</div>${t.proposals.map((p) => `<div class="notice">纪要修改建议，确认后才会保存：<div class="summary">${esc(p.content)}</div>${button("确认应用", `applyProposal('${p.id}')`, "small")}</div>`).join("")}<form id="chatForm" class="stack"><textarea name="text" rows="3" placeholder="输入问题，AI 将检索授权范围内的会议资料…" required></textarea><div class="controls">${button("生成纪要修改建议", "propose()", "light small")}<button class="btn small">发送问题 ↗</button><span class="muted">每次消耗 1 次额度 · 失败退还一半</span></div></form>` : empty("选择或新建一条对话，开始探索会议知识。")}</div><aside class="card"><div class="section-head" style="margin-top:0"><h2>对话记录</h2></div>${threads.length ? threads.map((x) => `<div class="row clickable" onclick="openThread('${x.id}')"><div class="icon">✧</div><div class="row-main"><div class="row-title">${esc(x.title)}</div><div class="row-sub">${fmt(x.created)}</div></div>›</div>`).join("") : empty("暂无对话")}</aside></div>`;
  $("#chatForm")?.addEventListener("submit", sendChat);
  const box = $("#chat");
  if (box) box.scrollTop = box.scrollHeight;
}
async function newThread() {
  const ms = await api(`/api/workspaces/${state.wid}/meetings`);
  modal(
    "新建 AI 对话",
    `<div class="field"><label>检索范围</label><select name="meeting_id"><option value="">整个工作区</option>${ms.map((m) => `<option value="${m.id}">${esc(m.title)}</option>`).join("")}</select></div>`,
    async (f) => {
      let r = await api(`/api/workspaces/${state.wid}/threads`, {
        method: "POST",
        body: { meeting_id: f.get("meeting_id") || null },
      });
      state.thread = r.id;
      await agent();
    },
    "创建对话",
  );
}
async function openThread(id) {
  state.thread = id;
  await agent();
}
async function deleteThread() {
  if (!confirm("确定删除此对话？会议资料不会受到影响。")) return;
  await api(`/api/threads/${state.thread}`, { method: "DELETE" });
  state.thread = null;
  await agent();
}
async function sendChat(e) {
  e.preventDefault();
  let input = e.target.elements.text,
    question = input.value,
    btn = e.submitter;
  btn.disabled = true;
  toast("正在检索会议资料…");
  try {
    await api(`/api/threads/${state.thread}/messages`, {
      method: "POST",
      body: { text: question },
    });
    await agent();
  } catch (err) {
    toast(err.message);
    btn.disabled = false;
  }
}
async function propose() {
  const text = $("#chatForm textarea").value.trim();
  if (!text) return toast("请先输入修改要求");
  const ms = await api(`/api/workspaces/${state.wid}/meetings`);
  const thread = await api(`/api/threads/${state.thread}`);
  const options = ms.filter(
    (x) => !thread.meeting_id || thread.meeting_id === x.id,
  );
  if (!options.length) return toast("该范围没有会议");
  modal(
    "选择要修改的会议",
    `<div class="field"><label>会议</label><select name="meeting">${options.map((m) => `<option value="${m.id}">${esc(m.title)}</option>`).join("")}</select></div><p class="subtitle">AI 会生成完整修改建议，只有你确认后才会写入纪要。</p>`,
    async (f) => {
      toast("正在生成修改建议…");
      await api(`/api/threads/${state.thread}/proposals/${f.get("meeting")}`, {
        method: "POST",
        body: { text },
      });
      await agent();
    },
    "生成建议",
  );
}
async function applyProposal(id) {
  try {
    await api(`/api/proposals/${id}/apply`, { method: "POST" });
    toast("纪要已更新");
    await agent();
  } catch (e) {
    toast(e.message);
  }
}
function taskRow(t) {
  return `<div class="row"><input type="checkbox" style="width:auto" ${t.done ? "checked" : ""} onchange="toggleTask('${t.id}',this.checked)"><div class="row-main"><div class="row-title" style="${t.done ? "text-decoration:line-through;color:#a5abb4" : ""}">${esc(t.title)}</div><div class="row-sub">${esc(t.meeting_title || t.owner || "会议行动项")}</div></div></div>`;
}
async function tasks() {
  const ts = await api(`/api/workspaces/${state.wid}/tasks`);
  $("#content").innerHTML =
    head("ACTION ITEMS", "行动任务", "将会议结论转化为下一步。") +
    `<div class="card">${ts.length ? ts.map(taskRow).join("") : empty("还没有任务。你可以在会议详情中添加行动任务。")}</div>`;
}
async function toggleTask(id, done) {
  try {
    await api(`/api/tasks/${id}`, { method: "PATCH", body: { done } });
    if (state.page === "meeting") await meeting();
    else if (state.page === "home") await home();
    else await tasks();
  } catch (e) {
    toast(e.message);
  }
}
function newTask() {
  modal(
    "添加行动任务",
    field("任务内容", "text", "例如：整理方案并发送给团队"),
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
async function billing() {
  state.billingData = await api("/api/billing");
  renderBilling();
}
function setBillingPeriod(n) {
  state.billingPeriod = n;
  renderBilling();
}
function renderBilling() {
  const b = state.billingData,
    months = state.billingPeriod || 1,
    split = b.balance_breakdown || {
      subscription: { minutes: 0, requests: 0 },
      package: b.balance,
    };
  const subplans = Object.entries(b.plans).filter(
      ([, p]) => p.kind === "subscription" && p.months === months,
    ),
    packs = Object.entries(b.plans).filter(
      ([, p]) => p.kind === "package" && p.permanent,
    );
  $("#content").innerHTML =
    head(
      "PLANS & CREDITS",
      "按你的节奏，选择合适的额度",
      "订阅用于日常会议，永久额度包随用随补。优先使用当月订阅额度。",
    ) +
    `<div class="balance-grid"><div class="balance-card subscription-balance"><span class="eyebrow">本月订阅额度 · 优先使用</span><div class="balance-numbers"><strong>${split.subscription.minutes}<small>分钟</small></strong><strong>${split.subscription.requests}<small>次 AI</small></strong></div><p>按自然月周期发放，当月未用完不结转</p></div><div class="balance-card"><span class="eyebrow">额度包余额 · 订阅用完后补足</span><div class="balance-numbers"><strong>${split.package.minutes}<small>分钟</small></strong><strong>${split.package.requests}<small>次 AI</small></strong></div><p>购买的永久额度包不设有效期</p></div></div>${!b.payment_enabled ? '<div class="notice">支付宝收款暂不可用，请联系管理员。</div>' : b.payment_sandbox ? '<div class="notice">当前是支付宝沙箱环境，不产生真实付款。</div>' : ""}<section class="billing-module"><div class="section-head module-heading"><div><span class="eyebrow">SUBSCRIPTION</span><h2>月度订阅</h2><p class="subtitle">每月固定额度，适合持续开展会议的你。</p></div><div class="period-switch" role="group" aria-label="订阅付款周期">${[1, 6, 12].map((n) => `<button class="${n === months ? "active" : ""}" aria-pressed="${n === months}" onclick="setBillingPeriod(${n})">${periodName(n)}${n === 12 ? "<small>更优惠</small>" : ""}</button>`).join("")}</div></div><div class="grid plan-grid">${subplans
      .map(([id, p], i) => {
        const monthly = Object.values(b.plans).find(
          (x) =>
            x.kind === "subscription" && x.tier === p.tier && x.months === 1,
        );
        const saving = monthly.price * months - p.price;
        return `<article class="card plan-card ${i === 1 ? "recommended" : ""}"><div class="plan-topline"><span class="pill">${periodName(months)}</span>${i === 1 ? '<span class="recommend-label">适合日常工作</span>' : ""}</div><h3>${esc(p.name)}</h3><div class="price">¥${money(p.price)} <small>/ ${months === 1 ? "月" : months === 6 ? "半年" : "年"}</small></div><p class="price-equivalent">${months > 1 ? `折合 ¥${(p.price / 100 / months).toFixed(2)} / 月 · 共省 ¥${money(saving)}` : "按月购买，不自动扣款"}</p><ul class="plan-benefits"><li>${icon("check", 17)}每月 ${p.minutes} 分钟录音转写</li><li>${icon("check", 17)}每月 ${p.requests} 次 AI 额度</li><li>${icon("check", 17)}逐字稿、会议纪要、问答与任务</li><li>${icon("check", 17)}${months > 1 ? `连续 ${months} 个月按月发放` : "一个自然月的订阅权益"}</li></ul><button class="btn ${i === 1 ? "" : "light"} full" onclick="openCheckout('${id}')">选择${esc(p.name)}</button></article>`;
      })
      .join(
        "",
      )}</div><p class="module-note">一次性付款，不自动续费。已有订阅时，新订阅顺延生效；每个周期从订阅生效日开始计算一个自然月。</p></section><section class="billing-module"><div class="section-head module-heading"><div><span class="eyebrow">PERMANENT CREDITS</span><h2>永久额度包</h2><p class="subtitle">用多少买多少。没有订阅也能用，购买后永久有效。</p></div><span class="pill">不设有效期</span></div><div class="grid plan-grid">${packs.map(([id, p]) => `<article class="card plan-card compact-plan"><h3>${esc(p.name)}</h3><div class="price">¥${money(p.price)} <small>/ 包</small></div><p>${p.minutes} 分钟转写 + ${p.requests} 次 AI<br>随时使用，余量永久保留</p><button class="btn light full" onclick="openCheckout('${id}')">购买额度包</button></article>`).join("")}</div></section>${b.subscriptions.length ? `<section class="billing-module"><div class="section-head"><h2>我的订阅</h2></div><div class="card">${b.subscriptions.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.plan_name)}</div><div class="row-sub">${fmt(x.subscription_start)} 至 ${fmt(x.subscription_end)} · 每月 ${x.monthly_minutes} 分钟 / ${x.monthly_requests} 次 AI</div></div><span class="badge">${x.active ? "生效中" : "待生效"}</span></div>`).join("")}</div></section>` : ""}<details class="billing-details"><summary>额度来源与购买记录</summary><div class="section-head"><h2>额度来源</h2></div><div class="card">${b.entitlements.length ? b.entitlements.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.plan_name)}</div><div class="row-sub">${x.kind === "subscription" ? "订阅额度 · " : ""}${x.permanent ? "永久有效" : `有效期至 ${fmt(x.expires)}`}${x.active ? "" : " · 已到期"}</div></div><span>${x.minutes} 分钟 / ${x.requests} 次</span></div>`).join("") : empty("暂无额度")}</div><div class="section-head"><h2>购买记录</h2></div><div class="card">${b.orders.length ? b.orders.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.plan_name)} · ¥${money(x.amount)}</div><div class="row-sub">${fmt(x.created)} · ${esc(x.id)}</div></div><span class="badge">${x.status === "paid" ? "已支付" : x.status === "closed" ? "已关闭" : "待支付"}</span>${x.status === "pending" && b.payment_enabled ? button("刷新", `refreshOrder('${x.id}')`, "light small") + button("继续支付", `retryPay('${x.id}')`, "light small") : ""}</div>`).join("") : empty("暂无购买记录")}</div></details><details class="billing-details"><summary>使用记录</summary><div class="card">${b.usage.length ? b.usage.map((x) => `<div class="row"><div class="row-main"><div class="row-title">${esc(x.description)}</div><div class="row-sub">${fmt(x.created)}${x.refunded ? ` · 已退还 ${x.refunded} ${x.kind === "minutes" ? "分钟" : "次"}` : ""}</div></div><span>−${x.amount} ${x.kind === "minutes" ? "分钟" : "次"}</span></div>`).join("") : empty("暂无使用记录")}</div></details><p class="module-note">实时字幕和完整转写分别消耗分钟；长会议纪要可能消耗多次 AI 额度。已开始处理后失败退还一半。</p>`;
}
async function openCheckout(plan) {
  state.plan = plan;
  await go("checkout");
}
async function checkout() {
  const b = await api("/api/billing"),
    p = b.plans[state.plan];
  if (!p) {
    await go("billing");
    return;
  }
  const subscription = p.kind === "subscription",
    duration = subscription
      ? `${p.months} 个自然月，按月发放`
      : "永久有效，不设到期日",
    monthly = subscription ? " / 月" : "";
  const starts = b.subscriptions
    .map((s) => s.subscription_end)
    .sort()
    .at(-1);
  $("#content").innerHTML =
    head(
      "CHECKOUT",
      "确认你的选择",
      "付款前，请核对额度、周期和生效方式。",
      button("返回套餐", "go('billing')"),
    ) +
    `<div class="detail-grid checkout-grid"><div class="card"><span class="pill">${subscription ? periodName(p.months) : "永久额度包"}</span><h2>${esc(p.name)}</h2><div class="row"><div class="row-main"><div class="row-title">录音转写</div><div class="row-sub">实时字幕与完整文件转写分别扣分钟</div></div><strong>${p.minutes} 分钟${monthly}</strong></div><div class="row"><div class="row-main"><div class="row-title">AI 额度</div><div class="row-sub">纪要、问答及修改建议，长会议按模型调用次数扣除</div></div><strong>${p.requests} 次${monthly}</strong></div><div class="row"><strong>有效期</strong><span class="row-main"></span><span>${duration}</span></div><div class="notice checkout-notice">${subscription ? `每月额度当期有效，不结转。${starts ? `已有订阅，新订阅预计在 ${fmt(starts)} 后生效，以付款后的实际生效时间为准。` : "支付成功后开始首个订阅周期。"}一次性付款，不自动续费。` : "支付成功后即到账，余量永久保留。有订阅时，先用订阅额度，再使用额度包。"}</div></div><aside class="card payment-card"><div class="eyebrow">ALIPAY CHECKOUT</div><h3>本次实付</h3><div class="price">¥${money(p.price)}</div><p class="subtitle">${subscription ? periodName(p.months) : "一次性购买"} · 支付宝支付</p><button class="btn full" ${b.payment_enabled ? "" : "disabled"} onclick="buy(state.plan)">${b.payment_sandbox ? "前往沙箱支付" : "确认并前往支付宝"}</button><p class="module-note">${b.payment_enabled ? "付款结果由服务端核实后发放权益。" : "当前商家收款暂不可用。"}</p></aside></div>`;
}

async function buy(plan) {
  try {
    const o = await api("/api/orders", { method: "POST", body: { plan } });
    window.location.assign(o.url);
  } catch (e) {
    toast(e.message);
  }
}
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
    await billing();
    toast(result.message);
  } catch (e) {
    toast(e.message);
  }
}
