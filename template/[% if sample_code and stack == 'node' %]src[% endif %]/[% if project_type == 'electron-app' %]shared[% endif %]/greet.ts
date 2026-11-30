/** The greeting of the example, the same in every process of the app. */
export function greet(name: string): string {
  const trimmed = name.trim();
  return trimmed ? `Hello, ${trimmed}!` : "Hello!";
}
