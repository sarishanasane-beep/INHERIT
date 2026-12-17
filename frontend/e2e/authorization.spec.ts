import { expect, test } from "@playwright/test";
import {
  BACKEND_URL,
  apiDevLogin,
  navBtn,
  seedIsolatedWorkspace,
  signInUi,
  signOutUi,
  uid,
} from "./helpers";

test.describe("INHERIT Authorization, Privacy & Tenant Isolation", () => {
  test("Unauthenticated requests fail closed across API and browser", async ({ page, request }) => {
    const apiResp = await request.get(`${BACKEND_URL}/organizations`);
    expect(apiResp.status()).toBe(401);

    await page.goto("/");
    await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
    await expect(page.getByLabel("Organization")).toHaveCount(0);
  });

  test("Organization owner without project membership is denied project access (403)", async ({
    request,
  }) => {
    const suffix = uid("authz-proj");
    const owner = await apiDevLogin(request, `orgowner-${suffix}@inherit.local`, "Org Owner");
    const builder = await apiDevLogin(request, `builder-${suffix}@inherit.local`, "Builder");

    const orgResp = await request.post(`${BACKEND_URL}/organizations`, {
      headers: { Authorization: `Bearer ${owner.token}` },
      data: { name: `Owner Org ${suffix}`, slug: `ownerorg-${suffix}` },
    });
    const org = await orgResp.json();

    await request.post(`${BACKEND_URL}/organizations/${org.id}/members`, {
      headers: { Authorization: `Bearer ${owner.token}` },
      data: { email: `builder-${suffix}@inherit.local`, role: "org_member" },
    });

    const projResp = await request.post(`${BACKEND_URL}/organizations/${org.id}/projects`, {
      headers: { Authorization: `Bearer ${builder.token}` },
      data: { name: `Private Proj ${suffix}`, slug: `privproj-${suffix}` },
    });
    expect(projResp.status()).toBe(201);
    const proj = await projResp.json();

    // Org owner is NOT automatically granted access to builder's project
    const tasksAttempt = await request.get(
      `${BACKEND_URL}/organizations/${org.id}/projects/${proj.id}/tasks`,
      { headers: { Authorization: `Bearer ${owner.token}` } }
    );
    expect(tasksAttempt.status()).toBe(403);
  });

  test("Cross-organization resource access returns 404/403 and isolates UI workspace", async ({
    page,
    request,
  }) => {
    const suffix = uid("authz-org");
    const wsA = await seedIsolatedWorkspace(request, `${suffix}-a`);
    const wsB = await seedIsolatedWorkspace(request, `${suffix}-b`);

    // Tenant B token cannot touch Tenant A endpoints
    const crossTasks = await request.get(
      `${BACKEND_URL}/organizations/${wsA.orgId}/projects/${wsA.projId}/tasks`,
      { headers: { Authorization: `Bearer ${wsB.leadToken}` } }
    );
    expect(crossTasks.status()).toBe(404);

    const crossHandover = await request.get(
      `${BACKEND_URL}/organizations/${wsA.orgId}/projects/${wsA.projId}/handovers`,
      { headers: { Authorization: `Bearer ${wsB.leadToken}` } }
    );
    expect(crossHandover.status()).toBe(404);

    // Tenant B UI never sees Tenant A's project
    await signInUi(page, wsB.leadEmail, `Lead ${suffix}-b`);
    await expect(page.getByRole("heading", { name: `Project ${suffix}-b` })).toBeVisible();
    await expect(page.getByText(`Project ${suffix}-a`)).toHaveCount(0);
  });

  test("Private AI conversations remain hidden from other project members", async ({
    page,
    request,
  }) => {
    const suffix = uid("authz-ai");
    const ws = await seedIsolatedWorkspace(request, suffix);

    // Lead creates a private AI conversation
    const ask = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/assistant/ask`,
      {
        headers: { Authorization: `Bearer ${ws.leadToken}` },
        data: { question: "Summarize confidential handover blockers." },
      }
    );
    expect(ask.status()).toBe(201);
    const { conversation_id } = await ask.json();

    // Departing member cannot read Lead's private conversation via API or UI
    const dep = await apiDevLogin(request, ws.departingEmail, `Departing ${suffix}`);
    const apiLeakAttempt = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/conversations/${conversation_id}/messages`,
      { headers: { Authorization: `Bearer ${dep.token}` } }
    );
    expect(apiLeakAttempt.status()).toBe(403);

    await signInUi(page, ws.departingEmail, `Departing ${suffix}`);
    await navBtn(page, /ai assistant/i).click();
    await expect(page.getByText(/no private ai threads yet/i)).toBeVisible();
  });

  test("Revoked handover grants immediately terminate onboarding and project access", async ({
    page,
    request,
  }) => {
    const suffix = uid("authz-rev");
    const ws = await seedIsolatedWorkspace(request, suffix);
    const hdrs = { Authorization: `Bearer ${ws.leadToken}` };

    // Create -> approve -> publish & grant handover via API
    const hoResp = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/handovers`,
      {
        headers: hdrs,
        data: { departing_user_id: ws.departingId, title: `Revocable ${suffix}` },
      }
    );
    const ho = await hoResp.json();
    await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/handovers/${ho.id}/approve`,
      {
        headers: hdrs,
        data: {
          handover_version_id: ho.initial_version_id,
          approval_type: "project_owner",
          reason: "Verified handover.",
        },
      }
    );
    const grantResp = await request.post(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/handovers/${ho.id}/publish-grant`,
      {
        headers: hdrs,
        data: {
          handover_version_id: ho.initial_version_id,
          grantee_user_id: ws.incomingId,
          expires_in_days: 7,
        },
      }
    );
    expect(grantResp.status()).toBe(201);

    // Confirm incoming member initially has onboarding access, then Lead revokes via UI
    await signInUi(page, ws.incomingEmail, `Incoming ${suffix}`);
    await navBtn(page, /^onboarding$/i).click();
    await expect(page.getByText(/incoming member onboarding package/i)).toBeVisible();

    await signOutUi(page);
    await signInUi(page, ws.leadEmail, `Lead ${suffix}`);
    await navBtn(page, /^handovers$/i).click();
    await page.getByRole("button", { name: /review versions/i }).first().click();
    await page.getByRole("button", { name: /revoke grant/i }).first().click();
    await page.getByRole("button", { name: /confirm revoke/i }).click();
    await expect(page.getByRole("status")).toContainText(/revoked immediately/i);

    // Incoming member must immediately lose onboarding access in both UI and direct API
    await signOutUi(page);
    await signInUi(page, ws.incomingEmail, `Incoming ${suffix}`);
    await navBtn(page, /^onboarding$/i).click();
    await expect(
      page.getByText(/no active published handover grants are currently available/i)
    ).toBeVisible();

    const revokedApi = await request.get(
      `${BACKEND_URL}/organizations/${ws.orgId}/projects/${ws.projId}/handovers/${ho.id}/onboarding`,
      { headers: { Authorization: `Bearer ${ws.incomingToken}` } }
    );
    expect(revokedApi.status()).toBe(403);
  });
});
