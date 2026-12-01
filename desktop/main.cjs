const { app, BrowserWindow, dialog, session, shell, systemPreferences } = require("electron");
const path = require("node:path");

const site = "https://www.serendipity-lin.cn";
const offlinePage = path.join(__dirname, "offline.html");
let window;

function belongsToSite(address) {
  return URL.canParse(address) && new URL(address).origin === site;
}

function handleNavigation(event) {
  const address = event.url;
  if (belongsToSite(address)) return;
  event.preventDefault();
  if (!URL.canParse(address)) return;
  const url = new URL(address);
  if (url.protocol === "https:" && !url.username && !url.password &&
      (url.hostname === "openapi.alipay.com" || url.hostname === "openapi-sandbox.dl.alipaydev.com")) {
    shell.openExternal(url.href).catch(() => dialog.showErrorBox("支付宝", "无法打开系统浏览器"));
  }
}

function configurePermissions() {
  const web = session.defaultSession;
  web.setPermissionCheckHandler((contents, permission, origin, details) => {
    if (contents !== window?.webContents || !belongsToSite(origin)) return false;
    return permission === "clipboard-sanitized-write" ||
      (permission === "media" && details.mediaType !== "video");
  });
  web.setPermissionRequestHandler(async (contents, permission, respond, details) => {
    if (contents !== window?.webContents || !details.isMainFrame || !belongsToSite(details.requestingUrl)) return respond(false);
    if (permission === "clipboard-sanitized-write") return respond(true);
    if (permission !== "media" || details.mediaTypes?.length !== 1 || details.mediaTypes[0] !== "audio") return respond(false);
    try {
      const { response } = await dialog.showMessageBox(window, {
        type: "question", message: "允许使用麦克风录入会议吗？", buttons: ["允许", "取消"], cancelId: 1
      });
      const granted = response === 0 && (process.platform !== "darwin" || await systemPreferences.askForMediaAccess("microphone"));
      respond(granted && !contents.isDestroyed() && belongsToSite(contents.getURL()));
    } catch { respond(false); }
  });
}

function createWindow() {
  window = new BrowserWindow({
    width: 1280, height: 850, minWidth: 600, minHeight: 480, autoHideMenuBar: true,
    title: "EvidenceFlow", icon: path.join(__dirname, "assets/icon.png"),
    webPreferences: { sandbox: true, nodeIntegration: false, contextIsolation: true, webSecurity: true }
  });
  const contents = window.webContents;
  contents.on("will-navigate", handleNavigation);
  contents.on("will-redirect", (event) => {
    if (event.isMainFrame) handleNavigation(event);
  });
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  contents.on("did-fail-load", (_event, code, _description, url, mainFrame) => {
    if (mainFrame && code !== -3 && belongsToSite(url)) contents.loadFile(offlinePage);
  });
  window.on("closed", () => { window = null; });
  contents.loadURL(site).catch(() => {});
}

app.whenReady().then(() => {
  configurePermissions();
  createWindow();
  app.on("activate", () => { if (!window) createWindow(); });
});
app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
