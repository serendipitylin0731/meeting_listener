// Presentation and navigation for the Android client. The API and meeting actions are shared.
function mobileShell() {
  const tabs = [
    ["home", "mic", "录音", ["home"]],
    ["meetings", "file", "会议", ["meetings", "meeting", "recording"]],
    ["friends", "friends", "好友", ["friends", "friendShare"]],
    ["billing", "settings", "设置", ["billing", "admin", "checkout", "purchaseHistory", "usageHistory"]],
  ];
  app.innerHTML = `<main class="phone-content" id="content"></main><nav class="phone-nav" aria-label="底部导航">${tabs.map(([page, glyph, label, pages]) => `<button ${pages.includes(state.page) ? 'aria-current="page"' : ''} onclick="mobileTab('${page}')"><span>${icon(glyph)}</span>${label}</button>`).join("")}</nav>`;
}
function mobileTab(page) {
  if (page === "friends" && !state.live && !state.startingLive) state.friendUid = null;
  return go(page);
}
function mobileContacts() {
  state.friendUid = null;
  return go("friends");
}
function mobileAuth() {
  const login = state.auth === "login";
  return `<main class="phone-auth"><div class="auth-emblem"><img src="/static/logo.svg" alt=""></div><h1>会议录音助手</h1>
    <div class="auth-switch">${["login","register"].map((mode,i)=>`<button aria-pressed="${state.auth===mode}" onclick="state.auth='${mode}';showAuth()">${i?"注册":"登录"}</button>`).join("")}</div>
    <form id="authForm">${login ? "" : field("昵称","name","你的昵称")}${field("邮箱","email","you@example.com","email")}
    <div class="field"><label for="phonePassword">密码</label><input id="phonePassword" type="password" name="password" minlength="8" required autocomplete="${login?'current-password':'new-password'}" placeholder="至少 8 位"></div>
    <button class="btn full">${login?"登录":"创建账号"}</button></form><button class="link" onclick="enterShare()">使用会议分享码</button></main>`;
}
function mobileHome(meetings) {
  const wave = [7,12,21,13,27,40,23,12,33,49,31,20,36,51,23,12,26,39,18,10,20,8];
  $("#content").innerHTML = `<h1>录音</h1>
    <div class="capture-pad"><div class="capture-wave" aria-hidden="true">${wave.map(h=>`<i style="height:${h}px"></i>`).join("")}</div>
    <button class="capture-mic" aria-label="开始实时录入" onclick="newLiveMeeting()">${icon("mic",32)}</button><strong>实时录入</strong><small>请先征得参会者同意</small></div>
    <input hidden multiple type="file" id="homeAudio" accept="audio/*,video/*" onchange="uploadFromHome(this.files)">
    <button class="phone-row upload-row" id="homeUploadButton" onclick="$('#homeAudio').click()"><b>${icon("upload")}</b><span><strong>导入录音</strong><small>支持多选 · 每条最大 100 MB</small></span>${icon("chevron",17)}</button>
    <section class="phone-recents"><div class="section-head"><h2>最近会议</h2><button class="link" onclick="go('meetings')">查看全部</button></div>
    <div class="card meeting-list">${meetings.length ? meetings.slice(0,4).map(meetingRow).join("") : empty("还没有会议录音")}</div></section>`;
}
function mobileLibraryHeading() {
  return `<h1>会议</h1><div class="library-actions">${button(icon("plus",18)+"新建会议","newMeeting()","")}${button("打开分享码","enterShare()")}</div>`;
}
function mobileMenu(label, actions) {
  return `<details class="phone-menu"><summary>${label}${icon("chevron",14)}</summary><div onclick="this.closest('details').open=false">${actions}</div></details>`;
}
function mobileIdentity() {
  return `${profileAvatar(state.user)}<span><strong>${esc(state.user.name)}</strong><small>UID · ${esc(state.user.uid)}</small></span>${icon("chevron",18)}`;
}
function mobileSettings() {
  $("#content").innerHTML = `<h1>设置</h1><section class="phone-settings">
    <button class="phone-row" id="mobileProfile" aria-label="编辑个人资料" onclick="accountMenu()">${mobileIdentity()}</button>
    <div class="settings-line"><strong>${icon("sun",18)}外观</strong>${themeControl()}</div>
    ${state.user.developer ? `<button class="settings-line" onclick="go('admin')"><strong>${icon("friends",18)}用户管理</strong>${icon("chevron",16)}</button>` : ""}
    </section><div id="phoneBalances"></div>`;
  return $("#phoneBalances");
}
function mobileBack() {
  const overlay = document.querySelector(".modal-wrap");
  if (overlay) { overlay.remove(); return true; }
  const open = document.querySelector("details[open]");
  if (open) { open.open = false; return true; }
  if (state.chatOpen && $(".qa-drawer.is-open")) { toggleChat(); return true; }
  if (state.live || state.startingLive) { toast("请先结束录音"); return true; }
  if (state.shared && !state.shared.direct) {
    if (state.sharedRecording) openSharedRecording(null);
    else location.assign(location.pathname);
    return true;
  }
  switch (state.page) {
    case "recording": backToMeeting(); break;
    case "meeting": goRecords(); break;
    case "friendShare": backToFriends(); break;
    case "friends": if (state.friendUid) mobileContacts(); else go("home"); break;
    case "checkout": case "purchaseHistory": case "usageHistory": case "admin": go("billing"); break;
    case "home": return false;
    default: if (!state.user) return false; go("home");
  }
  return true;
}
// A bank return can arrive in a separate browser from the Android WebView.
// Retain the order in the merchant session and reconcile when the user returns.
function mobileCashierWindow() {
  if (navigator.userAgent.includes("EvidenceFlowAndroid/")) return null;
  const tab = window.open("about:blank", "_blank");
  if (tab) tab.opener = null;
  return tab;
}
function mobileCheckout(order, tab) {
  sessionStorage.setItem("ef_mobile_order", JSON.stringify([state.user.id, order.id]));
  if (tab && !tab.closed) tab.location.replace(order.url);
  else location.assign(order.url);
}
let reconcilingOrder = false;
async function mobileRestoreOrder() {
  if (reconcilingOrder || !state.user) return;
  let entry;
  try { entry = JSON.parse(sessionStorage.getItem("ef_mobile_order")); } catch { return; }
  if (!Array.isArray(entry) || entry[0] !== state.user.id || !/^[a-f0-9]{32}$/.test(entry[1])) return;
  reconcilingOrder = true;
  try {
    const result = await api("/api/orders/"+entry[1]+"/refresh",{method:"POST"});
    if (result.status === "paid" || result.status === "closed") {
      sessionStorage.removeItem("ef_mobile_order");
      if (state.page === "checkout") await go("billing");
      else if (state.page === "billing") await billing();
      else if (state.page === "purchaseHistory") await purchaseHistory();
      toast(result.message);
    }
  } catch { /* The purchase history also offers an explicit refresh. */ }
  finally { reconcilingOrder = false; }
}
window.addEventListener("pageshow", () => mobileRestoreOrder());
document.addEventListener("visibilitychange", () => { if (!document.hidden) mobileRestoreOrder(); });

window.addEventListener("focus", () => mobileRestoreOrder());

let captureLock;
async function mobileKeepScreen() {
  const recording = state.live;
  if (!recording || document.hidden || captureLock || !navigator.wakeLock) return;
  try {
    const lock = await navigator.wakeLock.request("screen");
    if (state.live !== recording) { await lock.release(); return; }
    captureLock = lock;
    lock.addEventListener("release", () => { if (captureLock === lock) captureLock = null; });
  } catch { /* Recording remains available when the OS declines a screen lock. */ }
}
function mobileReleaseScreen() {
  captureLock?.release().catch(() => {});
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) mobileKeepScreen(); });
