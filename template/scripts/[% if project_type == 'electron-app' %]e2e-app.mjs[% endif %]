// Starts the app as a user would: the main process, the preload script and the page
// together, which the unit tests cover one by one. It fails when the window doesn't
// open or its page reaches anything of Node, such as require or process, and then runs
// the end-to-end test of the project, test/e2e.mjs, if it has one: its default export
// gets the page of the first window and the app of Playwright. The app keeps its data in
// a temporary folder of the run, so that the test neither reads nor changes the settings
// of the app that its developer uses on the same machine, also while that one is open.
//
//   node scripts/e2e-app.mjs              the build in dist/, in the Electron of the packages
//   node scripts/e2e-app.mjs --installed  the app that scripts/build-installers.sh
//                                         unpacked into release/ on this system
//
// The blueprint keeps this file current: https://github.com/Dennis-Otto/repo-blueprint
import {
  existsSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { _electron as electron } from "playwright-core";
import { fetchElectron } from "./fetch-electron.mjs";

/** The program of the app that electron-builder unpacked into release/ on this system. */
function installedApp() {
  const found = [];
  if (existsSync("release")) {
    for (const folder of readdirSync("release")) {
      const unpacked = path.join("release", folder);
      if (folder === "win-unpacked") {
        found.push(
          ...readdirSync(unpacked)
            .filter((name) => name.endsWith(".exe"))
            .map((name) => path.join(unpacked, name)),
        );
      } else if (folder === "linux-unpacked") {
        const { name } = JSON.parse(readFileSync("package.json", "utf8"));
        found.push(path.join(unpacked, name));
      } else if (/^mac(-.+)?$/.test(folder)) {
        for (const bundle of readdirSync(unpacked).filter((name) =>
          name.endsWith(".app"),
        )) {
          const programs = path.join(unpacked, bundle, "Contents", "MacOS");
          found.push(
            ...readdirSync(programs).map((name) => path.join(programs, name)),
          );
        }
      }
    }
  }
  // On a Mac with Apple silicon, the build for it, which runs without Rosetta.
  const native =
    found.find((program) => program.includes(`mac-${process.arch}`)) ??
    found[0];
  if (!native || !existsSync(native)) {
    throw new Error(
      "release/ holds no unpacked app: build it first, with bash scripts/build-installers.sh.",
    );
  }
  return path.resolve(native);
}

const installed = process.argv.includes("--installed");
if (!installed) {
  fetchElectron();
}

// Chromium's own switch, which Electron takes as the folder of app.getPath("userData").
const data = mkdtempSync(path.join(tmpdir(), "e2e-app-"));
const own = [`--user-data-dir=${data}`];
let app;
try {
  app = await electron.launch(
    installed
      ? { executablePath: installedApp(), args: own }
      : { args: [".", ...own] },
  );
  const page = await app.firstWindow();
  await page.waitForLoadState("domcontentloaded");
  const exposed = await page.evaluate(() => ({
    require: typeof globalThis.require,
    process: typeof globalThis.process,
  }));
  if (exposed.require !== "undefined" || exposed.process !== "undefined") {
    throw new Error(
      `The page reaches Node, which the sandbox keeps from it: ${JSON.stringify(exposed)}`,
    );
  }
  const script = path.resolve("test", "e2e.mjs");
  if (existsSync(script)) {
    const { default: test } = await import(pathToFileURL(script).href);
    await test(page, app);
  }
  console.log(
    `The ${installed ? "installed " : ""}app opens its window, its page reaches nothing of Node${existsSync(script) ? ", and test/e2e.mjs passes" : ""}.`,
  );
} catch (error) {
  // Shown and counted, not thrown: a thrown error would end Node at once, before
  // Playwright removes the folder playwright-artifacts-XXXXXX that it made in the
  // system's temp folder, which it does only once the processes of the app have ended.
  console.error(error);
  process.exitCode = 1;
} finally {
  await app?.close();
  try {
    rmSync(data, { recursive: true, force: true, maxRetries: 10 });
  } catch {
    // Windows may still hold a file as the app ends; the folder is a temporary one.
  }
}
