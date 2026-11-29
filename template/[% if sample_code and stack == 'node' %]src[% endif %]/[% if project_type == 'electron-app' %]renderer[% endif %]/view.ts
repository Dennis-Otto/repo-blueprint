/** The calls that the preload script gives the page as window.app. */
export interface AppApi {
  greet(name: string): Promise<string>;
}

/** Connects the form of the page to the app: the greeting appears below it. */
export function mount(
  root: Pick<Document, "querySelector">,
  api: AppApi,
): void {
  const form = root.querySelector<HTMLFormElement>("#greet");
  const input = root.querySelector<HTMLInputElement>("#name");
  const output = root.querySelector<HTMLOutputElement>("#greeting");
  if (!(form && input && output)) {
    throw new Error("The page lacks the form #greet with #name and #greeting.");
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void api.greet(input.value).then((text) => {
      output.textContent = text;
    });
  });
}
