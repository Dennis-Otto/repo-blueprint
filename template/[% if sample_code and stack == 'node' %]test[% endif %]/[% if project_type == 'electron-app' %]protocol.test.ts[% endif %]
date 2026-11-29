import assert from "node:assert/strict";
import path from "node:path";
import { describe, it } from "node:test";
import fc from "fast-check";
import { isAppUrl, resolveAppFile, START_URL } from "../src/main/protocol.ts";
import { greet } from "../src/shared/greet.ts";

const root = path.resolve("dist", "renderer");

describe("greet", () => {
  it("greets a name without the spaces around it", () => {
    assert.equal(greet("  Ada "), "Hello, Ada!");
  });

  it("greets nobody in particular without a name", () => {
    assert.equal(greet("   "), "Hello!");
  });
});

describe("resolveAppFile", () => {
  it("finds the start page and the files of the folder", () => {
    assert.equal(
      resolveAppFile(root, START_URL),
      path.join(root, "index.html"),
    );
    assert.equal(
      resolveAppFile(root, "app://bundle/"),
      path.join(root, "index.html"),
    );
    assert.equal(
      resolveAppFile(root, "app://bundle/a/b.js?x=1#y"),
      path.join(root, "a", "b.js"),
    );
  });

  it("refuses another scheme or host, a malformed address and an escape", () => {
    assert.equal(resolveAppFile(root, "file:///etc/passwd"), null);
    assert.equal(resolveAppFile(root, "app://other/index.html"), null);
    assert.equal(resolveAppFile(root, "not a url"), null);
    assert.equal(resolveAppFile(root, "app://bundle/%E0%A4%A"), null);
    assert.equal(
      resolveAppFile(root, "app://bundle/..%2F..%2Fsecret.txt"),
      null,
    );
  });

  it("keeps the dot segments of an address inside its folder", () => {
    assert.equal(
      resolveAppFile(root, "app://bundle/%2e%2e/secret.txt"),
      path.join(root, "secret.txt"),
    );
    assert.equal(
      resolveAppFile(root, "app://bundle/../../secret.txt"),
      path.join(root, "secret.txt"),
    );
  });

  it("never names a file outside its folder", () => {
    fc.assert(
      fc.property(fc.string(), (tail) => {
        const file = resolveAppFile(
          root,
          `app://bundle/${encodeURIComponent(tail)}`,
        );
        return file === null || file.startsWith(root + path.sep);
      }),
    );
  });
});

describe("isAppUrl", () => {
  it("allows only the pages of the app", () => {
    assert.equal(isAppUrl(START_URL), true);
    assert.equal(isAppUrl("https://example.com/"), false);
    assert.equal(isAppUrl("app://elsewhere/"), false);
    assert.equal(isAppUrl("::"), false);
  });
});
