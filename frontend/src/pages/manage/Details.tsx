import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { api, unwrap, type Schemas } from "@/api/client";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  SelectField,
  TextAreaField,
  TextField,
} from "@/components/ui";
import { AMENITIES, SLOT_LENGTHS, US_TIMEZONES } from "@/lib/catalog";
import { moneyInput, parseMoney } from "@/lib/format";
import { applyServerError } from "@/lib/forms";

import { facilityKey, useFacility, type Facility } from "./hooks";

const optional = (max: number) => z.string().trim().max(max);
const coord = (min: number, max: number) =>
  z
    .string()
    .trim()
    .refine((v) => v === "" || (!Number.isNaN(Number(v)) && +v >= min && +v <= max), {
      message: `Enter a number between ${min} and ${max}.`,
    });

const schema = z
  .object({
    name: z.string().trim().min(2, "Enter the facility's name.").max(160),
    timezone: z.string().min(1),
    description: optional(2000),
    phone: z
      .string()
      .trim()
      .refine((v) => v === "" || /^\+?[0-9 ()\-.]{7,20}$/.test(v), "Enter a valid phone number."),
    contact_email: z
      .string()
      .trim()
      .refine((v) => v === "" || z.email().safeParse(v).success, "Enter a valid email."),
    website: z
      .string()
      .trim()
      .refine((v) => v === "" || /^https?:\/\//i.test(v), "Start with https://"),
    address_line1: optional(200),
    address_line2: optional(200),
    city: optional(120),
    state: z
      .string()
      .trim()
      .refine((v) => v === "" || /^[A-Za-z]{2}$/.test(v), "Use a two-letter code, e.g. TX."),
    postal_code: z
      .string()
      .trim()
      .refine((v) => v === "" || /^\d{5}(-\d{4})?$/.test(v), "Use a 5-digit ZIP code."),
    latitude: coord(-90, 90),
    longitude: coord(-180, 180),
    amenities: z.array(z.string()),
    default_slot_minutes: z.enum(["30", "60", "90"]),
    default_rate: z
      .string()
      .refine(
        (v) => v.trim() === "" || parseMoney(v) !== null,
        "Enter an amount like 24 or 24.50.",
      ),
  })
  .refine((v) => (v.latitude === "") === (v.longitude === ""), {
    message: "Enter both latitude and longitude, or neither.",
    path: ["longitude"],
  });
type Values = z.infer<typeof schema>;
const FIELDS = [
  "name", "timezone", "description", "phone", "contact_email", "website", "address_line1",
  "address_line2", "city", "state", "postal_code", "latitude", "longitude",
] as const; // prettier-ignore

function toValues(f: Facility): Values {
  return {
    name: f.name,
    timezone: f.timezone,
    description: f.description,
    phone: f.phone ?? "",
    contact_email: f.contact_email ?? "",
    website: f.website ?? "",
    address_line1: f.address_line1 ?? "",
    address_line2: f.address_line2 ?? "",
    city: f.city ?? "",
    state: f.state ?? "",
    postal_code: f.postal_code ?? "",
    latitude: f.latitude?.toString() ?? "",
    longitude: f.longitude?.toString() ?? "",
    amenities: f.amenities,
    default_slot_minutes: String(f.default_slot_minutes) as Values["default_slot_minutes"],
    default_rate: moneyInput(f.default_hourly_rate_minor),
  };
}

export function DetailsPage() {
  const { facility, canEdit } = useFacility();
  const qc = useQueryClient();
  const [status, setStatus] = useState<{ tone: "success" | "error"; msg: string } | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting, dirtyFields },
  } = useForm<Values>({ resolver: zodResolver(schema), defaultValues: toValues(facility) });

  const onSubmit = async (v: Values) => {
    setStatus(null);
    const body: Schemas["FacilityUpdateIn"] = {
      name: v.name,
      timezone: v.timezone,
      description: v.description,
      phone: v.phone || null,
      contact_email: v.contact_email || null,
      website: v.website || null,
      address_line2: v.address_line2 || null,
      amenities: v.amenities,
      default_slot_minutes: Number(v.default_slot_minutes) as 30 | 60 | 90,
      default_hourly_rate_minor: v.default_rate.trim() ? parseMoney(v.default_rate) : null,
    };
    // Required-once-set address fields are only sent when filled in.
    if (v.address_line1) body.address_line1 = v.address_line1;
    if (v.city) body.city = v.city;
    if (v.state) body.state = v.state.toUpperCase();
    if (v.postal_code) body.postal_code = v.postal_code;
    // Coordinates: send them only when edited, so an address change can re-geocode.
    if (dirtyFields.latitude || dirtyFields.longitude) {
      body.latitude = v.latitude === "" ? null : Number(v.latitude);
      body.longitude = v.longitude === "" ? null : Number(v.longitude);
    }
    try {
      const updated = await unwrap(
        api.PATCH("/facilities/{facility_id}", {
          params: { path: { facility_id: facility.id } },
          body,
        }),
      );
      qc.setQueryData(facilityKey(facility.id), updated);
      reset(toValues(updated));
      setStatus({ tone: "success", msg: "Details saved." });
    } catch (e) {
      const msg = applyServerError(e, setError, FIELDS);
      if (msg) setStatus({ tone: "error", msg });
    }
  };

  return (
    <form noValidate onSubmit={handleSubmit(onSubmit)} className="flex flex-col gap-6">
      <fieldset disabled={!canEdit} className="contents">
        <Card>
          <h2 className="mb-4 text-xl font-semibold">Business details</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label="Facility name"
              required
              error={errors.name?.message}
              {...register("name")}
            />
            <SelectField
              label="Time zone"
              required
              error={errors.timezone?.message}
              {...register("timezone")}
            >
              {US_TIMEZONES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </SelectField>
            <TextAreaField
              label="Description"
              className="sm:col-span-2"
              hint="What players should know: courts, surfaces, parking, rules."
              error={errors.description?.message}
              {...register("description")}
            />
            <TextField
              label="Phone"
              type="tel"
              autoComplete="tel"
              error={errors.phone?.message}
              {...register("phone")}
            />
            <TextField
              label="Contact email"
              type="email"
              autoComplete="email"
              error={errors.contact_email?.message}
              {...register("contact_email")}
            />
            <TextField
              label="Website"
              type="url"
              className="sm:col-span-2"
              placeholder="https://"
              error={errors.website?.message}
              {...register("website")}
            />
          </div>
        </Card>

        <Card>
          <h2 className="mb-4 text-xl font-semibold">Address</h2>
          <div className="grid gap-4 sm:grid-cols-6">
            <TextField
              label="Street address"
              autoComplete="address-line1"
              className="sm:col-span-6"
              error={errors.address_line1?.message}
              {...register("address_line1")}
            />
            <TextField
              label="Suite, unit (optional)"
              autoComplete="address-line2"
              className="sm:col-span-6"
              error={errors.address_line2?.message}
              {...register("address_line2")}
            />
            <TextField
              label="City"
              autoComplete="address-level2"
              className="sm:col-span-3"
              error={errors.city?.message}
              {...register("city")}
            />
            <TextField
              label="State"
              autoComplete="address-level1"
              maxLength={2}
              className="sm:col-span-1"
              error={errors.state?.message}
              {...register("state")}
            />
            <TextField
              label="ZIP code"
              autoComplete="postal-code"
              inputMode="numeric"
              className="sm:col-span-2"
              error={errors.postal_code?.message}
              {...register("postal_code")}
            />
            <TextField
              label="Latitude"
              inputMode="decimal"
              className="sm:col-span-3"
              hint="Optional. Used for distance search. Changing the street address clears it."
              error={errors.latitude?.message}
              {...register("latitude")}
            />
            <TextField
              label="Longitude"
              inputMode="decimal"
              className="sm:col-span-3"
              hint="Tip: right-click the spot on openstreetmap.org and choose “Show address”."
              error={errors.longitude?.message}
              {...register("longitude")}
            />
          </div>
        </Card>

        <Card>
          <h2 className="mb-4 text-xl font-semibold">Booking defaults</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label="Default slot length"
              hint="Courts can override this."
              error={errors.default_slot_minutes?.message}
              {...register("default_slot_minutes")}
            >
              {SLOT_LENGTHS.map((m) => (
                <option key={m} value={m}>
                  {m} minutes
                </option>
              ))}
            </SelectField>
            <TextField
              label="Standard hourly rate (USD)"
              inputMode="decimal"
              placeholder="24.00"
              hint="Used when no court rate or pricing rule applies."
              error={errors.default_rate?.message}
              {...register("default_rate")}
            />
          </div>
          <fieldset className="mt-4">
            <legend className="font-medium text-slate-900">Amenities</legend>
            <div className="mt-2 flex flex-wrap gap-3">
              {AMENITIES.map(([value, label]) => (
                <Checkbox key={value} value={value} label={label} {...register("amenities")} />
              ))}
            </div>
          </fieldset>
        </Card>
      </fieldset>

      {status && <Alert tone={status.tone}>{status.msg}</Alert>}
      {canEdit && (
        <div>
          <Button type="submit" loading={isSubmitting}>
            Save details
          </Button>
        </div>
      )}
    </form>
  );
}
