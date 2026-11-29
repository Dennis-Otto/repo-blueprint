import assert from "node:assert/strict";
import path from "node:path";
import { describe, it } from "node:test";
import { type ElectronApi, startApp } from "../src/main/app.ts";

type Listener = (...args: never[]) => unknown;

/** A fake of the parts of Electron that the app uses, which records what it gets. */
function fakeElectron(
  isPackaged: boolean,
  update: Promise<unknown> = Promise.resolve(null),
) {
  const appListeners = new Map<string, Listener>();
  const contentsListeners = new Map<string, Listener>();
  const handlers = new Map<string, Listener>();
  const fetched: string[] = [];
  const windows: { options: unknown; url?: string }[] = [];
  const calls: string[] = [];
  let ready: () => void = () => {};
  let permission: Listener | undefined;
  let openHandler: Listener | undefined;
  let protocolHandler: ((request: { url: string }) => unknown) | undefined;

  class BrowserWindow {
    static getAllWindows = () => windows;
    constructor(options: unknown) {
      windows.push({ options });
    }
    loadURL(url: string) {
      const last = windows.at(-1);
      if (last) last.url = url;
      return Promise.resolve();
    }
  }

  const electron = {
    app: {
      isPackaged,
      enableSandbox: () => calls.push("sandbox"),
      on: (event: string, listener: Listener) =>
        appListeners.set(event, listener),
      quit: () => calls.push("quit"),
      whenReady: () =>
        new Promise<void>((resolve) => {
          ready = resolve;
        }),
    },
    BrowserWindow,
    ipcMain: {
      handle: (channel: string, handler: Listener) =>
        handlers.set(channel, handler),
    },
    net: {
      fetch: (url: string) => {
        fetched.push(url);
        return Promise.resolve(new Response("file"));
      },
    },
    protocol: {
      registerSchemesAsPrivileged: (schemes: { scheme: string }[]) =>
        calls.push(`schemes:${schemes[0]?.scheme}`),
      handle: (_scheme: string, handler: typeof protocolHandler) => {
        protocolHandler = handler;
      },
    },
    session: {
      defaultSession: {
        setPermissionRequestHandler: (handler: Listener) => {
          permission = handler;
        },
      },
    },
    autoUpdater: {
      checkForUpdatesAndNotify: () => {
        calls.push("update");
        return update;
      },
    },
  } as unknown as ElectronApi;

  const contents = {
    on: (event: string, listener: Listener) =>
      contentsListeners.set(event, listener),
    setWindowOpenHandler: (handler: Listener) => {
      openHandler = handler;
    },
  };

  return {
    electron,
    calls,
    windows,
    fetched,
    handlers,
    appListeners,
    contentsListeners,
    contents,
    becomeReady: async () => {
      ready();
      await new Promise((resolve) => setImmediate(resolve));
    },
    permission: () => permission,
    openHandler: () => openHandler,
    protocolHandler: () => protocolHandler,
  };
}

const paths = {
  renderer: path.resolve("dist", "renderer"),
  preload: path.resolve("dist", "preload", "index.cjs"),
};

describe("startApp", () => {
  it("turns on the sandbox and registers its scheme before the app is ready", () => {
    const fake = fakeElectron(false);
    startApp(fake.electron, paths, "linux");
    assert.deepEqual(fake.calls, ["sandbox", "schemes:app"]);
    assert.equal(fake.windows.length, 0);
  });

  it("opens one window with the secure defaults on the start page", async () => {
    const fake = fakeElectron(false);
    startApp(fake.electron, paths, "linux");
    await fake.becomeReady();
    const [window, ...others] = fake.windows;
    assert.ok(window);
    assert.equal(others.length, 0);
    assert.equal(window.url, "app://bundle/index.html");
    assert.deepEqual(
      (window.options as { webPreferences: unknown }).webPreferences,
      {
        preload: paths.preload,
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        webSecurity: true,
      },
    );
    assert.equal(fake.calls.includes("update"), false);
  });

  it("denies every permission, every new window and every navigation away", async () => {
    const fake = fakeElectron(false);
    startApp(fake.electron, paths, "linux");
    await fake.becomeReady();
    const answers: boolean[] = [];
    fake.permission()?.(
      ...([
        null,
        "camera",
        (allowed: boolean) => answers.push(allowed),
      ] as never[]),
    );
    assert.deepEqual(answers, [false]);

    fake.appListeners.get("web-contents-created")?.(
      ...([{}, fake.contents] as never[]),
    );
    assert.deepEqual(fake.openHandler()?.(), { action: "deny" });
    const navigate = fake.contentsListeners.get("will-navigate");
    let prevented = 0;
    const event = {
      preventDefault: () => {
        prevented += 1;
      },
    };
    navigate?.(...([event, "app://bundle/other.html"] as never[]));
    assert.equal(prevented, 0);
    navigate?.(...([event, "https://example.com/"] as never[]));
    assert.equal(prevented, 1);
  });

  it("serves the files of its folder and nothing else", async () => {
    const fake = fakeElectron(false);
    startApp(fake.electron, paths, "linux");
    await fake.becomeReady();
    const handler = fake.protocolHandler();
    const found = (await handler?.({
      url: "app://bundle/index.html",
    })) as Response;
    assert.equal(await found.text(), "file");
    assert.match(fake.fetched[0] ?? "", /^file:\/\/.*index\.html$/);
    const missing = (await handler?.({
      url: "app://bundle/..%2F..%2Fsecret",
    })) as Response;
    assert.equal(missing.status, 404);
  });

  it("answers the greeting of the page", async () => {
    const fake = fakeElectron(false);
    startApp(fake.electron, paths, "linux");
    await fake.becomeReady();
    const greet = fake.handlers.get("greet");
    assert.equal(greet?.(...([{}, " Ada "] as never[])), "Hello, Ada!");
    assert.equal(greet?.(...([{}, 42] as never[])), "Hello!");
  });

  it("quits with its last window except on macOS, and reopens one there", async () => {
    const linux = fakeElectron(false);
    startApp(linux.electron, paths, "linux");
    linux.appListeners.get("window-all-closed")?.();
    assert.equal(linux.calls.includes("quit"), true);

    const mac = fakeElectron(false);
    startApp(mac.electron, paths, "darwin");
    await mac.becomeReady();
    mac.appListeners.get("window-all-closed")?.();
    assert.equal(mac.calls.includes("quit"), false);
    mac.appListeners.get("activate")?.();
    assert.equal(mac.windows.length, 1);
    mac.windows.length = 0;
    mac.appListeners.get("activate")?.();
    assert.equal(mac.windows.length, 1);
  });

  it("looks for an update only when it is installed", async () => {
    const fake = fakeElectron(true);
    startApp(fake.electron, paths);
    await fake.becomeReady();
    assert.equal(fake.calls.includes("update"), true);
  });

  it("only warns when it finds no update, as offline", async (t) => {
    const warned = t.mock.method(console, "warn", () => {});
    const fake = fakeElectron(true, Promise.reject(new Error("offline")));
    startApp(fake.electron, paths);
    await fake.becomeReady();
    assert.equal(warned.mock.callCount(), 1);
    assert.match(String(warned.mock.calls[0]?.arguments[1]), /offline/);
  });
});
