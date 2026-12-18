const { app, BrowserWindow, Menu, dialog, shell, ipcMain, clipboard } = require("electron");
const path = require("path");
const fs = require("fs");
const { spawn } = require("child_process");
const net = require("net");
const log = require("electron-log");
const { autoUpdater } = require("electron-updater");

let backendProcess = null;
let backendPort = null;
let mainWindow = null;
let isQuitting = false;
let readyToExit = false;
let backendShutdownPromise = null;

const BACKEND_SHUTDOWN_TIMEOUT_MS = 8000;
const BACKEND_FORCE_KILL_DELAY_MS = 2000;
const UPDATE_SETTINGS_PATH = "/api/settings/auto-update";

const LOG_DIR = path.join(app.getPath("userData"), "logs");
const LOG_FILE = path.join(LOG_DIR, "s2rs-startup.log");
const MAX_LOG_LINES = 5000;

function ensureLogDir() {
  try {
    if (!fs.existsSync(LOG_DIR)) fs.mkdirSync(LOG_DIR, { recursive: true });
  } catch (e) {
    console.error("[S2RS] Cannot create log dir:", e);
  }
}

// Lines currently in LOG_FILE, counted once and then tracked in memory so a log
// call appends a line instead of re-reading and re-splitting the whole file.
let logLineCount = null;
const LOG_ROTATE_SLACK_LINES = 500;

function countLogLines() {
  try {
    return fs.readFileSync(LOG_FILE, "utf8").split("\n").filter(Boolean).length;
  } catch (e) {
    return 0;
  }
}

function rotateLog() {
  const lines = fs.readFileSync(LOG_FILE, "utf8").split("\n").filter(Boolean);
  if (lines.length > MAX_LOG_LINES) {
    fs.writeFileSync(LOG_FILE, lines.slice(-MAX_LOG_LINES).join("\n") + "\n");
    logLineCount = MAX_LOG_LINES;
  } else {
    logLineCount = lines.length;
  }
}

function writeLog(level, component, message, data = null) {
  ensureLogDir();
  const ts = new Date().toISOString();
  const entry = {
    ts,
    level,
    component,
    message,
    ...(data ? { data } : {}),
  };
  const line = JSON.stringify(entry) + "\n";
  try {
    if (logLineCount === null) logLineCount = countLogLines();
    fs.appendFileSync(LOG_FILE, line);
    logLineCount += 1;
    // Rotate: keep the last MAX_LOG_LINES, checked only after a small overshoot.
    if (logLineCount > MAX_LOG_LINES + LOG_ROTATE_SLACK_LINES) rotateLog();
  } catch (e) {
    console.error("[S2RS] Log write failed:", e);
  }
  const prefix = `[${ts}] [${level}] [${component}]`;
  if (level === "ERROR") {
    console.error(prefix, message, data || "");
  } else {
    console.log(prefix, message, data || "");
  }
}

function logInfo(component, message, data)  { writeLog("INFO",  component, message, data); }
function logWarn(component, message, data) { writeLog("WARN",  component, message, data); }
function logError(component, message, data) { writeLog("ERROR", component, message, data); }
function logDebug(component, message, data) { writeLog("DEBUG", component, message, data); }

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", (e) => {
      logError("NET", "getFreePort failed", { error: e.message });
      reject(e);
    });
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      srv.close(() => {
        logInfo("NET", `Port selected: ${port}`, { port });
        resolve(port);
      });
    });
  });
}

// Folders the packaged app may import Cluster Reports from when the user has not
// set S2RS_IMPORT_ALLOWED_PATHS. Only these user folders are included: the home
// directory itself, ~/.ssh, ~/.aws, ~/Library, and system paths are never added.
const DEFAULT_IMPORT_FOLDERS = ["downloads", "desktop", "documents"];

/**
 * Returns the value for S2RS_IMPORT_ALLOWED_PATHS. An explicit, non-empty value
 * in processEnv wins. Otherwise the default folders are joined with path.delimiter.
 * getPath is injected (app.getPath in production) so the default is testable.
 */
