import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
    testDir: "./tests",
    testIgnore: process.env.EHR_BROWSER_DATA
        ? []
        : ["**/real-journeys.spec.ts"],
    fullyParallel: true,
    forbidOnly: !!process.env.CI,
    retries: 0,
    workers: process.env.CI ? 2 : undefined,
    use: {
        baseURL: process.env.EHR_BASE_URL ?? "http://127.0.0.1:4173",
        trace: "off",
        screenshot: "off",
    },
    projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
    webServer: process.env.EHR_BROWSER_DATA
        ? undefined
        : {
              command: "npm run dev -- --port 4173 --strictPort",
              url: "http://127.0.0.1:4173/app/",
              reuseExistingServer: false,
          },
});
