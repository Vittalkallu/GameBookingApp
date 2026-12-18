import { createHmac } from "node:crypto";

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

const MAILPIT = "http://localhost:8025/api/v1";

export function uniqueEmail(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
}

/** Poll Mailpit for the newest message to `to` and return the first link matching `path`. */
export async function linkFromEmail(to: string, path: string): Promise<string> {
  for (let i = 0; i < 40; i++) {
    const res = await fetch(`${MAILPIT}/search?query=${encodeURIComponent(`to:"${to}"`)}`);
    const body = (await res.json()) as { messages: { ID: string }[] };
    for (const m of body.messages ?? []) {
      const msg = (await (await fetch(`${MAILPIT}/message/${m.ID}`)).json()) as { Text: string };
      const match = msg.Text.match(new RegExp(`https?://[^\\s]+${path}\\?token=[A-Za-z0-9_-]+`));
      if (match) return match[0];
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`No ${path} email for ${to}`);
}

/** RFC 6238 TOTP (SHA-1, 6 digits, 30 s), matching authenticator apps. */
export function totp(secretBase32: string, at = Date.now()): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secretBase32.replace(/=+$/, "").toUpperCase()) {
    bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  }
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const h = createHmac("sha1", key).update(counter).digest();
  const offset = h[h.length - 1]! & 0xf;
  const code = (h.readUInt32BE(offset) & 0x7fffffff) % 1_000_000;
  return code.toString().padStart(6, "0");
}

/** Fail on any WCAG 2.1 A/AA violation detected by axe. */
export async function expectAccessible(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

export const PASSWORD = "e2e-correct-horse-battery";

/** Sign up through the UI, confirm the email via Mailpit, and sign in. */
export async function signUpAndSignIn(page: Page, email: string, name: string): Promise<void> {
  await page.goto("/signup");
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Date of birth").fill("1985-03-15");
  await page.getByLabel(/I agree to the/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto((await linkFromEmail(email, "/verify-email")).replace(/^https?:\/\/[^/]+/, ""));
  await expect(page.getByText("Email confirmed")).toBeVisible();
  await signIn(page, email);
}

export async function signIn(page: Page, email: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Turn on two-step verification for the signed-in user. Returns the TOTP secret. */
export async function enrolMfa(page: Page): Promise<string> {
  await page.goto("/account/two-step");
  await page.getByRole("button", { name: "Start setup" }).click();
  const secret = (await page.locator("code").textContent())!.trim();
  await page.getByLabel(/6-digit code/).fill(totp(secret));
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByText("Two-step verification is on")).toBeVisible();
  return secret;
}

/** Newest email to `to` whose subject contains `subject` (polls Mailpit). */
export async function findEmail(
  to: string,
  subject: string,
): Promise<{ Subject: string; Text: string }> {
  for (let i = 0; i < 40; i++) {
    const query = encodeURIComponent(`to:"${to}" subject:"${subject}"`);
    const body = (await (await fetch(`${MAILPIT}/search?query=${query}`)).json()) as {
      messages: { ID: string }[];
    };
    const first = body.messages?.[0];
    if (first)
      return (await (await fetch(`${MAILPIT}/message/${first.ID}`)).json()) as {
        Subject: string;
        Text: string;
      };
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`No "${subject}" email for ${to}`);
}
