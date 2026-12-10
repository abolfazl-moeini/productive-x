import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["tests/extension/**/*.test.js", "tests/dashboard/**/*.test.js"],
  },
});
