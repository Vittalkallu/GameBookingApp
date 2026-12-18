import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, NavLink, useParams } from "react-router";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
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
import {
  amenityLabel,
  FACILITY_STATUS,
  sportLabel,
  WEEKDAYS,
  type FacilityStatus,
} from "@/lib/catalog";
import { formatMoney, formatTime } from "@/lib/format";

function adminTab({ isActive }: { isActive: boolean }) {
  return [
    "inline-flex min-h-11 items-center rounded-lg px-3 font-medium",
    isActive ? "bg-green-700 text-white" : "text-slate-800 hover:bg-slate-200",
  ].join(" ");
}

export function AdminNav() {
  return (
    <nav aria-label="Admin sections" className="mb-4 flex gap-1">
      <NavLink to="/admin/facilities" className={adminTab}>
        Facilities
      </NavLink>
      <NavLink to="/admin/users" className={adminTab}>
        Users
      </NavLink>
    </nav>
  );
}

export function AdminFacilitiesPage() {
  const [status, setStatus] = useState<FacilityStatus | "">("pending_review");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin-facilities", status, page],
    queryFn: () =>
      unwrap(
        api.GET("/admin/facilities", {
          params: { query: { status: status || undefined, page, page_size: 25 } },
        }),
      ),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="flex flex-col gap-4">
      <AdminNav />
      <PageTitle lead="Review new facilities and manage approved ones. Every decision is audited.">
        Facilities
      </PageTitle>
      <SelectField
        label="Show"
        className="max-w-xs"
        value={status}
        onChange={(e) => {
          setPage(1);
          setStatus(e.target.value as FacilityStatus | "");
        }}
      >
        <option value="pending_review">Awaiting review</option>
        <option value="">All facilities</option>
        {(Object.keys(FACILITY_STATUS) as FacilityStatus[])
          .filter((s) => s !== "pending_review")
          .map((s) => (
            <option key={s} value={s}>
              {FACILITY_STATUS[s].label}
            </option>
          ))}
      </SelectField>
      {list.isPending ? (
        <PageLoading />
      ) : list.isError ? (
        <Alert>{errorMessage(list.error)}</Alert>
      ) : list.data.items.length === 0 ? (
        <EmptyState
          title={
            status === "pending_review"
              ? "Nothing to review. All caught up."
              : "No facilities found."
          }
        />
      ) : (
        <>
          <ul className="flex flex-col gap-3" aria-label="Facilities">
            {list.data.items.map((f) => (
              <li key={f.id}>
                <Link
                  to={`/admin/facilities/${f.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white p-4 ring-1 ring-slate-200 hover:ring-green-600"
                >
                  <span>
                    <span className="font-semibold">{f.name}</span>
                    <span className="block text-sm text-slate-700">
                      {[f.city, f.state].filter(Boolean).join(", ") || "No address"} ·{" "}
                      {f.court_count} courts
                      {f.submitted_at &&
                        ` · submitted ${new Date(f.submitted_at).toLocaleDateString()}`}
                    </span>
                  </span>
                  <Badge tone={FACILITY_STATUS[f.status].tone}>
                    {FACILITY_STATUS[f.status].label}
                  </Badge>
                </Link>
              </li>
            ))}
          </ul>
          <nav aria-label="Pagination" className="flex gap-3">
            <Button variant="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button
              variant="secondary"
              disabled={page * list.data.page_size >= list.data.total}
              onClick={() => setPage(page + 1)}
            >
              Next
            </Button>
          </nav>
        </>
      )}
    </div>
  );
}

type Action = "approve" | "reject" | "suspend" | "reinstate";

export function AdminFacilityReviewPage() {
  const { facilityId = "" } = useParams();
  const qc = useQueryClient();
  const path = { params: { path: { facility_id: facilityId } } };
  const key = ["admin-facility", facilityId];
  const facility = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/admin/facilities/{facility_id}", path)),
  });
  const courts = useQuery({
    queryKey: [...key, "courts"],
    queryFn: () => unwrap(api.GET("/admin/facilities/{facility_id}/courts", path)),
  });
  const hours = useQuery({
    queryKey: [...key, "hours"],
    queryFn: () => unwrap(api.GET("/admin/facilities/{facility_id}/hours", path)),
  });
  const [reason, setReason] = useState("");
  const act = useMutation({
    mutationFn: (action: Action) => {
      const body = { reason };
      switch (action) {
        case "approve":
          return unwrap(api.POST("/admin/facilities/{facility_id}/approve", path));
        case "reinstate":
          return unwrap(api.POST("/admin/facilities/{facility_id}/reinstate", path));
        case "reject":
          return unwrap(api.POST("/admin/facilities/{facility_id}/reject", { ...path, body }));
        case "suspend":
          return unwrap(api.POST("/admin/facilities/{facility_id}/suspend", { ...path, body }));
      }
    },
    onSuccess: (f) => {
      setReason("");
      qc.setQueryData(key, f);
      void qc.invalidateQueries({ queryKey: ["admin-facilities"] });
    },
  });

  if (facility.isPending) return <PageLoading />;
  if (facility.isError) return <Alert>{errorMessage(facility.error)}</Alert>;
  const f: Schemas["AdminFacilityOut"] = facility.data;
  const reasonOk = reason.trim().length >= 3;

  return (
    <div className="flex flex-col gap-6">
      <AdminNav />
      <div>
        <Link to="/admin/facilities" className="font-medium text-green-800 underline">
          ← All facilities
        </Link>
      </div>
      <header className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-bold sm:text-3xl">{f.name}</h1>
        <Badge tone={FACILITY_STATUS[f.status].tone}>{FACILITY_STATUS[f.status].label}</Badge>
      </header>
      {f.status_reason && (
        <Alert tone="warning" title="Last reason given">
          {f.status_reason}
        </Alert>
      )}

      <Card>
        <h2 className="mb-3 text-xl font-semibold">Decision</h2>
        {f.status === "pending_review" || f.status === "approved" ? (
          <TextField
            label={
              f.status === "approved"
                ? "Reason for suspending"
                : "Reason (needed to request changes)"
            }
            hint="Sent to the facility's managers and recorded in the audit log."
            value={reason}
            maxLength={1000}
            onChange={(e) => setReason(e.target.value)}
          />
        ) : null}
        {act.error && (
          <div className="mt-3">
            <Alert>{errorMessage(act.error)}</Alert>
          </div>
        )}
        <div className="mt-4 flex flex-wrap gap-3">
          {f.status === "pending_review" && (
            <>
              <Button
                loading={act.isPending && act.variables === "approve"}
                onClick={() => act.mutate("approve")}
              >
                Approve
              </Button>
              <Button
                variant="danger"
                disabled={!reasonOk}
                loading={act.isPending && act.variables === "reject"}
                onClick={() => act.mutate("reject")}
              >
                Request changes
              </Button>
            </>
          )}
          {f.status === "approved" && (
            <Button
              variant="danger"
              disabled={!reasonOk}
              loading={act.isPending}
              onClick={() => act.mutate("suspend")}
            >
              Suspend facility
            </Button>
          )}
          {f.status === "suspended" && (
            <Button loading={act.isPending} onClick={() => act.mutate("reinstate")}>
              Reinstate facility
            </Button>
          )}
          {(f.status === "draft" || f.status === "rejected") && (
            <p className="text-slate-700">Waiting for the facility to submit for review.</p>
          )}
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 text-xl font-semibold">Business</h2>
          <dl className="grid gap-2 text-slate-800">
            <Row label="Address">
              {f.address_line1
                ? `${f.address_line1}${f.address_line2 ? `, ${f.address_line2}` : ""}, ${f.city}, ${f.state} ${f.postal_code}`
                : "Not set"}
            </Row>
            <Row label="Coordinates">
              {f.latitude !== null ? `${f.latitude}, ${f.longitude}` : "Not set"}
            </Row>
            <Row label="Contact">
              {[f.phone, f.contact_email].filter(Boolean).join(" · ") || "Not set"}
            </Row>
            <Row label="Website">{f.website ?? "None"}</Row>
            <Row label="Managers">
              {f.managers.map((m) => `${m.full_name} (${m.email})`).join(", ")}
            </Row>
            <Row label="Time zone">{f.timezone}</Row>
            <Row label="Amenities">{f.amenities.map(amenityLabel).join(", ") || "None"}</Row>
            <Row label="Standard rate">
              {f.default_hourly_rate_minor !== null
                ? `${formatMoney(f.default_hourly_rate_minor, f.currency)}/h`
                : "Not set"}
            </Row>
          </dl>
          <p className="mt-4 whitespace-pre-line text-slate-800">
            {f.description || "No description."}
          </p>
          {f.readiness.length > 0 && (
            <div className="mt-4">
              <Alert tone="warning" title="Incomplete setup">
                <ul className="list-disc pl-5">
                  {f.readiness.map((r) => (
                    <li key={r.code}>{r.message}</li>
                  ))}
                </ul>
              </Alert>
            </div>
          )}
        </Card>

        <Card>
          <h2 className="mb-3 text-xl font-semibold">Courts and hours</h2>
          {courts.data && courts.data.length > 0 ? (
            <ul className="mb-4 flex flex-col gap-1">
              {courts.data.map((c) => (
                <li key={c.id}>
                  {c.name} · {sportLabel(c.sport)} · {c.indoor ? "indoor" : "outdoor"}
                  {!c.is_active && " · inactive"}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mb-4 text-slate-700">No courts.</p>
          )}
          {hours.data && (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
              {hours.data.days.map((d) => (
                <div key={d.weekday} className="contents">
                  <dt className="font-medium">{WEEKDAYS[d.weekday]}</dt>
                  <dd>
                    {(d.intervals ?? []).length
                      ? (d.intervals ?? [])
                          .map((i) => `${formatTime(i.open)} – ${formatTime(i.close)}`)
                          .join(", ")
                      : "Closed"}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </Card>
      </div>

      {f.photos.length > 0 && (
        <Card>
          <h2 className="mb-3 text-xl font-semibold">Photos</h2>
          <ul className="grid gap-3 sm:grid-cols-3">
            {f.photos.map((p) => (
              <li key={p.id}>
                <img
                  src={p.url}
                  alt={p.caption || `Photo of ${f.name}`}
                  className="aspect-[4/3] w-full rounded-lg object-cover"
                  loading="lazy"
                />
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-slate-600">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
