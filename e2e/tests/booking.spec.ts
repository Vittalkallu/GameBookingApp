import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import {
  expectAccessible,
  findEmail,
  signUpAndSignIn,
  uniqueEmail,
} from "./helpers";

const BACKEND = fileURLToPath(new URL("../../backend", import.meta.url));

/** A YYYY-MM-DD date `days` from now (the demo facility is in Austin, close enough). */
function inDays(days: number): string {
  const d = new Date(Date.now() + days * 86_400_000);
  return d.toISOString().slice(0, 10);
}

test.beforeAll(() => {
  // Idempotent demo data: provides the approved "Riverside Pickleball Club".
  execFileSync("uv", ["run", "python", "-m", "app.seed"], {
    cwd: BACKEND,
    stdio: "pipe",
  });
});

test("player finds a court, books it and cancels", async ({ page }) => {
  test.slow();
  const email = uniqueEmail("player");
  const date = inDays(6);
  await signUpAndSignIn(page, email, "Bea Booker");
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeVisible();

  // --- Search
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Find a court" })
    .click();
  // The home page has a quick-search form with the same labels: wait for the real page.
  await expect(
    page.getByRole("heading", { name: "Find a court", exact: true, level: 1 }),
  ).toBeVisible();
  await page.getByLabel("City, ZIP or name").fill("Riverside");
  await page.getByLabel("Date").fill(date);
  await page.getByLabel("Sport").selectOption("pickleball");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  const result = page.getByRole("link", { name: "Riverside Pickleball Club" });
  await expect(result).toBeVisible();
  await expect(page.getByRole("heading", { name: /^1 place with open courts/ })).toBeVisible();
  await expect(page.getByText(/open slots?/)).toBeVisible();
  await expectAccessible(page);
  await result.click();

  // --- Pick the first open slot on the first court
  await expect(
    page.getByRole("heading", { name: "Riverside Pickleball Club", level: 1 }),
  ).toBeVisible();
  const court = page.getByRole("region", { name: /Pickleball 1/ });
  const open = court.locator("button[aria-pressed]:not([disabled])");
  await expect(open.first()).toBeVisible();
  await expectAccessible(page);
  const first = open.first();
  await first.click();
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Continue" }).click();

  // --- Checkout (payments simulated)
  await expect(
    page.getByRole("heading", { name: "Confirm your booking" }),
  ).toBeVisible();
  await expect(page.getByRole("timer")).toHaveText(/^\d+:\d\d$/);
  await expectAccessible(page);
  await page.getByRole("button", { name: /Confirm booking/ }).click();
  await expect(
    page.getByText("Please tick the boxes above to confirm."),
  ).toBeVisible();
  await page.getByLabel(/I accept the cancellation policy/).check();
  await page.getByLabel(/liability waiver/).check();
  await page.getByRole("button", { name: /Confirm booking/ }).click();

  // --- Confirmed
  await expect(page.getByText("You're booked!")).toBeVisible();
  await expect(page.getByText("Confirmed", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Add to calendar" }),
  ).toBeVisible();
  await expectAccessible(page);
  const mail = await findEmail(email, "Booking confirmed");
  expect(mail.Text).toContain("Riverside Pickleball Club");

  // It's in My bookings.
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "My bookings" })
    .click();
  const item = page.getByRole("link", { name: /Riverside Pickleball Club/ });
  await expect(item).toBeVisible();
  await expectAccessible(page);
  await item.click();

  // --- Cancel (frees the slot again, so reruns don't fill the calendar)
  await page.getByRole("button", { name: "Cancel booking" }).click();
  await expect(
    page.getByText(/If you cancel now you'll get back/),
  ).toBeVisible();
  await page.getByRole("button", { name: "Yes, cancel booking" }).click();
  await expect(page.getByText("You cancelled this booking")).toBeVisible();
  await expect(page.getByText("Cancelled", { exact: true })).toBeVisible();
});
