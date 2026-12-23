// Starts the app as a user would: the main process, the preload script and the page
// together, which the unit tests cover one by one. It fails when the window doesn't
// open or its page reaches anything of Node, such as require or process, and then runs
// the end-to-end test of the project, test/e2e.mjs, if it has one: its default export
// gets the page of the first window and the app of Playwright. The app keeps its data in
// a temporary folder of the run, so that the test neither reads nor changes the settings
// of the app that its developer uses on the same machine, also while that one is open.
//
// A test that takes minutes can run in parts, side by side on the one runner of the CI:
// test/e2e.mjs exports how many it has, `export const parts = 2`, and its default export
// gets the number of the part to run as its third argument, from 1, or 0 for the whole
// test. Each part has an app, its data and a virtual screen of its own, so that no part
// takes the focus or the clipboard of another. Everywhere else, on Windows, on macOS and
// on a real screen, the whole test runs in one app, as without parts.
//
//   node scripts/e2e-app.mjs              the build in dist/, in the Electron of the packages
//   node scripts/e2e-app.mjs --installed  the app that scripts/build-installers.sh
//                                         unpacked into release/ on this system
//
// The blueprint keeps this file current: https://github.com/Dennis-Otto/repo-blueprint
import { spawn, spawnSync } from "node:child_process";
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

/**
 * Runs each part of the test in a process, an app and a virtual screen of its own, and
 * returns whether all of them passed. What a part says comes when it has ended, the
 * parts that failed last, so that the last step in the log is one of a part that failed.
 */
async function sideBySide(parts) {
  const keys = mkdtempSync(path.join(tmpdir(), "e2e-screens-"));
  const said = new Map();
  const say = (part, how) => {
    console.log(
      `== Part ${part} of ${parts} ${how}\n${said.get(part).join("").trimEnd()}`,
    );
    said.delete(part);
  };
  // A step that runs out of its time still says how far each part came.
  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.once(signal, () => {
      for (const part of [...said.keys()]) {
        say(part, "was stopped");
      }
      process.exit(1);
    });
  }
  try {
    const failed = [];
    await Promise.all(
      Array.from({ length: parts }, async (_, index) => {
        const part = index + 1;
        said.set(part, []);
        const run = spawn(
          "xvfb-run",
          [
            "--auto-servernum",
            // Numbers far apart, so that two that start at once never want the same.
            `--server-num=${99 + 20 * part}`,
            `--auth-file=${path.join(keys, String(part))}`,
            process.execPath,
            ...process.argv.slice(1),
          ],
          {
            env: { ...process.env, E2E_PART: String(part) },
            stdio: ["ignore", "pipe", "pipe"],
          },
        );
        for (const stream of [run.stdout, run.stderr]) {
          stream.setEncoding("utf8");
          stream.on("data", (text) => said.get(part)?.push(text));
        }
        const code = await new Promise((resolve) => {
          run.on("close", resolve);
          run.on("error", (error) => {
            said.get(part).push(`${error}\n`);
            resolve(1);
          });
        });
        if (code === 0) {
          say(part, "passes");
        } else {
          failed.push(part);
        }
      }),
    );
    for (const part of failed) {
      say(part, "fails");
    }
    return failed.length === 0;
  } finally {
    rmSync(keys, { recursive: true, force: true });
  }
}

const installed = process.argv.includes("--installed");
if (!installed) {
  fetchElectron();
}

const script = path.resolve("test", "e2e.mjs");
const project = existsSync(script)
  ? await import(pathToFileURL(script).href)
  : undefined;
const parts = project?.parts ?? 1;
if (!Number.isInteger(parts) || parts < 1) {
  throw new Error(
    `test/e2e.mjs exports parts = ${parts}, which is no number of parts.`,
  );
}
// The part that this process runs, or 0 for the whole test.
const part = Number(process.env.E2E_PART ?? 0);
if (
  parts > 1 &&
  part === 0 &&
  process.platform === "linux" &&
  process.env.CI &&
  spawnSync("xvfb-run", ["--help"]).status === 0
) {
  process.exit((await sideBySide(parts)) ? 0 : 1);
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
  await project?.default(page, app, part);
  const tested = part ? `part ${part} of test/e2e.mjs` : "test/e2e.mjs";
  console.log(
    `The ${installed ? "installed " : ""}app opens its window, its page reaches nothing of Node${project ? `, and ${tested} passes` : ""}.`,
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