function resolveImportAllowedPaths(processEnv, getPath) {
  const explicit = processEnv.S2RS_IMPORT_ALLOWED_PATHS;
  if (explicit && explicit.trim()) return explicit;
  return DEFAULT_IMPORT_FOLDERS.map((name) => getPath(name))
    .filter(Boolean)
    .join(path.delimiter);
}

function formatBackendExit(proc) {
  if (!proc) return null;
  const code = proc.exitCode;
  const signal = proc.signalCode;
  const errMsg = proc._s2rsSpawnError || null;
  if (code === null && signal === null && !proc._s2rsExited && !errMsg) {
    return null;
  }
  const parts = [];
  if (code !== null && code !== undefined) parts.push(`code ${code}`);
  if (signal) parts.push(`signal ${signal}`);
  if (errMsg) parts.push(`error: ${errMsg}`);
  return parts.length ? parts.join(", ") : "exited";
}

async function waitForHealthy(baseUrl, timeoutMs, proc = backendProcess) {
  const start = Date.now();
  const url = new URL(baseUrl);
  const host = url.hostname;
  const port = parseInt(url.port || (url.protocol === "https:" ? 443 : 80), 10);
  logInfo("BACKEND", `Waiting for backend to bind port ${port} (timeout ${timeoutMs}ms)`);

  let cleanupExitWatch = () => {};
  const exitPromise = proc
    ? new Promise((resolve) => {
        if (formatBackendExit(proc)) {
          resolve("exited");
          return;
        }
        const onDone = () => {
          cleanupExitWatch();
          resolve("exited");
        };
        cleanupExitWatch = () => {
          proc.removeListener("exit", onDone);
          proc.removeListener("error", onDone);
        };
        proc.once("exit", onDone);
        proc.once("error", onDone);
      })
    : null;

  try {
    while (Date.now() - start < timeoutMs) {
      const exitDetail = formatBackendExit(proc);
      if (exitDetail) {
        logError("BACKEND", "Backend exited before becoming healthy", {
          detail: exitDetail,
          code: proc.exitCode,
          signal: proc.signalCode,
          error: proc._s2rsSpawnError || null,
          elapsedMs: Date.now() - start,
          host,
          port,
        });
        return false;
      }

      const probePromise = new Promise((resolve) => {
        const sock = net.connect(port, host, () => {
          sock.once("end", () => {});
          sock.destroy();
          resolve(true);
        });
        sock.on("error", () => { resolve(false); });
        sock.setTimeout(500, () => { try { sock.destroy(); } catch (_) {} resolve(false); });
      });

      const probeResult = exitPromise
        ? await Promise.race([probePromise, exitPromise])
        : await probePromise;

      if (probeResult === "exited") {
        const detail = formatBackendExit(proc);
        logError("BACKEND", "Backend exited while waiting for health check", {
          detail,
          code: proc ? proc.exitCode : null,
          signal: proc ? proc.signalCode : null,
          error: proc ? (proc._s2rsSpawnError || null) : null,
          elapsedMs: Date.now() - start,
          host,
          port,
        });
        return false;
      }

      if (probeResult === true) {
        logInfo("BACKEND", `Backend port ${port} is open`, { host, port, elapsedMs: Date.now() - start });
        return true;
      }

      const delayPromise = new Promise((r) => setTimeout(r, 500));
      if (exitPromise) {
        const waitResult = await Promise.race([delayPromise, exitPromise]);
        if (waitResult === "exited") {
          const detail = formatBackendExit(proc);
          logError("BACKEND", "Backend exited while polling health check", {
            detail,
            code: proc ? proc.exitCode : null,
            signal: proc ? proc.signalCode : null,
            error: proc ? (proc._s2rsSpawnError || null) : null,
            elapsedMs: Date.now() - start,
            host,
            port,
          });
          return false;
        }
      } else {
        await delayPromise;
      }
    }

    logError("BACKEND", "Backend port never opened", { timeout: timeoutMs, host, port });
    return false;
  } finally {
    cleanupExitWatch();
  }
}

