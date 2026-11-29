// The preload script, which a sandboxed renderer runs before its page: it gives the
// page only the calls of window.app and nothing of Node. A sandboxed preload can
// require nothing but electron, so it stays one file; the E2E test covers it.
const { contextBridge, ipcRenderer } =
    require("electron") as typeof import("electron");

contextBridge.exposeInMainWorld("app", {
    greet: (name: string): Promise<string> => ipcRenderer.invoke("greet", name),
});
