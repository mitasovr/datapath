import {expect, test, vi} from "vitest";
import {resolveConfig} from "vite";
import {fileURLToPath} from "node:url";

const configFile = fileURLToPath(new URL("../vite.config.ts", import.meta.url));

test("development uses an explicit isolated gateway for configuration and data", async () => {
  try {
    vi.stubEnv("DATAPATH_GRAPHQL", "");
    await expect(resolveConfig({configFile}, "serve")).rejects.toThrow("DATAPATH_GRAPHQL");
    vi.stubEnv("DATAPATH_GRAPHQL", "http://127.0.0.1:43281/org/news");
    const config = await resolveConfig({configFile}, "serve");
    expect(config.base).toBe("/org/news/");
    expect(config.server.proxy).toEqual(expect.objectContaining({
      "/org/news/graphql":"http://127.0.0.1:43281",
      "/org/news/api/":"http://127.0.0.1:43281",
      "/org/news/runtime/":"http://127.0.0.1:43281",
      "/org/news/health":"http://127.0.0.1:43281",
    }));
  } finally { vi.unstubAllEnvs(); }
});