function startBackend(port) {
  const resources = process.resourcesPath || app.getAppPath();
  const backendDir = path.join(resources, "backend");
  const uiDir = path.join(resources, "ui");

  const exeName = process.platform === "win32" ? "s2rs-backend.exe" : "s2rs-backend";
  const exePath = path.join(backendDir, exeName);

  logInfo("BACKEND", "Checking backend binary", { exePath, resources, backendDir });

  // Verify binary exists and is executable
  if (!fs.existsSync(exePath)) {
    logError("BACKEND", "Backend binary not found!", { exePath, backendDir });
    // List what IS in the backend directory
    let contents = [];
    try { contents = fs.readdirSync(backendDir); } catch (e) {}
    logError("BACKEND", "Backend dir contents", { contents, backendDir });
    throw new Error(`Backend binary not found: ${exePath}`);
  }

  const stat = fs.statSync(exePath);
  logInfo("BACKEND", "Binary stat", {
    size: stat.size,
    mode: stat.mode.toString(8),
    isFile: stat.isFile(),
  });

  if (!(stat.mode & 0o100)) {
    logWarn("BACKEND", "Binary lacks execute permission — patching", {
      mode: stat.mode.toString(8),
    });
    try {
      fs.chmodSync(exePath, 0o755);
      logInfo("BACKEND", "Binary chmod 755 applied");
    } catch (e) {
      logError("BACKEND", "Failed to chmod binary", { error: e.message });
    }
  }

  const env = {
    ...process.env,
    S2RS_HOST: "127.0.0.1",
    S2RS_PORT: String(port),
    S2RS_UI_DIR: uiDir,
    STORAGE_BACKEND: "local",
    S2RS_ENABLE_CLOUD_EXTENSIONS: "1",
    S2RS_ENVIRONMENT: app.isPackaged ? "production" : "development",
    S2RS_LOG_LEVEL: "info",
    S2RS_IMPORT_ALLOWED_PATHS: resolveImportAllowedPaths(process.env, (name) => app.getPath(name)),
  };

  logInfo("BACKEND", `Spawning backend process`, { exePath, env: { ...env, PATH: "[redacted]" } });

  const proc = spawn(exePath, [], {
    env,
    stdio: ["pipe", "pipe", "pipe"],
    detached: process.platform !== "win32",
    windowsHide: true,
  });
  backendProcess = proc;

  let stderrBuffer = "";
  proc.stdout.on("data", (d) => {
    const lines = d.toString().trim().split("\n");
    lines.forEach((l) => { if (l) logInfo("BACKEND_STDOUT", l); });
  });
  proc.stderr.on("data", (d) => {
    stderrBuffer += d.toString();
  });
  proc.on("exit", (code, signal) => {
    proc._s2rsExited = true;
    logInfo("BACKEND", `Backend exited`, { code, signal });
    if (stderrBuffer) {
      logWarn("BACKEND_STDERR", "Backend stderr on exit", { stderr: stderrBuffer.trim() });
      stderrBuffer = "";
    }
  });
  proc.on("error", (e) => {
    proc._s2rsSpawnError = e.message;
    proc._s2rsExited = true;
    logError("BACKEND", "Backend spawn error", { error: e.message, code: e.code });
  });

  // Log env vars that matter (redact sensitive)
  logInfo("BACKEND", "Backend started with env", {
    S2RS_HOST: env.S2RS_HOST,
    S2RS_PORT: env.S2RS_PORT,
    STORAGE_BACKEND: env.STORAGE_BACKEND,
    packaged: app.isPackaged,
  });

  return port;
}

function normalizeWindowZoom(win) {
  if (!win || win.isDestroyed()) return;
  try {
    win.webContents.setZoomFactor(1);
    win.webContents.setZoomLevel(0);
    logInfo("UI", "Normalized window zoom to 100%");
  } catch (e) {
    logWarn("UI", "Failed to normalize window zoom", { error: e.message });
  }
}

async function requestBackendShutdown(port) {
  if (!port) return false;
  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    const response = await fetch(`http://127.0.0.1:${port}/api/shutdown`, {
      method: "POST",
      signal: controller.signal,
    });
    clearTimeout(timeout);
    return response.ok;
  } catch (e) {
    logWarn("BACKEND", "Graceful shutdown request failed", { error: e.message });
    return false;
  }
}

