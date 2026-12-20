/** Vocabularies shared with the API (backend/app/core/catalog.py). */

export const SPORTS = [
  ["pickleball", "Pickleball"],
  ["badminton", "Badminton"],
  ["tennis", "Tennis"],
  ["squash", "Squash"],
  ["table_tennis", "Table tennis"],
  ["padel", "Padel"],
] as const;

export const AMENITIES = [
  ["parking", "Parking"],
  ["restrooms", "Restrooms"],
  ["showers", "Showers"],
  ["lockers", "Lockers"],
  ["pro_shop", "Pro shop"],
  ["equipment_rental", "Equipment rental"],
  ["cafe", "Café"],
  ["water_fountain", "Water fountain"],
  ["wheelchair_accessible", "Wheelchair accessible"],
  ["lights", "Lights"],
  ["air_conditioning", "Air conditioning"],
  ["wifi", "Wi-Fi"],
] as const;

export const SLOT_LENGTHS = [30, 60, 90] as const;

/** Monday first, matching the API (0 = Monday … 6 = Sunday). */
export const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
] as const;

export const US_TIMEZONES = [
  ["America/New_York", "Eastern (New York)"],
  ["America/Detroit", "Eastern (Detroit)"],
  ["America/Indiana/Indianapolis", "Eastern (Indianapolis)"],
  ["America/Chicago", "Central (Chicago)"],
  ["America/Denver", "Mountain (Denver)"],
  ["America/Phoenix", "Mountain, no DST (Phoenix)"],
  ["America/Boise", "Mountain (Boise)"],
  ["America/Los_Angeles", "Pacific (Los Angeles)"],
  ["America/Anchorage", "Alaska (Anchorage)"],
  ["Pacific/Honolulu", "Hawaii (Honolulu)"],
] as const;

export type Sport = (typeof SPORTS)[number][0];

/** A sport from a URL or form, if it's one we know (anything else becomes undefined). */
export function asSport(value: string | null | undefined): Sport | undefined {
  return SPORTS.find(([v]) => v === value)?.[0];
}

export function sportLabel(value: string): string {
  return SPORTS.find(([v]) => v === value)?.[1] ?? value;
}

export function amenityLabel(value: string): string {
  return AMENITIES.find(([v]) => v === value)?.[1] ?? value;
}

export const FACILITY_STATUS = {
  draft: { label: "Draft", tone: "bg-slate-100 text-slate-800" },
  pending_review: { label: "Awaiting review", tone: "bg-amber-100 text-amber-950" },
  approved: { label: "Approved", tone: "bg-green-100 text-green-900" },
  rejected: { label: "Changes requested", tone: "bg-red-100 text-red-900" },
  suspended: { label: "Suspended", tone: "bg-red-100 text-red-900" },
} as const;

export type FacilityStatus = keyof typeof FACILITY_STATUS;
