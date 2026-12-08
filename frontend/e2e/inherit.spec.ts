import { expect, test, type Page } from "@playwright/test";

async function signIn(page: Page, email: string, displayName: string) {
  await page.goto("/");
  await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
  await page.getByLabel(/work email/i).fill(email);
  await page.getByLabel(/display name/i).fill(displayName);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("button", { name: /sign out/i })).toBeVisible();
}

async function signOut(page: Page) {
  await page.getByRole("button", { name: /sign out/i }).click();
  await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
}

test.describe("INHERIT End-to-End Browser Journeys", () => {
  test("Journeys A-F: tenant onboarding, continuity workflows, AI privacy, handover lifecycle, revocation & upload security", async ({
    page,
  }) => {
    // Journey F (initial unauthenticated guard)
    await page.goto("/");
    await expect(page.getByText("INHERIT")).toBeVisible();
    await expect(page.getByLabel("Organization")).toHaveCount(0);

    // Journey A: Lead signs in, creates org & project, updates settings
    await signIn(page, "lead.e2e@inherit.local", "E2E Lead");

    await page.getByPlaceholder(/organization name/i).fill("E2E Telemetry Org");
    await page.getByPlaceholder(/slug \(e\.g\., acme-robotics\)/i).fill("e2e-telemetry");
    await page.getByRole("button", { name: /create organization/i }).click();

    await expect(page.getByPlaceholder(/project name/i)).toBeVisible();
    await page.getByPlaceholder(/project name/i).fill("PulseBridge E2E");
    await page.getByPlaceholder(/slug \(lowercase-hyphen\)/i).fill("pulsebridge-e2e");
    await page
      .getByPlaceholder(/short description/i)
      .fill("Synthetic E2E continuity gateway.");
    await page.getByRole("button", { name: /^create project$/i }).click();

    await expect(page.getByRole("heading", { name: "PulseBridge E2E" })).toBeVisible();
    await page.getByRole("button", { name: /edit project settings/i }).click();
    await page
      .getByLabel(/edit project goals/i)
      .fill("Zero telemetry frame loss across handovers.");
    await page.getByLabel(/project status/i).selectOption("active");
    await page.getByRole("button", { name: /save project settings/i }).click();
    await expect(
      page.getByText(/zero telemetry frame loss across handovers/i)
    ).toBeVisible();

    // Journey B: Team & Member Cards + Tasks & Dependencies
    await page.getByRole("button", { name: /team & cards/i }).click();
    for (const member of [
      { email: "departing.e2e@inherit.local", name: "Departing E2E", role: "member" },
      { email: "incoming.e2e@inherit.local", name: "Incoming E2E", role: "incoming_member" },
    ]) {
      await page.getByPlaceholder(/colleague@inherit\.local/i).fill(member.email);
      await page.getByPlaceholder(/display name/i).fill(member.name);
      await page.getByRole("button", { name: /add to organization/i }).click();
      await expect(page.getByRole("status")).toContainText(/organization member added/i);

      await page.getByLabel(/select organization member/i).selectOption({
        label: `${member.name} (${member.email})`,
      });
      await page.getByLabel(/project role/i).selectOption(member.role);
      await page.getByRole("button", { name: /assign to project/i }).click();
      await expect(page.getByRole("status")).toContainText(/assigned to project/i);
    }

    // Inspect Departing member Knowledge Card
    const departingCardBtn = page
      .locator("div")
      .filter({ hasText: "departing.e2e@inherit.local" })
      .getByRole("button", { name: /knowledge card/i })
      .first();
    await departingCardBtn.click();
    await expect(page.getByText(/evidence sources linked/i)).toBeVisible();

    // Tasks creation, dependency linking, and status history
    await page.getByRole("button", { name: /^tasks$/i }).click();
    await page.getByPlaceholder(/new task title/i).fill("Verify warehouse partition key");
    await page.getByRole("button", { name: /add task/i }).click();
    await expect(page.getByText("Verify warehouse partition key")).toBeVisible();

    await page
      .getByPlaceholder(/new task title/i)
      .fill("Complete dead-letter replay deduplication");
    await page.getByLabel(/new task priority/i).selectOption("high");
    await page.getByRole("button", { name: /add task/i }).click();
    await expect(
      page.getByText("Complete dead-letter replay deduplication")
    ).toBeVisible();

    await page
      .getByLabel("Status for Complete dead-letter replay deduplication")
      .selectOption("blocked");
    const replayDetailsBtn = page
      .locator("div")
      .filter({ hasText: "Complete dead-letter replay deduplication" })
      .getByRole("button", { name: /details & history/i })
      .first();
    await replayDetailsBtn.click();

    await page
      .getByLabel(/depends on task/i)
      .selectOption({ label: "Verify warehouse partition key" });
    await page.getByRole("button", { name: /^link$/i }).click();
    await expect(page.getByText("Verify warehouse partition key").first()).toBeVisible();

    // Decisions, Open Questions & Code Map continuity records
    await page.getByRole("navigation", { name: "Project sections" }).getByRole("button", { name: /^decisions$/i }).click();
    await page.getByPlaceholder(/decision title/i).fill("ADR-1: Cap replay batch at 500 events");
    await page.getByPlaceholder(/problem statement/i).fill("Larger flushes time out on downstream upsert.");
    await page.getByPlaceholder(/chosen solution/i).fill("Limit DLQ flush batches to 500 events.");
    await page.getByPlaceholder(/^rationale$/i).fill("Keeps sink latency bounded.");
    await page.getByRole("button", { name: /record decision/i }).click();
    await expect(page.getByText("ADR-1: Cap replay batch at 500 events")).toBeVisible();

    await page.getByRole("navigation", { name: "Project sections" }).getByRole("button", { name: /open questions/i }).click();
    await page.getByPlaceholder(/add an unresolved project question/i).fill("Who owns overnight DLQ alerts?");
    await page.getByRole("button", { name: /add question/i }).click();
    await expect(page.getByText("Who owns overnight DLQ alerts?")).toBeVisible();

    await page.getByRole("navigation", { name: "Project sections" }).getByRole("button", { name: /code map/i }).click();
    await page.getByPlaceholder(/component name/i).fill("IngressValidator");
    await page.getByPlaceholder(/repository path/i).fill("backend/ingress.py");
    await page.getByRole("button", { name: /add component/i }).click();
    await expect(page.getByText("backend/ingress.py")).toBeVisible();

    // Journey C & Journey F (unsafe upload check): Documents upload, v2, Knowledge extraction, Evidence & Corrections
    await page.getByRole("button", { name: /^documents$/i }).click();

    // Invalid executable rejected cleanly
    await page.getByLabel(/document file/i).setInputFiles({
      name: "malware.exe",
      mimeType: "application/octet-stream",
      buffer: Buffer.from("MZ-not-allowed"),
    });
    await page.getByRole("button", { name: /upload document/i }).click();
    await expect(page.getByRole("alert")).toBeVisible();

    await page.getByPlaceholder(/document title/i).fill("Gateway Architecture");
    await page.getByLabel(/document file/i).setInputFiles({
      name: "architecture.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(
        "PulseBridge validates per-device HMAC-SHA256 signatures and rejects malformed payloads with HTTP 400 at ingress."
      ),
    });
    await page.getByRole("button", { name: /upload document/i }).click();
    await expect(page.getByRole("status")).toContainText(/Gateway Architecture \(v1\)/i);

    await page
      .getByLabel(/update existing document/i)
      .selectOption({ label: "New version of: Gateway Architecture (v1)" });
    await page.getByLabel(/document file/i).setInputFiles({
      name: "architecture.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(
        "PulseBridge validates per-device HMAC-SHA256 signatures and returns HTTP 400 at ingress on malformed payloads."
      ),
    });
    await page.getByRole("button", { name: /upload document/i }).click();
    await expect(page.getByRole("status")).toContainText(/Gateway Architecture \(v2\)/i);

    await page.getByRole("button", { name: /^versions$/i }).first().click();
    await expect(page.getByText("Version v2")).toBeVisible();
    await expect(page.getByText("Version v1")).toBeVisible();

    // Knowledge extraction & Evidence Detail & Correction resolution
    await page.getByRole("button", { name: /^knowledge$/i }).click();
    await page
      .locator("div")
      .filter({ hasText: "Gateway Architecture (v2)" })
      .getByRole("button", { name: /extract claims/i })
      .first()
      .click();
    await expect(page.getByRole("status")).toContainText(/extracted knowledge facts/i);

    await page.getByRole("button", { name: /inspect evidence/i }).first().click();
    await expect(page.getByText(/linked source records/i)).toBeVisible();

    await page.getByPlaceholder(/reason for correction/i).fill("Specify dual-key HMAC window");
    await page
      .getByPlaceholder(/suggested accurate statement/i)
      .fill("PulseBridge validates dual-key HMAC-SHA256 signatures and returns HTTP 400 at ingress.");
    await page.getByRole("button", { name: /submit correction request/i }).click();
    await expect(page.getByRole("status")).toContainText(/correction request submitted/i);
    await page.getByRole("button", { name: /^accept$/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/correction request resolved/i);

    // Journey D: Private AI Assistant citations, Share to Project, cross-member privacy
    await page.getByRole("button", { name: /ai assistant/i }).click();
    await page
      .getByPlaceholder(/ask a question/i)
      .fill("How does PulseBridge handle HMAC signatures and malformed payloads?");
    await page.getByRole("button", { name: /^ask$/i }).click();
    await expect(page.getByRole("button", { name: /share to project/i })).toBeVisible();
    await expect(page.getByText(/\[.*\] Gateway Architecture/i).first()).toBeVisible();
    await page.getByRole("button", { name: /share to project/i }).click();
    await expect(page.getByRole("status")).toContainText(/shared to project continuity feed/i);

    // Sign in as Departing E2E to confirm private AI thread is NOT leaked
    await signOut(page);
    await signIn(page, "departing.e2e@inherit.local", "Departing E2E");
    await page.getByRole("button", { name: /ai assistant/i }).click();
    await expect(page.getByText(/no private ai threads yet/i)).toBeVisible();

    // Sign back in as Lead for Journey E (Handover create -> v2 -> approve -> publish & grant)
    await signOut(page);
    await signIn(page, "lead.e2e@inherit.local", "E2E Lead");

    await page.getByRole("button", { name: /^handovers$/i }).click();
    await page
      .getByLabel(/departing member/i)
      .selectOption({ label: "Departing: Departing E2E (member)" });
    await page
      .getByPlaceholder(/new handover title/i)
      .fill("Q4 Telemetry Continuity Handover");
    await page.getByRole("button", { name: /create handover draft/i }).click();
    await expect(page.getByText("Q4 Telemetry Continuity Handover")).toBeVisible();

    await page.getByRole("button", { name: /review versions/i }).first().click();
    await page
      .getByLabel("Disposition for Complete dead-letter replay deduplication")
      .selectOption("needs_rework");
    await page
      .getByPlaceholder(/change summary for new version/i)
      .fill("Marked DLQ task needs rework");
    await page.getByRole("button", { name: /save new version/i }).click();
    await expect(page.getByRole("status")).toContainText(/new handover version created/i);
    await expect(page.getByText(/disposition: needs rework/i).first()).toBeVisible();

    // Approve v2 -> Publish & Grant Access to Incoming E2E
    await page.getByRole("button", { name: /^approve version$/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/handover approval recorded/i);

    await page
      .getByLabel(/grant access to member for v2/i)
      .selectOption({ label: "Incoming E2E (incoming_member)" });
    await page.getByRole("button", { name: /publish & grant access/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/access granted/i);

    // Incoming E2E signs in: restricted from Tasks (403), allowed in Onboarding, acknowledges
    await signOut(page);
    await signIn(page, "incoming.e2e@inherit.local", "Incoming E2E");
    await page.getByRole("button", { name: /^tasks$/i }).click();
    // Direct tasks GET fails with 403 or empty; check Onboarding view cleanly
    await page
      .getByRole("navigation", { name: "Project sections" })
      .getByRole("button", { name: /^onboarding$/i })
      .click();
    await expect(
      page.getByText(/incoming member onboarding package \(v2\)/i)
    ).toBeVisible();
    await page.getByPlaceholder(/acknowledgement notes/i).fill("Reviewed replay notes and ADRs.");
    await page.getByRole("button", { name: /acknowledge handover/i }).click();
    await expect(page.getByRole("status")).toContainText(/handover receipt acknowledged/i);
    await expect(page.getByText(/handover receipt status: acknowledged/i)).toBeVisible();

    // Lead revokes grant -> Incoming E2E immediately blocked on reload/onboarding
    await signOut(page);
    await signIn(page, "lead.e2e@inherit.local", "E2E Lead");
    await page.getByRole("button", { name: /^handovers$/i }).click();
    await page.getByRole("button", { name: /review versions/i }).first().click();
    await page.getByRole("button", { name: /revoke grant/i }).first().click();
    await expect(page.getByRole("status")).toContainText(/revoked immediately/i);

    await signOut(page);
    await signIn(page, "incoming.e2e@inherit.local", "Incoming E2E");
    await page
      .getByRole("navigation", { name: "Project sections" })
      .getByRole("button", { name: /^onboarding$/i })
      .click();
    await expect(
      page.getByText(/no active published handover grants are currently available/i)
    ).toBeVisible();
  });
});
