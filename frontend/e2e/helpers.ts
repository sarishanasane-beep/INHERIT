import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const BACKEND_URL = "http://127.0.0.1:8111/api/v1";

export function uid(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

export async function signInUi(page: Page, email: string, displayName: string): Promise<void> {
  await page.goto("/");
  await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
  await page.getByLabel(/work email/i).fill(email);
  await page.getByLabel(/display name/i).fill(displayName);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("button", { name: /sign out/i })).toBeVisible();
}

export async function signOutUi(page: Page): Promise<void> {
  await page.getByRole("button", { name: /sign out/i }).click();
  await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
}

export function navBtn(page: Page, name: RegExp) {
  return page.getByRole("navigation", { name: "Project sections" }).getByRole("button", { name });
}

export async function apiDevLogin(
  request: APIRequestContext,
  email: string,
  displayName: string
): Promise<{ token: string; userId: string }> {
  const resp = await request.post(`${BACKEND_URL}/auth/dev-login`, {
    data: { email, display_name: displayName },
  });
  expect(resp.status()).toBe(200);
  const body = await resp.json();
  return { token: body.access_token, userId: body.user_id };
}

export async function seedIsolatedWorkspace(
  request: APIRequestContext,
  suffix: string
): Promise<{
  orgId: string;
  projId: string;
  leadEmail: string;
  leadToken: string;
  leadId: string;
  departingEmail: string;
  departingId: string;
  incomingEmail: string;
  incomingToken: string;
  incomingId: string;
}> {
  const leadEmail = `lead-${suffix}@inherit.local`;
  const departingEmail = `departing-${suffix}@inherit.local`;
  const incomingEmail = `incoming-${suffix}@inherit.local`;

  const lead = await apiDevLogin(request, leadEmail, `Lead ${suffix}`);
  const departing = await apiDevLogin(request, departingEmail, `Departing ${suffix}`);
  const incoming = await apiDevLogin(request, incomingEmail, `Incoming ${suffix}`);
  const hdrs = { Authorization: `Bearer ${lead.token}` };

  const orgResp = await request.post(`${BACKEND_URL}/organizations`, {
    headers: hdrs,
    data: { name: `Org ${suffix}`, slug: `org-${suffix}` },
  });
  expect(orgResp.status()).toBe(201);
  const org = await orgResp.json();

  for (const [email, name] of [
    [departingEmail, `Departing ${suffix}`],
    [incomingEmail, `Incoming ${suffix}`],
  ]) {
    const m = await request.post(`${BACKEND_URL}/organizations/${org.id}/members`, {
      headers: hdrs,
      data: { email, display_name: name, role: "org_member" },
    });
    expect(m.status()).toBe(201);
  }

  const projResp = await request.post(`${BACKEND_URL}/organizations/${org.id}/projects`, {
    headers: hdrs,
    data: {
      name: `Project ${suffix}`,
      slug: `proj-${suffix}`,
      description: `Isolated workspace for ${suffix}`,
      tech_stack: "Python, FastAPI, React",
    },
  });
  expect(projResp.status()).toBe(201);
  const proj = await projResp.json();

  for (const [userId, role] of [
    [departing.userId, "member"],
    [incoming.userId, "incoming_member"],
  ]) {
    const pm = await request.post(
      `${BACKEND_URL}/organizations/${org.id}/projects/${proj.id}/members`,
      {
        headers: hdrs,
        data: { user_id: userId, role },
      }
    );
    expect(pm.status()).toBe(201);
  }

  return {
    orgId: org.id,
    projId: proj.id,
    leadEmail,
    leadToken: lead.token,
    leadId: lead.userId,
    departingEmail,
    departingId: departing.userId,
    incomingEmail,
    incomingToken: incoming.token,
    incomingId: incoming.userId,
  };
}
