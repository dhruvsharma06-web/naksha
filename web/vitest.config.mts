import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["lib/**/*.test.ts", "next.config.test.ts"],
    environment: "node",
  },
});
