import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { api, errorMessage, unwrap } from "@/api/client";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  EmptyState,
  PageLoading,
  SelectField,
  TextField,
} from "@/components/ui";
import { SLOT_LENGTHS, SPORTS, sportLabel } from "@/lib/catalog";
import { formatMoney, moneyInput, parseMoney } from "@/lib/format";
import { applyServerError } from "@/lib/forms";

import { useCourts, useFacility, useRefreshFacility, type Court } from "./hooks";

const schema = z.object({
  name: z.string().trim().min(1, "Enter a name, e.g. Court 1.").max(80),
  sport: z.string().min(1),
  indoor: z.boolean(),
  surface: z.string().trim().max(60),
  slot_minutes: z.enum(["", "30", "60", "90"]),
  rate: z
    .string()
    .refine((v) => v.trim() === "" || parseMoney(v) !== null, "Enter an amount like 24 or 24.50."),
  is_active: z.boolean(),
});
type Values = z.infer<typeof schema>;

const EMPTY: Values = {
  name: "",
  sport: "pickleball",
  indoor: true,
  surface: "",
  slot_minutes: "",
  rate: "",
  is_active: true,
};

function toBody(v: Values, sortOrder = 0) {
  return {
    name: v.name,
    sport: v.sport,
    indoor: v.indoor,
    surface: v.surface || null,
    slot_minutes: v.slot_minutes ? (Number(v.slot_minutes) as 30 | 60 | 90) : null,
    hourly_rate_minor: v.rate.trim() ? parseMoney(v.rate) : null,
    is_active: v.is_active,
    sort_order: sortOrder,
  };
}

export function CourtsPage() {
  const { facility, canEdit } = useFacility();
  const courts = useCourts(facility.id);
  const [editing, setEditing] = useState<string | null>(null);

  return (
    <div className="flex flex-col gap-6">
      {courts.isPending ? (
        <PageLoading />
      ) : courts.isError ? (
        <Alert>{errorMessage(courts.error)}</Alert>
      ) : courts.data.length === 0 ? (
        <EmptyState title="No courts yet">Add your first court below.</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Courts">
          {courts.data.map((c) =>
            editing === c.id ? (
              <li key={c.id}>
                <CourtForm court={c} onDone={() => setEditing(null)} />
              </li>
            ) : (
              <li
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-white p-4 ring-1 ring-slate-200"
              >
                <div>
                  <p className="font-semibold">
                    {c.name}
                    {!c.is_active && (
                      <span className="ml-2 text-sm text-slate-600">(inactive)</span>
                    )}
                  </p>
                  <p className="text-sm text-slate-700">
                    {sportLabel(c.sport)} · {c.indoor ? "Indoor" : "Outdoor"}
                    {c.surface && ` · ${c.surface}`} · {c.effective_slot_minutes}-minute slots
                    {c.hourly_rate_minor !== null &&
                      ` · ${formatMoney(c.hourly_rate_minor, facility.currency)}/h`}
                  </p>
                </div>
                {canEdit && (
                  <Button variant="secondary" onClick={() => setEditing(c.id)}>
                    Edit<span className="sr-only"> {c.name}</span>
                  </Button>
                )}
              </li>
            ),
          )}
        </ul>
      )}
      {canEdit && editing === null && (
        <Card>
          <h2 className="mb-4 text-xl font-semibold">Add a court</h2>
          <CourtForm onDone={() => undefined} />
        </Card>
      )}
    </div>
  );
}

function CourtForm({ court, onDone }: { court?: Court; onDone: () => void }) {
  const { facility } = useFacility();
  const refresh = useRefreshFacility(facility.id);
  const existing = useCourts(facility.id).data ?? [];
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: court
      ? {
          name: court.name,
          sport: court.sport,
          indoor: court.indoor,
          surface: court.surface ?? "",
          slot_minutes: court.slot_minutes ? (String(court.slot_minutes) as "30") : "",
          rate: moneyInput(court.hourly_rate_minor),
          is_active: court.is_active,
        }
      : EMPTY,
  });
  const archive = useMutation({
    mutationFn: (courtId: string) =>
      unwrap(
        api.DELETE("/facilities/{facility_id}/courts/{court_id}", {
          params: { path: { facility_id: facility.id, court_id: courtId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      onDone();
    },
  });

  const onSubmit = async (v: Values) => {
    setFormError(null);
    try {
      if (court) {
        await unwrap(
          api.PATCH("/facilities/{facility_id}/courts/{court_id}", {
            params: { path: { facility_id: facility.id, court_id: court.id } },
            body: toBody(v, court.sort_order),
          }),
        );
      } else {
        await unwrap(
          api.POST("/facilities/{facility_id}/courts", {
            params: { path: { facility_id: facility.id } },
            body: toBody(v, existing.length),
          }),
        );
        reset(EMPTY);
      }
      await refresh();
      onDone();
    } catch (e) {
      setFormError(applyServerError(e, setError, ["name", "sport", "surface"]));
    }
  };

  return (
    <form
      noValidate
      onSubmit={handleSubmit(onSubmit)}
      className="grid gap-4 rounded-xl bg-white p-4 ring-1 ring-slate-200 sm:grid-cols-3"
      aria-label={court ? `Edit ${court.name}` : "New court"}
    >
      {formError && (
        <div className="sm:col-span-3">
          <Alert>{formError}</Alert>
        </div>
      )}
      <TextField label="Name" required error={errors.name?.message} {...register("name")} />
      <SelectField label="Sport" required {...register("sport")}>
        {SPORTS.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </SelectField>
      <TextField
        label="Surface (optional)"
        placeholder="e.g. Acrylic, wood"
        error={errors.surface?.message}
        {...register("surface")}
      />
      <SelectField label="Slot length" {...register("slot_minutes")}>
        <option value="">Facility default ({facility.default_slot_minutes} min)</option>
        {SLOT_LENGTHS.map((m) => (
          <option key={m} value={m}>
            {m} minutes
          </option>
        ))}
      </SelectField>
      <TextField
        label="Court hourly rate (USD, optional)"
        inputMode="decimal"
        hint="Overrides the standard rate. Pricing rules can override this."
        error={errors.rate?.message}
        {...register("rate")}
      />
      <div className="flex flex-col justify-end gap-2">
        <Checkbox label="Indoor" {...register("indoor")} />
        <Checkbox label="Open for booking" {...register("is_active")} />
      </div>
      <div className="flex flex-wrap gap-3 sm:col-span-3">
        <Button type="submit" loading={isSubmitting}>
          {court ? "Save court" : "Add court"}
        </Button>
        {court && (
          <>
            <Button variant="secondary" onClick={onDone}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={archive.isPending}
              onClick={() => {
                if (window.confirm(`Archive ${court.name}? It will disappear from schedules.`)) {
                  archive.mutate(court.id);
                }
              }}
            >
              Archive court
            </Button>
          </>
        )}
      </div>
      {archive.error && (
        <div className="sm:col-span-3">
          <Alert>{errorMessage(archive.error)}</Alert>
        </div>
      )}
    </form>
  );
}
