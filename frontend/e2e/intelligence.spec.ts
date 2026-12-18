import { expect, test } from "@playwright/test";
import {
  BACKEND_URL,
  apiDevLogin,
  navBtn,
  seedIsolatedWorkspace,
  signInUi,
  uid,
} from "./helpers";

test.describe("INHERIT Proactive Project Intelligence Journeys (K-O)", () => {
  test("Journeys K-N: Health, Risks, Dependencies, Recommendations, and Proactive Alerts", async ({
    page,
    request,
  }) => {
    const seeded = await seedIsolatedWorkspace(request, "intel");
    const tag = uid("k");
    const base = `${BACKEND_URL}/organizations/${seeded.orgId}/projects/${seeded.projId}`;

    // Seed a blocked unassigned task + open question + decision without sources
    await request.post(`${base}/tasks`, {
      headers: { Authorization: `Bearer ${seeded.leadToken}` },
      data: {
        title: `Unassigned Blocker ${tag}`,
        description: "Needs owner",
        status: "blocked",
        priority: "high",
      },
    });
    await request.post(`${base}/questions`, {
      headers: { Authorization: `Bearer ${seeded.leadToken}` },
      data: {
        question: `What is the failover SLA ${tag}?`,
        priority: "high",
      },
    });
    await request.post(`${base}/decisions`, {
      headers: { Authorization: `Bearer ${seeded.leadToken}` },
      data: {
        title: `Use PostgreSQL RLS ${tag}`,
        context: "Multi-tenant SaaS",
        problem: "Cross-tenant isolation",
        chosen_solution: "FORCE ROW LEVEL SECURITY",
        rationale: "DB-enforced isolation",
        status: "accepted",
      },
    });

    await signInUi(page, seeded.leadEmail, "Lead intel");
    await navBtn(page, /Project Intelligence/i).click();

    // Journey K: Run evaluation & inspect health + open a risk + navigate to entity
    await page.getByRole("button", { name: /Run Intelligence Evaluation/i }).click();
    await expect(page.getByText(/Intelligence evaluation complete/i)).toBeVisible();
    await expect(page.getByText(/Overall Project Health/i)).toBeVisible();
    await expect(page.getByText(/attention required|at risk/i).first()).toBeVisible();

    await page.getByRole("tab", { name: /Risks/i }).click();
    await expect(page.getByText(new RegExp(`Unassigned active task: Unassigned Blocker ${tag}`))).toBeVisible();

    // Journey L: Recommendations lifecycle
    await page.getByRole("tab", { name: /Recommendations/i }).click();
    await expect(page.getByText(new RegExp(`Assign owner to task: Unassigned Blocker ${tag}`))).toBeVisible();
    await page.getByRole("button", { name: "Accept" }).first().click();
    await expect(page.getByText("Recommendation updated.")).toBeVisible();

    // Journey M: Proactive Alerts lifecycle & duplicate prevention
    await page.getByRole("tab", { name: /Alerts/i }).click();
    await expect(page.getByText(new RegExp(`Unassigned Blocker ${tag}`)).first()).toBeVisible();
    await page.getByRole("button", { name: "Acknowledge" }).first().click();
    await expect(page.getByText("Alert updated.")).toBeVisible();

    // Re-evaluating must not create duplicate alerts
    const reEval = await request.post(`${base}/intelligence/evaluate`, {
      headers: { Authorization: `Bearer ${seeded.leadToken}` },
      data: {},
    });
    expect(reEval.status()).toBe(200);
    const reEvalJson = await reEval.json();
    expect(reEvalJson.alerts.created_count).toBe(0);

    // Journey N: Knowledge Dependencies (explicit vs unknown)
    await page.getByRole("tab", { name: /Dependencies/i }).click();
    await expect(page.getByText(new RegExp(`Use PostgreSQL RLS ${tag}`)).first()).toBeVisible();
    await expect(page.getByText(/Explicit:/i)).toBeVisible();

    // Navigate to affected task entity from Risks tab (Journey K)
    await page.getByRole("tab", { name: /Risks/i }).click();
    await page.getByRole("button", { name: /Inspect task/i }).first().click();
    await expect(page.getByText(`Unassigned Blocker ${tag}`)).toBeVisible();
  });

  test("Journey O: Cross-tenant isolation, private AI exclusion, and incoming-member restriction", async ({
    request,
  }) => {
    const seeded = await seedIsolatedWorkspace(request, "intelsec");
    const outsider = await apiDevLogin(request, `outsider-${uid("o")}@inherit.local`, "Outsider");

    // Create a private_ai conversation with secret text
    const convResp = await request.post(
      `${BACKEND_URL}/organizations/${seeded.orgId}/projects/${seeded.projId}/conversations`,
      {
        headers: { Authorization: `Bearer ${seeded.leadToken}` },
        data: { title: "PRIVATE_INTEL_SECRET", visibility: "private_ai" },
      }
    );
    expect(convResp.status()).toBe(201);

    const base = `${BACKEND_URL}/organizations/${seeded.orgId}/projects/${seeded.projId}`;
    const evalResp = await request.post(`${base}/intelligence/evaluate`, {
      headers: { Authorization: `Bearer ${seeded.leadToken}` },
      data: {},
    });
    expect(evalResp.status()).toBe(200);
    expect(JSON.stringify(await evalResp.json())).not.toContain("PRIVATE_INTEL_SECRET");

    // Cross-tenant & incoming_member must be denied across all Part 19 endpoints
    for (const ep of ["risks", "dependencies", "health", "recommendations", "alerts"]) {
      const outRes = await request.get(`${base}/${ep}`, {
        headers: { Authorization: `Bearer ${outsider.token}` },
      });
      expect([403, 404]).toContain(outRes.status());

      const incRes = await request.get(`${base}/${ep}`, {
        headers: { Authorization: `Bearer ${seeded.incomingToken}` },
      });
      expect(incRes.status()).toBe(403);
    }
  });
});
