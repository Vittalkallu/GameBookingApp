import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { z } from "zod";

import { api, errorMessage, unwrap } from "@/api/client";
import { ME_KEY, useMe } from "@/auth/useMe";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  PageLoading,
  PageTitle,
  SelectField,
  TextField,
} from "@/components/ui";
import { FACILITY_STATUS, US_TIMEZONES } from "@/lib/catalog";
import { applyServerError } from "@/lib/forms";

export function MyFacilitiesPage() {
  const list = useQuery({
    queryKey: ["facilities", "mine"],
    queryFn: () => unwrap(api.GET("/facilities/mine")),
  });

  return (
    <div className="flex flex-col gap-6">
      <PageTitle lead="Register your club or academy, set up courts, hours and pricing, then submit it for approval.">
        Your facilities
      </PageTitle>
      {list.isPending ? (
        <PageLoading />
      ) : list.isError ? (
        <Alert>{errorMessage(list.error)}</Alert>
      ) : list.data.length === 0 ? (
        <EmptyState title="You don't manage any facilities yet.">
          Register one below. It stays private until CourtBook approves it.
        </EmptyState>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {list.data.map((f) => (
            <li key={f.id}>
              <Link
                to={`/manage/${f.id}`}
                className="flex min-h-11 flex-col gap-1 rounded-xl bg-white p-4 ring-1 ring-slate-200 hover:ring-green-600 focus-visible:outline-3 focus-visible:outline-green-600"
              >
                <span className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-lg font-semibold">{f.name}</span>
                  <Badge tone={FACILITY_STATUS[f.status].tone}>
                    {FACILITY_STATUS[f.status].label}
                  </Badge>
                </span>
                <span className="text-slate-700">
                  {[f.city, f.state].filter(Boolean).join(", ") || "No address yet"} ·{" "}
                  {f.court_count} court{f.court_count === 1 ? "" : "s"} ·{" "}
                  {f.role === "manager" ? "Manager" : "Staff"}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <RegisterCard />
    </div>
  );
}

const schema = z.object({
  name: z.string().trim().min(2, "Enter the facility's name.").max(160),
  timezone: z.string().min(1, "Choose a time zone."),
});
type Values = z.infer<typeof schema>;

function RegisterCard() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", timezone: "America/Chicago" },
  });

  if (!me) return null;
  if (!me.mfa_enabled) {
    return (
      <Card>
        <h2 className="text-xl font-semibold">Register a facility</h2>
        <p className="mt-2 text-slate-700">
          Facility managers must use two-step verification to protect bookings and payouts.
        </p>
        <Link
          to="/account/two-step"
          className="mt-4 inline-flex min-h-11 items-center rounded-lg bg-green-700 px-4 font-semibold text-white hover:bg-green-800"
        >
          Set up two-step verification
        </Link>
      </Card>
    );
  }

  const onSubmit = async (v: Values) => {
    setFormError(null);
    try {
      const f = await unwrap(api.POST("/facilities", { body: v }));
      await qc.invalidateQueries({ queryKey: ME_KEY });
      await qc.invalidateQueries({ queryKey: ["facilities", "mine"] });
      navigate(`/manage/${f.id}/details`);
    } catch (e) {
      setFormError(applyServerError(e, setError, ["name", "timezone"]));
    }
  };

  return (
    <Card>
      <h2 className="mb-4 text-xl font-semibold">Register a facility</h2>
      <form noValidate onSubmit={handleSubmit(onSubmit)} className="grid gap-4 sm:grid-cols-2">
        {formError && (
          <div className="sm:col-span-2">
            <Alert>{formError}</Alert>
          </div>
        )}
        <TextField
          label="Facility name"
          required
          autoComplete="organization"
          error={errors.name?.message}
          {...register("name")}
        />
        <SelectField
          label="Time zone"
          required
          hint="Opening hours and prices follow this time zone."
          error={errors.timezone?.message}
          {...register("timezone")}
        >
          {US_TIMEZONES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectField>
        <div className="sm:col-span-2">
          <Button type="submit" loading={isSubmitting}>
            Create draft
          </Button>
        </div>
      </form>
    </Card>
  );
}
