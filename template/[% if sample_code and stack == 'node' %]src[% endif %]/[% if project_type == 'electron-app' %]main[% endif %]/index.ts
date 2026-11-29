// The entry of the main process, which only Electron runs: the E2E test covers it,
// the unit tests cover startApp with fakes of Electron.
import path from "node:path";
import { fileURLToPath } from "node:url";
import { app, BrowserWindow, ipcMain, net, protocol, session } from "electron";
import updater from "electron-updater";
import { startApp } from "./app.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
startApp(
  {
    app,
    BrowserWindow,
    ipcMain,
    net,
    protocol,
    session,
    autoUpdater: updater.autoUpdater,
  },
  {
    renderer: path.join(here, "..", "renderer"),
    preload: path.join(here, "..", "preload", "index.cjs"),
  },
);
