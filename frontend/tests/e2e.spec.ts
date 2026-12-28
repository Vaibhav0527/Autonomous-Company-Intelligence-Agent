import { expect, test, type Page } from "@playwright/test";

// Keep offline test runs independent of third-party font availability.
test.beforeEach(async ({ page }) => {
  await page.route("https://fonts.googleapis.com/**", (route) =>
    route.fulfill({ contentType: "text/css", body: "" }));
});

const VIEWPORTS = [
  { name: "1440x900", width: 1440, height: 900 },
  { name: "1280x800", width: 1280, height: 800 },
  { name: "768x1024", width: 768, height: 1024 },
  { name: "390x844", width: 390, height: 844 },
  { name: "360x800", width: 360, height: 800 },
] as const;

const SAMPLE_JOB_ID = "demo-1111-2222-3333-444444444444";

async function installDeterministicDemoApi(page: Page) {
  const sampleResults = [
    {
      result_id: 1,
      result: {
        domain: "postman.com",
        status: "completed",
        intelligence: {
          company_name: "Postman",
          domain: "postman.com",
          company_overview:
            "Postman is an API platform for building and using APIs. It serves engineering teams worldwide.",
          target_audience_icp: "API developers and platform teams",
          contact_info: { emails: ["info@postman.com"], emails_availability: "available" },
          leadership: [
            {
              name: "Abhinav Asthana",
              role: "CEO and co-founder",
              linkedin_url: "https://www.linkedin.com/in/abhinavasthana",
            },
          ],
          leadership_availability: "available",
          confidence_score: 0.92,
          extraction_status: "complete",
          sources: [
            {
              url: "https://www.postman.com/company/about-postman/",
              page_category: "about",
              field_name: "leadership",
              excerpt: "Abhinav Asthana, CEO and co-founder",
              source_type: "website",
            },
          ],
        },
        pages_discovered: 94,
        pages_crawled: 8,
        pages_visited: 8,
        duration_ms: 60000,
        token_usage: {
          provider: "gemini",
          model: "gemini-3.5-flash-lite",
          prompt_tokens: 9000,
          completion_tokens: 500,
          total_tokens: 9500,
          llm_requests: 1,
          search_requests: 3,
          estimated_cost_usd: 0.00395,
          estimated_search_cost_usd: null,
          currency: "USD",
        },
        execution_trace: [{ step: 1, node: "finalize", outcome: "completed", duration_ms: 0 }],
        warnings: [],
        error: null,
      },
    },
    {
      result_id: 2,
      result: {
        domain: "supabase.com",
        status: "completed",
        intelligence: {
          company_name: "Supabase",
          domain: "supabase.com",
          company_overview:
            "Supabase is an open-source Postgres development platform. It serves developers building scalable apps.",
          target_audience_icp: "Full-stack developers and startups",
          contact_info: { emails: ["privacy@supabase.com"], emails_availability: "available" },
          leadership: [],
          leadership_availability: "confirmed_empty",
          confidence_score: 0.72,
          extraction_status: "complete",
          sources: [],
        },
        pages_discovered: 181,
        pages_crawled: 10,
        pages_visited: 10,
        duration_ms: 74000,
        token_usage: {
          provider: "gemini",
          model: "gemini-3.5-flash-lite",
          prompt_tokens: 19000,
          completion_tokens: 600,
          total_tokens: 19600,
          llm_requests: 2,
          search_requests: 1,
          estimated_cost_usd: 0.0072,
          estimated_search_cost_usd: null,
          currency: "USD",
        },
        execution_trace: [],
        warnings: [],
        error: null,
      },
    },
    {
      result_id: 3,
      result: {
        domain: "vapi.ai",
        status: "completed",
        intelligence: {
          company_name: "Vapi",
          domain: "vapi.ai",
          company_overview:
            "Vapi provides a voice AI platform for developers. It serves engineering teams automating voice workflows.",
          target_audience_icp: "Voice AI engineering teams",
          contact_info: { emails: ["support@vapi.ai"], emails_availability: "available" },
          leadership: [],
          leadership_availability: "confirmed_empty",
          confidence_score: 0.72,
          extraction_status: "complete",
          sources: [],
        },
        pages_discovered: 45,
        pages_crawled: 10,
        pages_visited: 10,
        duration_ms: 81000,
        token_usage: {
          provider: "gemini",
          model: "gemini-3.5-flash-lite",
          prompt_tokens: 9700,
          completion_tokens: 550,
          total_tokens: 10250,
          llm_requests: 2,
          search_requests: 1,
          estimated_cost_usd: 0.00428,
          estimated_search_cost_usd: null,
          currency: "USD",
        },
        execution_trace: [],
        warnings: [],
        error: null,
      },
    },
  ];

  const jobSummary = {
    job_id: SAMPLE_JOB_ID,
    status: "completed",
    domains: ["postman.com", "supabase.com", "vapi.ai"],
    total_domains: 3,
    completed_domains: 3,
    current_attempt: 1,
    retry_count: 0,
    max_pages_per_domain: 10,
    enable_external_search: true,
    total_token_usage: {
      provider: "gemini",
      model: "gemini-3.5-flash-lite",
      prompt_tokens: 37700,
      completion_tokens: 1650,
      total_tokens: 39350,
      llm_requests: 5,
      search_requests: 5,
      estimated_cost_usd: 0.01543,
      estimated_search_cost_usd: null,
      currency: "USD",
    },
    error: null,
    created_at: "2026-12-28T03:00:00Z",
    started_at: "2026-12-28T03:00:01Z",
    updated_at: "2026-12-28T03:02:00Z",
    completed_at: "2026-12-28T03:02:00Z",
  };

  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;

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
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [jobSummary], total: 1, page: 1, page_size: 20 }),
      });
    }

    if (path === `/api/research/${SAMPLE_JOB_ID}`) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...jobSummary,
          results: sampleResults.map((i) => i.result),
        }),
      });
    }

    if (path === `/api/research/${SAMPLE_JOB_ID}/results`) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          job_id: SAMPLE_JOB_ID,
          status: "completed",
          total_domains: 3,
          completed_domains: 3,
          total_token_usage: jobSummary.total_token_usage,
          results: sampleResults,
        }),
      });
    }

    if (path === "/api/companies/1") {
      const r = sampleResults[0].result;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          result_id: 1,
          job_id: SAMPLE_JOB_ID,
          domain: r.domain,
          status: "completed",
          company_name: r.intelligence.company_name,
          company_overview: r.intelligence.company_overview,
          target_audience_icp: r.intelligence.target_audience_icp,
          emails: r.intelligence.contact_info.emails,
          leadership: r.intelligence.leadership,
          linkedin_profiles: ["https://www.linkedin.com/in/abhinavasthana"],
          sources: r.intelligence.sources,
          confidence_score: r.intelligence.confidence_score,
          confidence_breakdown: { completeness: 0.45, total: 0.92 },
          extraction_status: "complete",
          pages_discovered: r.pages_discovered,
          pages_crawled: r.pages_crawled,
          pages_visited: r.pages_visited,
          duration_ms: r.duration_ms,
          token_usage: r.token_usage,
          execution_trace: r.execution_trace,
          warnings: [],
          intelligence: r.intelligence,
          error: null,
          created_at: jobSummary.created_at,
          started_at: jobSummary.started_at,
          updated_at: jobSummary.updated_at,
          completed_at: jobSummary.completed_at,
        }),
      });
    }

    if (path === "/api/analytics") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_jobs: 1,
          total_companies: 3,
          successful_domains: 3,
          failed_domains: 0,
          cancelled_domains: 0,
          interrupted_jobs: 0,
          partial_enrichment_domains: 0,
          retried_executions: 0,
          success_rate: 1.0,
          average_confidence: 0.7867,
          average_duration_ms: 71666.67,
          total_pages_crawled: 28,
          prompt_tokens: 37700,
          completion_tokens: 1650,
          total_tokens: 39350,
          llm_requests: 5,
          search_requests: 5,
          estimated_llm_cost_usd: 0.01543,
          estimated_search_cost_usd: null,
          currency: "USD",
          daily_activity: [{ date: "2026-12-28", jobs: 1, companies: 3 }],
          provider_model_usage: [
            { provider: "gemini", model: "gemini-3.5-flash-lite", requests: 5, total_tokens: 39350 },
          ],
        }),
      });
    }

    return route.fulfill({ status: 404, body: "{}" });
  });
}

