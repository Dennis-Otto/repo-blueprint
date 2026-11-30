import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { mount } from "../src/renderer/view.ts";

function page(
  elements: Record<string, object | null>,
): Pick<Document, "querySelector"> {
  return {
    querySelector: ((selector: string) =>
      elements[selector] ?? null) as Document["querySelector"],
  };
}

describe("mount", () => {
  it("shows the greeting of the app for the name of the form", async () => {
    let submit: ((event: { preventDefault(): void }) => void) | undefined;
    let prevented = false;
    const output = { textContent: "" };
    const form = {
      addEventListener: (_type: string, listener: typeof submit) => {
        submit = listener;
      },
    };
    const greeted: string[] = [];
    mount(
      page({ "#greet": form, "#name": { value: "Ada" }, "#greeting": output }),
      {
        greet: async (name) => {
          greeted.push(name);
          return `Hi ${name}`;
        },
      },
    );
    submit?.({
      preventDefault: () => {
        prevented = true;
      },
    });
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(prevented, true);
    assert.deepEqual(greeted, ["Ada"]);
    assert.equal(output.textContent, "Hi Ada");
  });

  it("says which element the page lacks", () => {
    assert.throws(
      () => mount(page({}), { greet: async () => "" }),
      /lacks the form/,
    );
  });
});
