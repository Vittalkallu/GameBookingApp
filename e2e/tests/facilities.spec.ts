import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import {
  PASSWORD,
  enrolMfa,
  expectAccessible,
  findEmail,
  signIn,
  signUpAndSignIn,
  uniqueEmail,
} from "./helpers";

const BACKEND = fileURLToPath(new URL("../../backend", import.meta.url));

/** Platform owners are created from the CLI only. */
function createOwner(email: string): void {
  execFileSync(
    "uv",
    ["run", "python", "-m", "app.cli", "create-owner", "--email", email, "--name", "E2E Owner"],
    {
      cwd: BACKEND,
      env: { ...process.env, OWNER_PASSWORD: PASSWORD },
      stdio: "pipe",
    },
  );
}

test("manager onboards a facility and the owner approves it", async ({ page, browser }) => {
  test.slow();
  const managerEmail = uniqueEmail("manager");
  const facilityName = `E2E Courts ${Date.now()}`;

  // --- Manager: account + two-step verification, then register a facility.
  await signUpAndSignIn(page, managerEmail, "Mona Manager");
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeVisible();
  await enrolMfa(page);

  await page.getByRole("link", { name: "List your facility" }).click();
  await expectAccessible(page);
  await page.getByLabel("Facility name").fill(facilityName);
  await page.getByLabel("Time zone").selectOption("America/Chicago");
  await page.getByRole("button", { name: "Create draft" }).click();

  // Details
  await expect(page.getByRole("heading", { name: facilityName })).toBeVisible();
  await expectAccessible(page);
  await page.getByLabel("Description").fill("Four indoor pickleball courts with great lighting.");
  await page.getByLabel("Phone").fill("+1 512 555 0177");
  await page.getByLabel("Street address").fill("500 Congress Ave");
  await page.getByLabel("City").fill("Austin");
  await page.getByLabel("State").fill("TX");
  await page.getByLabel("ZIP code").fill("78701");
  await page.getByLabel("Standard hourly rate (USD)").fill("24");
  await page.getByLabel("Parking").check();
  await page.getByRole("button", { name: "Save details" }).click();
  await expect(page.getByText("Details saved.")).toBeVisible();

  // Courts
  await page
    .getByRole("navigation", { name: "Facility sections" })
    .getByRole("link", { name: "Courts" })
    .click();
  await expect(page.getByText("No courts yet")).toBeVisible();
  await expectAccessible(page);
  await page.getByLabel("Name").fill("Court 1");
  await page.getByLabel("Sport").selectOption("pickleball");
  await page.getByRole("button", { name: "Add court" }).click();
  await expect(page.getByRole("list", { name: "Courts" })).toContainText("Court 1");

  // Hours: open every day 08:00-22:00.
  await page
    .getByRole("navigation", { name: "Facility sections" })
    .getByRole("link", { name: "Schedule" })
    .click();
  for (const day of [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
  ]) {
    await page.getByRole("button", { name: `Add hours for ${day}` }).click();
  }
  await expect(page.getByLabel("Monday opens")).toHaveValue("08:00");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save hours" }).click();
  await expect(page.getByText("Opening hours saved.")).toBeVisible();

  // Pricing: weekday peak and preview.
  await page
    .getByRole("navigation", { name: "Facility sections" })
    .getByRole("link", { name: "Pricing" })
    .click();
  await page.getByRole("button", { name: "Add rule" }).click();
  await page.getByLabel("Name").fill("Peak");
  await page.getByLabel("Hourly rate (USD)").fill("30");
  await page.getByLabel("From").fill("17:00");
  await page.getByLabel("Until").fill("21:00");
  for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
    await page.getByLabel(day, { exact: true }).check();
  }
  await page.getByRole("button", { name: "Add rule" }).click();
  await expect(page.getByRole("list", { name: "Pricing rules" })).toContainText("Peak · $30.00/h");
  const preview = page.locator("details").first();
  await expect(preview.getByRole("cell", { name: "$24.00" }).first()).toBeVisible();
  await expectAccessible(page);

  // Submit
  await page
    .getByRole("navigation", { name: "Facility sections" })
    .getByRole("link", { name: "Overview" })
    .click();
  await expect(page.getByText("Everything's in place")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Submit for review" }).click();
  await expect(page.getByText("Awaiting review").first()).toBeVisible();

  // --- Owner: review queue → approve.
  const ownerEmail = uniqueEmail("owner");
  createOwner(ownerEmail);
  const ownerContext = await browser.newContext(test.info().project.use);
  const owner = await ownerContext.newPage();
  await signIn(owner, ownerEmail);
  await expect(owner.getByRole("heading", { name: /Welcome/ })).toBeVisible();
  // CLI-created owners finish onboarding (date of birth + terms) before using signed-in pages.
  await owner.goto("/account");
  await owner.getByLabel("Date of birth").fill("1980-01-01");
  await owner.getByRole("checkbox").check();
  await owner.getByRole("button", { name: "Continue" }).click();
  await expect(owner.getByRole("heading", { name: /Welcome/ })).toBeVisible();
  await enrolMfa(owner);

  await owner.goto("/admin/facilities");
  await expectAccessible(owner);
  await owner.getByRole("link", { name: new RegExp(facilityName) }).click();
  await expect(owner.getByRole("heading", { name: facilityName })).toBeVisible();
  await expect(owner.getByText("Mona Manager")).toBeVisible();
  await expectAccessible(owner);
  await owner.getByRole("button", { name: "Approve" }).click();
  await expect(owner.getByText("Approved").first()).toBeVisible();
  await ownerContext.close();

  // --- Manager is told by email and sees the new status.
  const mail = await findEmail(managerEmail, "is approved");
  expect(mail.Text).toContain(facilityName);
  await page.reload();
  await expect(page.getByText("Your facility is approved")).toBeVisible();

  // --- Manager sets refund tiers and sees the (empty) bookings day view.
  const sections = page.getByRole("navigation", { name: "Facility sections" });
  await sections.getByRole("link", { name: "Pricing" }).click();
  await page.getByRole("button", { name: "Add tier" }).click();
  await page.getByLabel("Tier 2: at least (hours before)").fill("4");
  await page.getByLabel("Tier 2: refund (%)").fill("50");
  await expect(page.getByText("4 hours to 24 hours before: 50% refund")).toBeVisible();
  await page.getByRole("button", { name: "Save policy" }).click();
  await expect(page.getByText("Cancellation policy saved.")).toBeVisible();
  await expectAccessible(page);
  await sections.getByRole("link", { name: "Bookings" }).click();
  await expect(page.getByText("No bookings this day")).toBeVisible();
  await expectAccessible(page);
});