test.describe("LeadScope Phase 7 UI & API Integration", () => {
  test("navigates all 7 pages cleanly and checks zero overflow across 5 viewports", async ({
    page,
  }) => {
    await installDeterministicDemoApi(page);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await expect(
      page.getByRole("heading", { name: /Structured company intelligence/i }),
    ).toBeVisible();

    await page.getByRole("button", { name: /Load sample domains/i }).click();
    const textarea = page.locator("#home-domains-input");
    await expect(textarea).toHaveValue(/postman\.com/);
    await expect(textarea).toHaveValue(/supabase\.com/);
    await expect(textarea).toHaveValue(/vapi\.ai/);

    await page.getByRole("link", { name: "Results" }).click();
    await expect(page.getByRole("heading", { name: "Research Results" })).toBeVisible();
    await expect(page.locator("table").getByText("postman.com")).toBeVisible();
    await expect(page.locator("table").getByText("supabase.com")).toBeVisible();
    await expect(page.locator("table").getByText("vapi.ai")).toBeVisible();

    await page.getByRole("button", { name: /Inspect/i }).first().click();
    await expect(page.getByRole("heading", { name: "Company Overview" })).toBeVisible();
    await expect(page.getByRole("heading", { name: /Leadership/i })).toBeVisible();

    await page.getByRole("link", { name: "History" }).click();
    await expect(page.getByRole("heading", { name: "Research History" })).toBeVisible();

    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page.getByRole("heading", { name: "Research Analytics" })).toBeVisible();
    await expect(page.getByText("Total Tokens")).toBeVisible();

    await page.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { name: "System Configuration" })).toBeVisible();
    await expect(page.getByText(/Keys remain server-side/i)).toBeVisible();

    await page.getByRole("link", { name: "Workspace" }).click();
    await expect(page.getByRole("heading", { name: "Live Research Pipeline" })).toBeVisible();

    const screens = [
      ["", "Structured company intelligence"],
      ["results/" + SAMPLE_JOB_ID, "Research Results"],
      ["companies/1", "Company Overview"],
      ["history", "Research History"],
      ["analytics", "Research Analytics"],
      ["settings", "System Configuration"],
      ["workspace/" + SAMPLE_JOB_ID, "Live Research Pipeline"],
    ] as const;
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      for (const [path, title] of screens) {
        await page.goto("/#/" + path);
        await expect(page.getByRole("heading", { name: new RegExp(title, "i") })).toBeVisible();
        if (path.startsWith("results/") || path === "history") {
          await expect(page.locator("tbody tr").first()).toBeAttached();
        }
        if (path.startsWith("workspace/")) {
          await expect(page.getByText(/Attempt 1/)).toBeVisible();
        }
        await page.evaluate(() => document.fonts.ready.then(() => true));
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
        );
        expect(overflow, "Horizontal overflow on " + title + " at " + vp.name).toBe(false);
      }
    }

    expect(consoleErrors).toEqual([]);
  });
});
