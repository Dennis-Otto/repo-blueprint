// The entry of the page, which only the renderer runs: the E2E test covers it.
import { type AppApi, mount } from "./view.ts";

declare global {
  interface Window {
    app: AppApi;
  }
}

mount(document, window.app);
