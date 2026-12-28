import { expect, test, type Page } from "@playwright/test";

// Keep offline test runs independent of third-party font availability.
test.beforeEach(async ({ page }) => {
  await page.route("https://fonts.googleapis.com/**", (route) =>
    route.fulfill({ contentType: "text/css", body: "" }));
});

const JOB_1 = "job-11111111-1111-1111-1111-111111111111";
const JOB_2 = "job-22222222-2222-2222-2222-222222222222";
const JOB_CREATED = "job-33333333-3333-3333-3333-333333333333";

function makeUsage(tokens = 1200) {
  return {
    provider: "gemini",
    model: "gemini-3.5-flash-lite",
    prompt_tokens: Math.round(tokens * 0.8),
    completion_tokens: Math.round(tokens * 0.2),
    total_tokens: tokens,
    llm_requests: 1,
    search_requests: 0,
    estimated_cost_usd: 0.0012,
    estimated_search_cost_usd: 0.0,
    currency: "USD",
    pricing_source: "test",
  };
}

function makeJobDetail(jobId: string, domains: string[], status = "completed", attempt = 1) {
  return {
    job_id: jobId,
    status,
    domains,
    total_domains: domains.length,
    completed_domains: status === "completed" ? domains.length : 0,
    current_attempt: attempt,
    retry_count: attempt - 1,
    max_pages_per_domain: 10,
    enable_external_search: true,
    total_token_usage: makeUsage(domains.length * 1200),
    error: null,
    created_at: "2026-12-28T01:00:00Z",
    started_at: "2026-12-28T01:00:01Z",
    updated_at: "2026-12-28T01:00:10Z",
    completed_at: status === "completed" ? "2026-12-28T01:00:10Z" : null,
    results: domains.map((d) => ({
      domain: d,
      status: status === "completed" ? "completed" : "failed",
      intelligence:
        status === "completed"
          ? {
              company_name: d.split(".")[0].toUpperCase(),
              domain: d,
              company_overview: `${d} builds cloud tools. Teams deploy faster.`,
              target_audience_icp: "Developers",
              contact_info: { emails: [`hello@${d}`], emails_availability: "available" },
              leadership: [
                {
                  name: "Alice Wong",
                  role: "CEO",
                  linkedin_url: "https://www.linkedin.com/in/alicewong",
                },
              ],
              leadership_availability: "available",
              confidence_score: 0.9,
              extraction_status: "complete",
              sources: [
                {
                  url: `https://${d}/`,
                  page_category: "home",
                  field_name: "overview",
                  excerpt: "Cloud tools",
                  source_type: "website",
                },
              ],
            }
          : null,
      pages_discovered: 12,
      pages_crawled: 5,
      pages_visited: 5,
      duration_ms: 4200,
      token_usage: makeUsage(1200),
      execution_trace: [{ step: 1, node: "finalize", outcome: "done", duration_ms: 0 }],
      warnings: [],
      error:
        status === "completed"
          ? null
          : {
              error_code: "LLM_TIMEOUT",
              message: "Timed out",
              stage: "extract",
              domain: d,
              retryable: true,
              details: {},
              timestamp: "2026-12-28T01:00:09Z",
            },
    })),
  };
}

