import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { api, errorMessage, unwrap } from "@/api/client";
import { Alert, Button, Card } from "@/components/ui";
import { amenityLabel, sportLabel } from "@/lib/catalog";
import { formatMoney } from "@/lib/format";

import { facilityKey, useFacility } from "./hooks";

const FIX_LINKS: Record<string, string> = {
  address: "details",
  contact: "details",
  description: "details",
  courts: "courts",
  hours: "schedule",
  pricing: "pricing",
};

const STATUS_TEXT = {
  draft: "Finish the checklist, then submit your facility for review.",
  pending_review:
    "CourtBook is reviewing your facility. We'll email you when it's approved. You can keep editing meanwhile.",
  approved:
    "Your facility is approved. It will appear in search once your facility membership is active (coming soon).",
  rejected: "CourtBook asked for changes. Update your facility, then submit it again.",
  suspended: "Your facility is hidden from players while suspended.",
} as const;

export function OverviewPage() {
  const { facility, canEdit } = useFacility();
  const qc = useQueryClient();
  const path = { params: { path: { facility_id: facility.id } } };
  const onDone = (f: typeof facility) => qc.setQueryData(facilityKey(facility.id), f);
  const submit = useMutation({
    mutationFn: () => unwrap(api.POST("/facilities/{facility_id}/submit", path)),
    onSuccess: onDone,
  });
  const withdraw = useMutation({
    mutationFn: () => unwrap(api.POST("/facilities/{facility_id}/withdraw", path)),
    onSuccess: onDone,
  });
  const ready = facility.readiness.length === 0;
  const canSubmit = canEdit && (facility.status === "draft" || facility.status === "rejected");
  const err = submit.error ?? withdraw.error;

  return (
    <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
      <Card>
        <h2 className="text-xl font-semibold">Status</h2>
        <p className="mt-2 text-slate-700">{STATUS_TEXT[facility.status]}</p>
        {facility.status === "rejected" && facility.status_reason && (
          <div className="mt-4">
            <Alert tone="warning" title="Reviewer's note">
              {facility.status_reason}
            </Alert>
          </div>
        )}
        {err && (
          <div className="mt-4">
            <Alert>{errorMessage(err)}</Alert>
          </div>
        )}

        {(facility.status === "draft" || facility.status === "rejected") && (
          <>
            <h3 className="mt-6 font-semibold">Before you submit</h3>
            {ready ? (
              <p className="mt-2 text-green-900">Everything's in place. You can submit now.</p>
            ) : (
              <ul className="mt-2 flex flex-col gap-2" aria-label="Setup checklist">
                {facility.readiness.map((issue) => (
                  <li
                    key={issue.code}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-3 py-2 ring-1 ring-amber-200"
                  >
                    <span>{issue.message}</span>
                    {issue.code in FIX_LINKS && (
                      <Link
                        to={FIX_LINKS[issue.code] ?? ""}
                        className="font-semibold text-green-800 underline"
                      >
                        Fix<span className="sr-only">: {issue.message}</span>
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}

        <div className="mt-6 flex flex-wrap gap-3">
          {canSubmit && (
            <Button disabled={!ready} loading={submit.isPending} onClick={() => submit.mutate()}>
              Submit for review
            </Button>
          )}
          {canEdit && facility.status === "pending_review" && (
            <Button
              variant="secondary"
              loading={withdraw.isPending}
              onClick={() => withdraw.mutate()}
            >
              Withdraw submission
            </Button>
          )}
        </div>
      </Card>

      <Card>
        <h2 className="text-xl font-semibold">At a glance</h2>
        <dl className="mt-3 flex flex-col gap-2 text-slate-800">
          <div>
            <dt className="text-sm text-slate-600">Address</dt>
            <dd>
              {facility.address_line1
                ? `${facility.address_line1}, ${facility.city}, ${facility.state} ${facility.postal_code}`
                : "Not set"}
            </dd>
          </div>
          <div>
            <dt className="text-sm text-slate-600">Sports</dt>
            <dd>{facility.sports.map(sportLabel).join(", ") || "Add courts to set sports"}</dd>
          </div>
          <div>
            <dt className="text-sm text-slate-600">Standard rate</dt>
            <dd>
              {facility.default_hourly_rate_minor !== null
                ? `${formatMoney(facility.default_hourly_rate_minor, facility.currency)} / hour`
                : "Not set"}
            </dd>
          </div>
          <div>
            <dt className="text-sm text-slate-600">Amenities</dt>
            <dd>{facility.amenities.map(amenityLabel).join(", ") || "None listed"}</dd>
          </div>
          <div>
            <dt className="text-sm text-slate-600">Time zone</dt>
            <dd>{facility.timezone}</dd>
          </div>
        </dl>
      </Card>
    </div>
  );
}
