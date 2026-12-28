import { expect, test } from "@playwright/test";
import path from "node:path";

const VIEWPORTS = [
  { name: "1440x900", width: 1440, height: 900 },
  { name: "1280x800", width: 1280, height: 800 },
  { name: "768x1024", width: 768, height: 1024 },
  { name: "390x844", width: 390, height: 844 },
  { name: "360x800", width: 360, height: 800 },
] as const;

const SHOT_DIR = path.resolve("..", "outputs", "screenshots", "phase7");

test.describe("LeadScope Phase 7 UI & API Integration", () => {
  test("navigates all 7 pages, verifies real API data, and checks zero overflow across 5 viewports", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });

    // 1. Desktop 1440x900 full flow across all 7 pages
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await expect(
      page.getByRole("heading", { name: /Structured company intelligence/i }),
    ).toBeVisible();

    // Load sample domains button populates postman.com, supabase.com, vapi.ai
    await page.getByRole("button", { name: /Load sample domains/i }).click();
    const textarea = page.locator("#home-domains-input");
    await expect(textarea).toHaveValue(/postman\.com/);
    await expect(textarea).toHaveValue(/supabase\.com/);
    await expect(textarea).toHaveValue(/vapi\.ai/);

    await page.screenshot({ path: path.join(SHOT_DIR, "home_1440x900.png"), fullPage: true });

    // Navigate to Results and verify real persisted records
    await page.getByRole("link", { name: "Results" }).click();
    await expect(page.getByRole("heading", { name: "Research Results" })).toBeVisible();
    await expect(page.locator("table").getByText("postman.com")).toBeVisible();
    await expect(page.locator("table").getByText("supabase.com")).toBeVisible();
    await expect(page.locator("table").getByText("vapi.ai")).toBeVisible();
    await page.screenshot({ path: path.join(SHOT_DIR, "results_1440x900.png"), fullPage: true });

    // Open Company Dossier for first row
    await page.getByRole("button", { name: /Inspect/i }).first().click();
    await expect(page.getByRole("heading", { name: "Company Overview" })).toBeVisible();
    await expect(page.getByRole("heading", { name: /Leadership/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOT_DIR, "company_1440x900.png"), fullPage: true });

    // Navigate to History
    await page.getByRole("link", { name: "History" }).click();
    await expect(page.getByRole("heading", { name: "Research History" })).toBeVisible();
    await page.screenshot({ path: path.join(SHOT_DIR, "history_1440x900.png"), fullPage: true });

    // Navigate to Analytics
    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page.getByRole("heading", { name: "Research Analytics" })).toBeVisible();
    await expect(page.getByText("Total Tokens")).toBeVisible();
    await page.screenshot({ path: path.join(SHOT_DIR, "analytics_1440x900.png"), fullPage: true });

    // Navigate to Settings
    await page.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { name: "System Configuration" })).toBeVisible();
    await expect(page.getByText(/Keys remain server-side/i)).toBeVisible();
    await page.screenshot({ path: path.join(SHOT_DIR, "settings_1440x900.png"), fullPage: true });

    // Navigate to Workspace
    await page.getByRole("link", { name: "Workspace" }).click();
    await expect(page.getByRole("heading", { name: "Live Research Pipeline" })).toBeVisible();
    await page.screenshot({ path: path.join(SHOT_DIR, "workspace_1440x900.png"), fullPage: true });

    // 2. Check all 5 required viewports for horizontal overflow & layout integrity
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/");
      await expect(
        page.getByRole("heading", { name: /Structured company intelligence/i }),
      ).toBeVisible();
      const overflowHome = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflowHome, `Horizontal overflow on Home at ${vp.name}`).toBe(false);

      if (vp.name !== "1440x900") {
        await page.screenshot({
          path: path.join(SHOT_DIR, `home_${vp.name}.png`),
          fullPage: true,
        });
      }

      // Check Results table responsiveness at this viewport
      await page.goto("/#/results");
      await expect(page.getByRole("heading", { name: "Research Results" })).toBeVisible();
      const overflowResults = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflowResults, `Horizontal overflow on Results at ${vp.name}`).toBe(false);
    }

    expect(consoleErrors).toEqual([]);
  });
});