async function installMockApi(page: Page) {
  const createdPayloads: Array<{ domains: string[]; max_pages_per_domain: number }> = [];
  let job1Status = "completed";
  let job1DelayMs = 0;

  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const method = route.request().method();

    if (path === "/api/config/status" || path === "/api/health") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "ok",
          app_name: "LeadScope",
          version: "0.1.0",
          environment: "test",
          database: "connected",
          browser_available: true,
          llm_provider: "gemini",
          llm_model: "gemini-3.5-flash-lite",
          llm_configured: true,
          tavily_configured: true,
          limits: { max_pages_per_domain: 10, max_agent_steps: 15 },
        }),
      });
    }

    if (path === "/api/history") {
      const items = [
        makeJobDetail(JOB_1, ["alpha.com"], job1Status),
        makeJobDetail(JOB_2, ["beta.io", "gamma.ai"], "completed"),
      ];
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, total: items.length, page: 1, page_size: 20 }),
      });
    }

    if (path === "/api/research" && method === "POST") {
      const body = JSON.parse(route.request().postData() || "{}") as {
        domains: string[];
        max_pages_per_domain: number;
      };
      createdPayloads.push(body);
      return route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          job_id: JOB_CREATED,
          status: "queued",
          total_domains: body.domains.length,
          domains: body.domains,
        }),
      });
    }

    if (path === `/api/research/${JOB_1}`) {
      if (job1DelayMs > 0) {
        await new Promise((r) => setTimeout(r, job1DelayMs));
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(makeJobDetail(JOB_1, ["alpha.com"], job1Status)),
      });
    }

    if (path === `/api/research/${JOB_2}`) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(makeJobDetail(JOB_2, ["beta.io", "gamma.ai"], "completed")),
      });
    }

    if (path === `/api/research/${JOB_CREATED}`) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(makeJobDetail(JOB_CREATED, ["postman.com"], "running")),
      });
    }

    if (path === `/api/research/${JOB_CREATED}/cancel` && method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(makeJobDetail(JOB_CREATED, ["postman.com"], "cancelled")),
      });
    }

    if (path === `/api/research/${JOB_CREATED}/retry` && method === "POST") {
      return route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify(makeJobDetail(JOB_CREATED, ["postman.com"], "running", 2)),
      });
    }

    if (path === `/api/research/${JOB_1}/results`) {
      const detail = makeJobDetail(JOB_1, ["alpha.com"], "completed");
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          job_id: JOB_1,
          status: "completed",
          total_domains: 1,
          completed_domains: 1,
          total_token_usage: detail.total_token_usage,
          results: [{ result_id: 101, result: detail.results[0] }],
        }),
      });
    }

    if (path === `/api/research/${JOB_2}/results`) {
      const detail = makeJobDetail(JOB_2, ["beta.io", "gamma.ai"], "completed");
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          job_id: JOB_2,
          status: "completed",
          total_domains: 2,
          completed_domains: 2,
          total_token_usage: detail.total_token_usage,
          results: [
            { result_id: 201, result: detail.results[0] },
            { result_id: 202, result: detail.results[1] },
          ],
        }),
      });
    }

    if (path.startsWith("/api/research/nonexistent")) {
      return route.fulfill({
        status: 404,
        contentType: "application/json",
        body: JSON.stringify({
          error_code: "JOB_NOT_FOUND",
          message: "Research job 'nonexistent-id' not found.",
          retryable: false,
          details: {},
        }),
      });
    }

    if (path.endsWith("/events")) {
      return route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: "event: job_completed\ndata: {\"event_id\":1,\"job_id\":\"x\",\"attempt_number\":1,\"stage\":\"job_completed\",\"message\":\"done\",\"pages_visited\":1,\"completed_domains\":1,\"total_domains\":1,\"timestamp\":\"2026-12-28T01:00:00Z\"}\n\n",
      });
    }

    if (path === "/api/companies/201") {
      const r = makeJobDetail(JOB_2, ["beta.io"], "completed").results[0];
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          result_id: 201,
          job_id: JOB_2,
          domain: "beta.io",
          status: "completed",
          company_name: "BETA",
          company_overview: r.intelligence?.company_overview,
          target_audience_icp: "Developers",
          emails: ["hello@beta.io"],
          leadership: r.intelligence?.leadership,
          linkedin_profiles: ["https://www.linkedin.com/in/alicewong"],
          sources: r.intelligence?.sources,
          confidence_score: 0.9,
          confidence_breakdown: { completeness: 0.45, total: 0.9 },
          extraction_status: "complete",
          pages_discovered: 12,
          pages_crawled: 5,
          pages_visited: 5,
          duration_ms: 4200,
          token_usage: r.token_usage,
          execution_trace: r.execution_trace,
          warnings: [],
          intelligence: r.intelligence,
          error: null,
          created_at: "2026-12-28T01:00:00Z",
          started_at: "2026-12-28T01:00:01Z",
          updated_at: "2026-12-28T01:00:10Z",
          completed_at: "2026-12-28T01:00:10Z",
        }),
      });
    }

    if (path === "/api/analytics") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_jobs: 2,
          total_companies: 3,
          successful_domains: 3,
          failed_domains: 0,
          cancelled_domains: 0,
          interrupted_jobs: 0,
          partial_enrichment_domains: 0,
          retried_executions: 0,
          success_rate: 1.0,
          average_confidence: 0.9,
          average_duration_ms: 4200,
          total_pages_crawled: 15,
          prompt_tokens: 2880,
          completion_tokens: 720,
          total_tokens: 3600,
          llm_requests: 3,
          search_requests: 0,
          estimated_llm_cost_usd: 0.0036,
          estimated_search_cost_usd: 0.0,
          currency: "USD",
          daily_activity: [{ date: "2026-12-28", jobs: 2, companies: 3 }],
          provider_model_usage: [{ provider: "gemini", model: "gemini-3.5-flash-lite", requests: 3, total_tokens: 3600 }],
        }),
      });
    }

    return route.fulfill({ status: 404, body: "{}" });
  });

  return {
    createdPayloads,
    setJob1Delay: (ms: number) => {
      job1DelayMs = ms;
    },
    setJob1Status: (s: string) => {
      job1Status = s;
    },
  };
}

