import { expect, test } from "@playwright/test";

import { PASSWORD, expectAccessible, linkFromEmail, totp, uniqueEmail } from "./helpers";

test("sign up, confirm email, sign in, edit profile, sign out", async ({ page }) => {
  const email = uniqueEmail("player");

  await page.goto("/signup");
  await expectAccessible(page);
  await page.getByLabel("Full name").fill("Erin Example");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Date of birth").fill("1994-04-12");
  await page.getByLabel(/I agree to the/).check();
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  const link = await linkFromEmail(email, "/verify-email");
  await page.goto(link.replace(/^https?:\/\/[^/]+/, ""));
  await expect(page.getByText("Email confirmed")).toBeVisible();

  await page.getByRole("link", { name: "Sign in" }).last().click();
  await expectAccessible(page);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /Welcome, Erin/ })).toBeVisible();

  await page.getByRole("link", { name: "Account" }).click();
  await expectAccessible(page);
  await page.getByLabel("City").fill("Austin");
  await page.getByLabel("Pickleball").check();
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();

  // Session survives a reload (HttpOnly cookies), then sign out ends it.
  await page.reload();
  await expect(page.getByLabel("City")).toHaveValue("Austin");
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/account");
  await expect(page).toHaveURL(/\/login\?next=%2Faccount/);
});

test("unverified accounts are told to confirm their email", async ({ page }) => {
  const email = uniqueEmail("unverified");
  await page.goto("/signup");
  await page.getByLabel("Full name").fill("Una Verified");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Date of birth").fill("1990-01-01");
  await page.getByLabel(/I agree to the/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("confirm your email");
});

test("two-step verification: enrol, then sign in with a code", async ({ page }) => {
  // Waits up to ~30 s for the next TOTP window, so it needs more than the default timeout.
  test.slow();
  const email = uniqueEmail("mfa");
  await page.goto("/signup");
  await page.getByLabel("Full name").fill("Max Factor");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Date of birth").fill("1988-08-08");
  await page.getByLabel(/I agree to the/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await page.goto((await linkFromEmail(email, "/verify-email")).replace(/^https?:\/\/[^/]+/, ""));
  await expect(page.getByText("Email confirmed")).toBeVisible();

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeVisible();

  await page.goto("/account/two-step");
  await page.getByRole("button", { name: "Start setup" }).click();
  const secret = (await page.locator("code").textContent())!.trim();
  await expectAccessible(page);
  await page.getByLabel(/6-digit code/).fill(totp(secret));
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByText("Two-step verification is on")).toBeVisible();
  await expect(page.getByRole("list", { name: "Recovery codes" }).getByRole("listitem")).toHaveCount(10);

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Two-step verification" })).toBeVisible();
  // Codes can't be reused, so wait for the next 30-second window.
  const next = 30_000 - (Date.now() % 30_000) + 500;
  await page.waitForTimeout(next);
  await page.getByLabel("Verification code").fill(totp(secret));
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeVisible();
});
