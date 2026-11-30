// Starts the app as a user would and greets through its window: the main process,
// the preload script and the page together, which the unit tests cover one by one.
// It fails when the page reaches more than window.app, such as require or process.
//
//   node scripts/e2e-app.mjs              the build in dist/, in the Electron of the packages
//   node scripts/e2e-app.mjs --installed  the app that scripts/build-installers.sh
//                                         unpacked into release/ on this system
//
// The blueprint keeps this file current: https://github.com/Dennis-Otto/repo-blueprint
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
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

const app = await electron.launch(
  installed ? { executablePath: installedApp(), args: [] } : { args: ["."] },
);
try {
  const page = await app.firstWindow();
  await page.fill("#name", "Ada");
  await page.click("button[type=submit]");
  await page.waitForFunction(
    () => document.querySelector("#greeting")?.textContent === "Hello, Ada!",
    null,
    {
      timeout: 15_000,
    },
  );
  const exposed = await page.evaluate(() => ({
    require: typeof globalThis.require,
    process: typeof globalThis.process,
    app: Object.keys(globalThis.app ?? {}),
  }));
  if (
    exposed.require !== "undefined" ||
    exposed.process !== "undefined" ||
    exposed.app.join() !== "greet"
  ) {
    throw new Error(
      `The page reaches more than window.app.greet: ${JSON.stringify(exposed)}`,
    );
  }
  console.log(
    `The ${installed ? "installed " : ""}app greets through its window, and its page reaches nothing of Node.`,
  );
} finally {
  await app.close();
}