function waitForBackendExit(proc, timeoutMs) {
  return new Promise((resolve) => {
    if (!proc || proc.exitCode !== null || proc.signalCode !== null || proc._s2rsExited) {
      resolve(true);
      return;
    }
    const onExit = () => {
      clearTimeout(timer);
      resolve(true);
    };
    const timer = setTimeout(() => {
      proc.removeListener("exit", onExit);
      resolve(proc.exitCode !== null || proc.signalCode !== null || Boolean(proc._s2rsExited));
    }, timeoutMs);
    proc.once("exit", onExit);
  });
}

function signalBackendTree(proc, signal) {
  if (!proc || !proc.pid) return;
  if (process.platform === "win32") {
    try {
      if (signal === "SIGKILL") {
        const { execFileSync } = require("child_process");
        execFileSync("taskkill", ["/pid", String(proc.pid), "/T", "/F"], { stdio: "ignore" });
        return;
      }
    } catch (e) {
      logWarn("BACKEND", "taskkill failed; falling back to proc.kill", { error: e.message });
    }
    proc.kill();
    return;
  }
  // On POSIX, startBackend spawns with detached: true so proc.pid leads its own
  // process group (PyInstaller bootloader + Python child + isolated parsers).
  try {
    process.kill(-proc.pid, signal);
  } catch (e) {
    if (e && e.code === "ESRCH") {
      try { proc.kill(signal); } catch (_) {}
      return;
    }
    logWarn("BACKEND", `Process-group ${signal} failed; falling back to direct kill`, {
      pid: proc.pid,
      error: e.message,
    });
    try {
      proc.kill(signal);
    } catch (_) {}
  }
}

async function stopBackend({ force = false } = {}) {
  if (backendShutdownPromise) {
    return backendShutdownPromise;
  }

  backendShutdownPromise = (async () => {
    const proc = backendProcess;
    if (!proc || proc.exitCode !== null || proc.signalCode !== null || proc._s2rsExited) {
      backendProcess = null;
      return;
    }

    logInfo("BACKEND", "Stopping backend process", { pid: proc.pid, port: backendPort });

    let shutdownRequested = false;
    if (!force && backendPort) {
      shutdownRequested = await requestBackendShutdown(backendPort);
    }

    let exited = shutdownRequested
      ? await waitForBackendExit(proc, BACKEND_SHUTDOWN_TIMEOUT_MS)
      : (proc.exitCode !== null || proc.signalCode !== null || Boolean(proc._s2rsExited));
    if (!exited && proc.exitCode === null) {
      logWarn("BACKEND", "Sending SIGTERM to backend process group", { shutdownRequested, force });
      try {
        signalBackendTree(proc, "SIGTERM");
      } catch (e) {
        logWarn("BACKEND", "Failed to send SIGTERM", { error: e.message });
      }
      exited = await waitForBackendExit(proc, BACKEND_FORCE_KILL_DELAY_MS);
    }

    if (!exited && proc.exitCode === null) {
      logWarn("BACKEND", "Force-killing backend process group");
      try {
        signalBackendTree(proc, "SIGKILL");
      } catch (e) {
        logWarn("BACKEND", "Failed to force-kill backend", { error: e.message });
      }
      await waitForBackendExit(proc, 1000);
    }

    backendProcess = null;
    logInfo("BACKEND", "Backend stopped");
  })();

  try {
    await backendShutdownPromise;
  } finally {
    backendShutdownPromise = null;
  }
}

