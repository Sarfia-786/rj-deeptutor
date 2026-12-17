import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const webRoot = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@": webRoot,
    },
  },
  test: {
    environment: "jsdom",
    environmentOptions: {
      jsdom: { url: "http://localhost/" },
    },
    setupFiles: ["./tests/setup/rendered.ts"],
    include: ["tests/**/*.spec.ts", "tests/**/*.spec.tsx"],
    ...(process.env.CI_COVERAGE === "1"
      ? {
          reporters: ["default", "json"],
          outputFile: { json: path.join(process.env.CI_REPORTS || "coverage", "vitest-results.json") },
        }
      : {}),
    allowOnly: !process.env.CI,
    coverage: {
      enabled: process.env.CI_COVERAGE === "1",
      provider: "v8",
      reportsDirectory: process.env.CI_REPORTS || "coverage",
      include: ["features/billing/**/*.{ts,tsx}", "features/shares/**/*.{ts,tsx}"],
      reporter: ["text", "json-summary", "lcovonly"],
    },
    clearMocks: true,
    restoreMocks: true,
  },
});
