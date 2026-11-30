// The end-to-end test of the app, which scripts/e2e-app.mjs runs once the app has
// opened its window and its page reaches nothing of Node: in the step App of
// scripts/check.sh, and with --installed in the checks of the installers. It gets the
// page of the first window and the app of Playwright; replace it with the test of the
// real app.

/** Greets through the window, and checks that the page reaches only window.app.greet. */
export default async function test(page) {
  await page.fill("#name", "Ada");
  await page.click("button[type=submit]");
  await page.waitForFunction(
    () => document.querySelector("#greeting")?.textContent === "Hello, Ada!",
    null,
    { timeout: 15_000 },
  );
  const calls = await page.evaluate(() => Object.keys(globalThis.app ?? {}));
  if (calls.join() !== "greet") {
    throw new Error(
      `The page reaches more than window.app.greet: ${calls.join(", ")}`,
    );
  }
}