async function createWindow(port) {
  const baseUrl = `http://127.0.0.1:${port}`;
  logInfo("UI", "Creating BrowserWindow");

  const win = new BrowserWindow({
    width: 1280,
    height: 800,
    // DESIGN.md canvas colour: avoids a white flash while the backend starts.
    backgroundColor: "#050507",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webviewTag: false,
      allowRunningInsecureContent: false,
      enableWebSQL: false,
      devTools: !app.isPackaged,
    },
  });

  normalizeWindowZoom(win);
  attachContextMenu(win);
  logInfo("UI", "BrowserWindow created", { width: 1280, height: 800 });

  // Sandboxed Chromium often blocks Clipboard API; allow sanitized write/read
  // as a belt-and-suspenders complement to the s2rs:clipboard-* IPC bridge.
  win.webContents.session.setPermissionRequestHandler((_wc, permission, callback) => {
    let trustedOrigin = false;
    try {
      trustedOrigin = new URL(_wc.getURL()).origin === `http://127.0.0.1:${port}`;
    } catch {
      trustedOrigin = false;
    }
    if (trustedOrigin && permission === "clipboard-sanitized-write") {
      callback(true);
      return;
    }
    callback(false);
  });

  win.webContents.on("will-navigate", (event, url) => {
    try {
      const parsed = new URL(url);
      if (parsed.origin !== `http://127.0.0.1:${port}`) {
        logWarn("NAV", "External navigation blocked", { url });
        event.preventDefault();
        if (parsed.protocol === "https:" || parsed.protocol === "http:") {
          shell.openExternal(url);
        }
      }
    } catch {
      event.preventDefault();
      logWarn("NAV", "Navigation blocked (parse error)", { url });
    }
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        if (parsed.origin !== `http://127.0.0.1:${port}`) {
          logInfo("WINDOW_OPEN", "Opening external URL", { url });
          shell.openExternal(url);
        }
      } else {
        logWarn("WINDOW_OPEN", "Blocked non-http(s) URL", { url, protocol: parsed.protocol });
      }
    } catch {
      logWarn("WINDOW_OPEN", "Blocked unknown URL", { url });
    }
    return { action: "deny" };
  });

  win.webContents.on("did-fail-load", (event, errorCode, errorDescription) => {
    logError("UI", "Page failed to load", { errorCode, errorDescription });
  });

  win.webContents.on("did-finish-load", () => {
    // Chromium can persist per-origin zoom levels; always reopen dashboard at 100%.
    normalizeWindowZoom(win);
  });

  win.webContents.on("render-process-gone", (event, details) => {
    logError("UI", "Renderer process gone", details);
  });

  win.webContents.on("crashed", () => {
    logError("UI", "Renderer crashed!");
  });

  const loadUrl = `${baseUrl}/ui/`;
  logInfo("UI", `Loading URL: ${loadUrl}`);

  const healthy = await waitForHealthy(baseUrl, 40000);
  if (!healthy) {
    const exitDetail = formatBackendExit(backendProcess);
    logError("UI", "Cannot load UI — backend health check failed", { baseUrl, exitDetail });
    if (!win.isDestroyed()) {
      win.destroy();
    }
    throw new Error(
      exitDetail
        ? `Backend exited prematurely (${exitDetail}) before opening ${baseUrl}`
        : `Backend never became healthy at ${baseUrl}`
    );
  }

  await win.loadURL(loadUrl);
  logInfo("UI", "UI loaded successfully");
  mainWindow = win;
  win.on("closed", () => {
    if (mainWindow === win) {
      mainWindow = null;
    }
  });
}

async function bootstrap() {
  logInfo("APP", "Bootstrap starting", {
    version: app.getVersion(),
    platform: process.platform,
    arch: process.arch,
    runningUnderTranslation: Boolean(app.runningUnderARM64Translation),
    resourcesPath: process.resourcesPath,
    packaged: app.isPackaged,
  });

  if (process.platform === "darwin" && app.runningUnderARM64Translation) {
    logWarn("APP", "Running under Rosetta 2 translation; install the native build for this Mac", {
      arch: process.arch,
    });
  }

  const port = await getFreePort();
  backendPort = port;
  startBackend(port);

  try {
    await createWindow(port);
    await checkForUpdatesOnStartup();
  } catch (e) {
    logError("APP", "Bootstrap failed", { error: e.message, stack: e.stack });
    throw e;
  }

  logInfo("APP", "Bootstrap complete");
}

function sendUpdaterEvent(channel, payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send(channel, payload);
  }
}

