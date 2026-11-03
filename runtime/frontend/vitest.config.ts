import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["packages/**/*.test.{ts,tsx}", "apps/**/*.test.{ts,tsx}"],
    coverage: {
      provider: "v8",
      include: [
        "packages/contracts/src/**/*.ts",
        "packages/project-loader/src/**/*.ts",
        "packages/ui-runtime/src/**/*.{ts,tsx}",
      ],
      reporter: ["text", "json", "html", "lcov"],
      reportsDirectory: "../../test-results/coverage/frontend",
      thresholds: {
        branches: 70,
        functions: 80,
        lines: 80,
        statements: 80,
      },
    },
  },
});
