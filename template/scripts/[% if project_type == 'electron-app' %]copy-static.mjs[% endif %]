// Copies the pages of the renderer, which tsc doesn't compile, next to its code in
// dist/renderer, the one folder that app://bundle/ serves.
//
// The blueprint keeps this file current: https://github.com/Dennis-Otto/repo-blueprint
import { cpSync, existsSync } from "node:fs";

if (existsSync("src/renderer")) {
  cpSync("src/renderer", "dist/renderer", {
    recursive: true,
    filter: (file) => !file.endsWith(".ts"),
  });
}