test.describe("Phase 7.1 Regression Tests", () => {
  test("Bug 1: Results job switching syncs URL, table, exports, back/forward, refresh & Company nav", async ({
    page,
  }) => {
    await installMockApi(page);
    await page.goto(`/#/results/${JOB_1}`);

    await expect(page.locator("table").getByText("alpha.com")).toBeVisible();
    await expect(page.getByRole("link", { name: /Export JSON/i })).toHaveAttribute(
      "href",
      new RegExp(JOB_1),
    );

    // Switch job in Results dropdown -> URL, table, and export links must update
    await page.locator("select").first().selectOption(JOB_2);
    await expect(page).toHaveURL(new RegExp(`#/results/${JOB_2}`));
    await expect(page.locator("table").getByText("beta.io")).toBeVisible();
    await expect(page.locator("table").getByText("gamma.ai")).toBeVisible();
    await expect(page.locator("table").getByText("alpha.com")).toHaveCount(0);
    await expect(page.getByRole("link", { name: /Export CSV/i })).toHaveAttribute(
      "href",
      new RegExp(JOB_2),
    );

    // Refresh preserves selected job
    await page.reload();
    await expect(page.locator("table").getByText("beta.io")).toBeVisible();

    // Browser back returns to JOB_1, forward returns to JOB_2
    await page.goBack();
    await expect(page).toHaveURL(new RegExp(`#/results/${JOB_1}`));
    await expect(page.locator("table").getByText("alpha.com")).toBeVisible();

    await page.goForward();
    await expect(page).toHaveURL(new RegExp(`#/results/${JOB_2}`));
    await expect(page.locator("table").getByText("beta.io")).toBeVisible();

    // Filter results and navigate to Company Details & back
    await page.getByLabel("Filter results by domain or company").fill("beta");
    await expect(page.locator("table").getByText("gamma.ai")).toHaveCount(0);
    await page.getByRole("button", { name: /Inspect/i }).first().click();
    await expect(page.getByRole("heading", { name: "BETA" })).toBeVisible();
    await page.getByRole("button", { name: /Back to Job Results/i }).click();
    await expect(page).toHaveURL(new RegExp(`#/results/${JOB_2}`));
  });

  test("Bug 2: Workspace clears stale job data, handles 404, and prevents slow response overwrite", async ({
    page,
  }) => {
    const api = await installMockApi(page);

    // Load JOB_1
    await page.goto(`/#/workspace/${JOB_1}`);
    await expect(page.getByText("alpha.com").first()).toBeVisible();

    // Navigate to nonexistent job ID -> JOB_1 data must disappear and 404 panel must show
    await page.goto("/#/workspace/nonexistent-id");
    await expect(page.getByRole("heading", { name: "Unable to load research job" })).toBeVisible();
    await expect(page.getByText("JOB_NOT_FOUND")).toBeVisible();
    await expect(page.getByText("alpha.com")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Retry Load" })).toBeVisible();

    // Return to History works
    await page.getByRole("button", { name: "Return to History" }).click();
    await expect(page).toHaveURL(/#\/history/);

    // Slow JOB_1 response must not overwrite JOB_2 when switching quickly
    api.setJob1Delay(400);
    await page.goto(`/#/workspace/${JOB_1}`);
    await page.goto(`/#/workspace/${JOB_2}`);
    await expect(page.getByText("beta.io").first()).toBeVisible();
    await page.waitForTimeout(500);
    await expect(page.getByText("beta.io").first()).toBeVisible();
    await expect(page.getByText("alpha.com")).toHaveCount(0);
  });

  test("Bug 3: Settings max pages consistency (1, 6, 20, 37, 50) across Settings, Home, Workspace, and API payload", async ({
    page,
  }) => {
    const api = await installMockApi(page);

    for (const targetPages of [1, 6, 20, 37, 50]) {
      await page.goto("/#/settings");
      const settingsInput = page.getByLabel("Default max pages per domain");
      await settingsInput.fill(String(targetPages));
      await page.getByRole("button", { name: "Save Preferences" }).click();

      // Verify Home displays exact saved value and submits exact API payload
      await page.goto("/#/");
      const homeInput = page.getByLabel("Maximum pages per domain");
      await expect(homeInput).toHaveValue(String(targetPages));

      await page.getByRole("button", { name: /Load sample domains/i }).click();
      await page.getByRole("button", { name: /Launch Research/i }).click();
      await expect(page).toHaveURL(new RegExp(`#/workspace/${JOB_CREATED}`));

      // Verify Workspace also displays exact saved value
      const wsInput = page.getByLabel("Max pages/domain");
      await expect(wsInput).toHaveValue(String(targetPages));
    }

    expect(api.createdPayloads.map((p) => p.max_pages_per_domain)).toEqual([1, 6, 20, 37, 50]);

    // Verify Cancel and Retry actions on Workspace
    await page.getByRole("button", { name: "Cancel Job" }).click();
    await expect(page.getByRole("button", { name: "Retry Failed" })).toBeVisible();
    await page.getByRole("button", { name: "Retry Failed" }).click();
  });
});

test.describe("Phase 7.2 job lifecycle", () => {
  test("attempts 2 and 3 track once and stop when completed", async ({ page }) => {
    await installMockApi(page);
    let reads = 0;
    const streams: string[] = [];
    await page.route("**/api/research/" + JOB_1, (route) => {
      reads++;
      return route.fulfill({ json: makeJobDetail(JOB_1, ["alpha.com"], "completed", 2) });
    });
    await page.route("**/api/research/" + JOB_1 + "/events*", (route) => {
      streams.push(route.request().url());
      return route.fulfill({ status: 204 });
    });
    await page.goto("/#/workspace/" + JOB_1);
    await expect(page.getByText(/Attempt 2/)).toBeVisible();
    await page.waitForTimeout(600);
    expect(reads).toBe(1);
    expect(streams).toHaveLength(0);

    await page.route("**/api/research/" + JOB_1 + "/retry", (route) =>
      route.fulfill({ json: makeJobDetail(JOB_1, ["alpha.com"], "running", 3) }));
    await page.route("**/api/research/" + JOB_1, (route) => {
      reads++;
      return route.fulfill({ json: makeJobDetail(JOB_1, ["alpha.com"], reads === 2 ? "failed" : "completed", reads === 2 ? 2 : 3) });
    });
    await page.getByRole("button", { name: "Refresh job status" }).click();
    await page.getByRole("button", { name: "Retry Failed" }).click();
    await expect(page.getByText(/Attempt 3/)).toBeVisible();
    await expect.poll(() => streams.length).toBe(1);
    expect(streams[0]).toContain("min_attempt=3");
    await expect(page.getByRole("button", { name: "Cancel Job" })).toHaveCount(0);
    await page.waitForTimeout(2700);
    expect(reads).toBe(3);
    expect(streams).toHaveLength(1);
  });

  test("Retry Load restores SSE and polling after a network failure", async ({ page }) => {
    await installMockApi(page);
    let reads = 0;
    let streams = 0;
    await page.route("**/api/research/" + JOB_1, (route) => {
      if (++reads === 1) return route.abort();
      return route.fulfill({ json: makeJobDetail(JOB_1, ["alpha.com"], reads === 2 ? "running" : "completed") });
    });
    await page.route("**/api/research/" + JOB_1 + "/events*", (route) => {
      streams++;
      return route.fulfill({ status: 204 });
    });
    await page.goto("/#/workspace/" + JOB_1);
    await page.getByRole("button", { name: "Retry Load" }).click();
    await expect(page.getByRole("button", { name: "Cancel Job" })).toBeVisible();
    await expect.poll(() => streams).toBe(1);
    await expect(page.getByRole("button", { name: "Cancel Job" })).toHaveCount(0);
    expect(reads).toBe(3);
  });

  test("failed Results navigation clears data and allows recovery", async ({ page }) => {
    await installMockApi(page);
    await page.goto("/#/results/" + JOB_1);
    await expect(page.locator("table")).toContainText("alpha.com");
    await page.goto("/#/results/nonexistent-id");
    await expect(page.getByRole("alert")).toContainText("not found");
    await expect(page.locator("table")).toHaveCount(0);
    await expect(page.getByRole("link", { name: /Export/ })).toHaveCount(0);
    await expect(page.getByText(/1,200 tok/)).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Return to History" })).toBeVisible();
    await page.route("**/api/research/" + JOB_2 + "/results", (route) => route.abort(), { times: 1 });
    await page.locator("select").first().selectOption(JOB_2);
    await expect(page.getByRole("alert")).toContainText("Failed to load results");
    await page.getByRole("button", { name: "Retry Load" }).click();
    await expect(page.locator("table")).toContainText("beta.io");
  });

  for (const action of ["Refresh job status", "Cancel Job", "Retry Failed"]) {
    test(action + " cannot overwrite a newly selected job", async ({ page }) => {
      const api = await installMockApi(page);
      api.setJob1Status(action === "Retry Failed" ? "failed" : "running");
      await page.route("**/api/research/" + JOB_1 + "/events*", (route) => route.fulfill({ status: 204 }));
      await page.goto("/#/workspace/" + JOB_1);
      const button = page.getByRole("button", { name: action });
      await expect(button).toBeVisible();
      const suffix = action === "Cancel Job" ? "/cancel" : action === "Retry Failed" ? "/retry" : "";
      const path = "/api/research/" + JOB_1 + suffix;
      let release!: () => void;
      const gate = new Promise<void>((resolve) => { release = resolve; });
      await page.route("**" + path, async (route) => {
        await gate;
        await route.fulfill({ json: makeJobDetail(JOB_1, ["alpha.com"], "completed", 3) });
      });
      const request = page.waitForRequest("**" + path);
      await button.click();
      await request;
      await page.goto("/#/workspace/" + JOB_2);
      await expect(page.getByText("beta.io", { exact: true })).toBeVisible();
      const response = page.waitForResponse("**" + path);
      release();
      await (await response).finished();
      await page.waitForTimeout(150);
      await expect(page.getByText("beta.io", { exact: true })).toBeVisible();
      await expect(page.getByText(/Attempt 3/)).toHaveCount(0);
    });
  }
});
