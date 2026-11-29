// Downloads the binary of Electron, which npm ci --ignore-scripts leaves out with the
// install script of its package: the same script, run on purpose, checks the download
// against the checksums.json of the package, whose integrity package-lock.json locks.
//
// The blueprint keeps this file current: https://github.com/Dennis-Otto/repo-blueprint
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { pathToFileURL } from "node:url";

/** Downloads Electron unless it is there already. */
export function fetchElectron() {
  if (existsSync("node_modules/electron/path.txt")) {
    return;
  }
  if (!existsSync("node_modules/electron/install.js")) {
    throw new Error(
      "node_modules/electron is missing: install the packages first, with npm ci --ignore-scripts.",
    );
  }
  execFileSync(process.execPath, ["node_modules/electron/install.js"], {
    stdio: "inherit",
  });
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  fetchElectron();
}
