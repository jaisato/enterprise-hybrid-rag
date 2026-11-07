import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
    testDir: "./tests",
    fullyParallel: true,
    forbidOnly: !!process.env.CI,
    retries: 0,
    workers: process.env.CI ? 2 : undefined,
    use: { baseURL: "http://127.0.0.1:4173", trace: "off", screenshot: "off" },
    projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
    webServer: {
        command: "npm run dev -- --port 4173 --strictPort",
        url: "http://127.0.0.1:4173/app/",
        reuseExistingServer: false,
    },
});