function envFlag(name) {
  return ["1", "true", "yes", "on"].includes(
    String(process.env[name] || "").trim().toLowerCase()
  );
}

async function readAutoUpdateSetting() {
  if (envFlag("S2RS_DISABLE_AUTO_UPDATE")) return false;
  if (envFlag("S2RS_ENABLE_AUTO_UPDATE")) return true;
  if (!backendPort) return false;
  const response = await fetch(`http://127.0.0.1:${backendPort}${UPDATE_SETTINGS_PATH}`);
  if (!response.ok) throw new Error(`Settings request failed (${response.status})`);
  return Boolean((await response.json()).enabled);
}

async function writeAutoUpdateSetting(enabled) {
  if (typeof enabled !== "boolean") throw new Error("enabled must be a boolean");
  if (envFlag("S2RS_DISABLE_AUTO_UPDATE")) {
    return { enabled: false, forcedDisabled: true };
  }
  if (!backendPort) throw new Error("Backend is not ready");
  const response = await fetch(`http://127.0.0.1:${backendPort}${UPDATE_SETTINGS_PATH}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  if (!response.ok) throw new Error(`Settings update failed (${response.status})`);
  return response.json();
}

async function checkForUpdatesOnStartup() {
  if (!app.isPackaged) {
    logInfo("UPDATER", "Skipping startup update check in development mode");
    return;
  }
  try {
    if (!(await readAutoUpdateSetting())) {
      logInfo("UPDATER", "Startup update check disabled by local preference");
      return;
    }
    await autoUpdater.checkForUpdates();
  } catch (e) {
    logWarn("UPDATER", "Startup update check failed", { error: e.message });
    sendUpdaterEvent("s2rs:updater:error", { message: e.message });
  }
}

async function installDownloadedUpdate() {
  isQuitting = true;
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.hide();
  await stopBackend();
  readyToExit = true;
  autoUpdater.quitAndInstall(false, true);
}

function setupUpdater() {
  autoUpdater.logger = log;
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.allowDowngrade = false;

  autoUpdater.on("checking-for-update", () => {
    logInfo("UPDATER", "Checking for updates");
    sendUpdaterEvent("s2rs:updater:checking", {});
  });
  autoUpdater.on("update-available", (info) => {
    logInfo("UPDATER", "Update available", { version: info.version });
    sendUpdaterEvent("s2rs:updater:available", {
      version: info.version,
      releaseNotes: info.releaseNotes || null,
      releaseDate: info.releaseDate || null,
    });
  });
  autoUpdater.on("update-not-available", (info) => {
    logInfo("UPDATER", "No update available", { version: info.version });
    sendUpdaterEvent("s2rs:updater:not-available", { version: info.version });
  });
  autoUpdater.on("download-progress", (progress) => {
    sendUpdaterEvent("s2rs:updater:progress", {
      percent: Math.round(progress.percent),
      transferred: progress.transferred,
      total: progress.total,
    });
  });
  autoUpdater.on("update-downloaded", (info) => {
    logInfo("UPDATER", "Update downloaded", { version: info.version });
    sendUpdaterEvent("s2rs:updater:downloaded", {
      version: info.version,
      releaseNotes: info.releaseNotes || null,
    });
  });
  autoUpdater.on("error", (err) => {
    logError("UPDATER", "Update error", { error: err.message });
    sendUpdaterEvent("s2rs:updater:error", { message: err.message });
  });

  ipcMain.handle("s2rs:updater:get-enabled", async () => ({ enabled: await readAutoUpdateSetting() }));
  ipcMain.handle("s2rs:updater:set-enabled", async (_event, enabled) => writeAutoUpdateSetting(enabled));
  ipcMain.handle("s2rs:updater:check", async () => {
    if (!app.isPackaged) return { status: "skipped-development" };
    await autoUpdater.checkForUpdates();
    return { status: "ok" };
  });
  ipcMain.handle("s2rs:updater:download", async () => {
    await autoUpdater.downloadUpdate();
    return { status: "downloading" };
  });
  ipcMain.handle("s2rs:updater:install", async () => {
    await installDownloadedUpdate();
    return { status: "installing" };
  });
}

function installUpdatePackage() {
  logInfo("MENU", "Opening update package dialog");
  dialog
    .showOpenDialog({
      title: "Select Update Package",
      properties: ["openFile"],
    })
    .then((result) => {
      if (result.canceled) return;
      const fp = result.filePaths && result.filePaths[0];
      if (!fp) return;
      logInfo("MENU", "Opening update package", { fp });
      shell.openPath(fp);
    })
    .catch((e) => {
      logError("MENU", "Install update dialog error", { error: e.message });
    });
}

function showOpenLogFile() {
  ensureLogDir();
  logInfo("MENU", "Opening log file", { LOG_FILE });
  shell.showItemInFolder(LOG_FILE);
}

function sanitizeGleanFilename(name) {
  const base = path.basename(String(name || "s2rs-incident-packet.md"));
  const cleaned = base.replace(/[^a-zA-Z0-9._-]/g, "_");
  if (!cleaned || cleaned === "." || cleaned === "..") {
    return "s2rs-incident-packet.md";
  }
  return cleaned.endsWith(".md") ? cleaned : `${cleaned}.md`;
}

function openGleanApp() {
  return new Promise((resolve) => {
    if (process.platform === "darwin") {
      const child = spawn("open", ["-a", "Glean"], { stdio: "ignore" });
      child.on("error", () => resolve(false));
      child.on("exit", (code) => resolve(code === 0));
      return;
    }
    shell
      .openExternal("https://app.glean.com/chat")
      .then(() => resolve(true))
      .catch(() => resolve(false));
  });
}

function setupGleanHandoffIpc() {
  ipcMain.handle("s2rs:glean-handoff", async (_event, payload = {}) => {
    const filename = sanitizeGleanFilename(payload.filename);
    const markdown = String(payload.markdown || "");
    const prompt = String(payload.prompt || "");
    const downloads = app.getPath("downloads");
    const target = path.join(downloads, filename);

    await fs.promises.writeFile(target, markdown, "utf8");
    if (prompt) {
      clipboard.writeText(prompt);
    }
    shell.showItemInFolder(target);

    let gleanOpened = await openGleanApp();
    if (!gleanOpened) {
      try {
        await shell.openExternal("https://app.glean.com/chat");
        gleanOpened = true;
      } catch (err) {
        logWarn("GLEAN", "Failed to open Glean web fallback", { error: err.message });
        gleanOpened = false;
      }
    }

    logInfo("GLEAN", "Handoff complete", { target, gleanOpened });
    return { saved_path: target, glean_opened: gleanOpened };
  });
}

function setupClipboardIpc() {
  ipcMain.handle("s2rs:clipboard-write", (_event, text) => {
    clipboard.writeText(String(text ?? ""));
    return true;
  });
  ipcMain.handle("s2rs:clipboard-read", () => clipboard.readText());
}

function attachContextMenu(win) {
  win.webContents.on("context-menu", (_event, params) => {
    const template = [
      { role: "cut", enabled: params.editFlags.canCut },
      { role: "copy", enabled: params.editFlags.canCopy },
      { role: "paste", enabled: params.editFlags.canPaste },
      { type: "separator" },
      { role: "selectAll", enabled: params.editFlags.canSelectAll },
    ];
    Menu.buildFromTemplate(template).popup({ window: win });
  });
}

function setupMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac
      ? [
          {
            label: app.name,
            submenu: [
              { role: "about" },
              { type: "separator" },
              { role: "services" },
              { type: "separator" },
              { role: "hide" },
              { role: "hideOthers" },
              { role: "unhide" },
              { type: "separator" },
              { role: "quit" },
            ],
          },
        ]
      : []),
    {
      label: "File",
      submenu: [
        { label: "Install Update Package", click: installUpdatePackage },
        { type: "separator" },
        { label: "Show Log File", click: showOpenLogFile },
        { type: "separator" },
        isMac ? { role: "close" } : { role: "quit" },
      ],
    },
    {
      label: "Edit",
      submenu: [
        { role: "undo" },
        { role: "redo" },
        { type: "separator" },
        { role: "cut" },
        { role: "copy" },
        { role: "paste" },
        ...(isMac ? [{ role: "pasteAndMatchStyle" }, { role: "delete" }] : []),
        { type: "separator" },
        { role: "selectAll" },
      ],
    },
    {
      label: "View",
      submenu: [
        { role: "reload" },
        { role: "toggleDevTools" },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ── Global exception handlers ────────────────────────────────────────────

process.on("uncaughtException", (e) => {
  logError("PROCESS", "Uncaught exception", { error: e.message, stack: e.stack });
  if (app.isReady()) {
    dialog.showErrorBox("S2 Report Sniffer — Error", e.message);
  }
});

process.on("unhandledRejection", (reason) => {
  const msg = reason instanceof Error ? reason.message : String(reason);
  const stack = reason instanceof Error ? reason.stack : null;
  logError("PROCESS", "Unhandled rejection", { reason: msg, stack });
});

// ── App lifecycle ──────────────────────────────────────────────────────────

function handleProcessSignal(signal) {
  logInfo("APP", `Received ${signal}`);
  if (!isQuitting) {
    app.quit();
  }
}

process.on("SIGTERM", () => handleProcessSignal("SIGTERM"));
process.on("SIGINT", () => handleProcessSignal("SIGINT"));

app.whenReady().then(() => {
  logInfo("APP", "Electron app ready", {
    version: app.getVersion(),
    args: process.argv,
  });

  setupMenu();
  setupGleanHandoffIpc();
  setupClipboardIpc();
  setupUpdater();

  bootstrap().catch((e) => {
    logError("APP", "Bootstrap error", { error: e.message, stack: e.stack });
    if (app.isReady()) {
      dialog.showErrorBox(
        "S2 Report Sniffer — Startup Failed",
        `The app could not start:\n\n${e.message}\n\nCheck the log file for details.`
      );
    }
    app.quit();
  });
});

app.on("before-quit", (event) => {
  if (readyToExit) {
    return;
  }
  event.preventDefault();
  if (isQuitting) {
    logInfo("APP", "before-quit — shutdown already in progress, waiting for backend");
    return;
  }
  isQuitting = true;
  logInfo("APP", "before-quit — initiating graceful shutdown");

  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.close();
  }

  stopBackend()
    .catch((e) => {
      logWarn("APP", "Graceful backend shutdown failed", { error: e.message });
    })
    .finally(() => {
      readyToExit = true;
      app.exit(0);
    });
});

app.on("window-all-closed", () => {
  logInfo("APP", "All windows closed");
  if (process.platform === "darwin") {
    stopBackend().catch((e) => {
      logWarn("APP", "Failed to stop backend after window close", { error: e.message });
    });
    return;
  }
  app.quit();
});

app.on("activate", () => {
  logInfo("APP", "App activated");
  if (BrowserWindow.getAllWindows().length === 0) {
    bootstrap().catch((e) => logError("APP", "Re-activate bootstrap failed", { error: e.message }));
  }
});

app.on("will-quit", () => {
  logInfo("APP", "App will quit");
});

app.on("quit", () => {
  logInfo("APP", "App quit");
});

if (typeof module !== "undefined") {
  module.exports = {
    formatBackendExit,
    resolveImportAllowedPaths,
    waitForHealthy,
    waitForBackendExit,
    signalBackendTree,
    stopBackend,
    writeLog,
    _setTestState: (overrides = {}) => {
      if ("backendProcess" in overrides) backendProcess = overrides.backendProcess;
      if ("backendPort" in overrides) backendPort = overrides.backendPort;
      if ("mainWindow" in overrides) mainWindow = overrides.mainWindow;
      if ("isQuitting" in overrides) isQuitting = overrides.isQuitting;
      if ("readyToExit" in overrides) readyToExit = overrides.readyToExit;
    },
    _getTestState: () => ({
      backendProcess,
      backendPort,
      mainWindow,
      isQuitting,
      readyToExit,
      backendShutdownPromise,
      logFile: LOG_FILE,
    }),
  };
}