test("staff accept an invite and get a read-only view", async ({ page, browser }) => {
  test.slow();
  const managerEmail = uniqueEmail("mgr2");
  const staffEmail = uniqueEmail("staff");
  await signUpAndSignIn(page, managerEmail, "Max Manager");
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeVisible();
  await enrolMfa(page);
  await page.goto("/manage");
  await page.getByLabel("Facility name").fill(`Invite Club ${Date.now()}`);
  await page.getByRole("button", { name: "Create draft" }).click();
  await page
    .getByRole("navigation", { name: "Facility sections" })
    .getByRole("link", { name: "Team" })
    .click();
  await expect(page.getByRole("heading", { name: "Invite someone" })).toBeVisible();
  await page.getByLabel(/^Email/).fill(staffEmail);
  await page.getByRole("button", { name: "Send invite" }).click();
  await expect(page.getByText(`Invite sent to ${staffEmail}`)).toBeVisible();
  await expectAccessible(page);

  const staffContext = await browser.newContext(test.info().project.use);
  const staff = await staffContext.newPage();
  await signUpAndSignIn(staff, staffEmail, "Sky Staff");
  await expect(staff.getByRole("heading", { name: /Welcome/ })).toBeVisible();
  const invite = await findEmail(staffEmail, "invited you");
  const link = invite.Text.match(/https?:\/\/[^\s]+\/invites\/accept\?token=[A-Za-z0-9_-]+/)![0];
  await staff.goto(link.replace(/^https?:\/\/[^/]+/, ""));
  await expectAccessible(staff);
  await staff.getByRole("button", { name: "Accept invite" }).click();
  const tabs = staff.getByRole("navigation", { name: "Facility sections" });
  await expect(tabs.getByRole("link", { name: "Schedule" })).toBeVisible();
  await expect(tabs.getByRole("link", { name: "Pricing" })).toHaveCount(0);
  await tabs.getByRole("link", { name: "Schedule" }).click();
  await expect(staff.getByRole("button", { name: "Save hours" })).toHaveCount(0);
  await staffContext.close();
});
