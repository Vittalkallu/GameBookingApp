import { NavLink, Outlet, useParams } from "react-router";

import { ApiError, errorMessage } from "@/api/client";
import { Alert, Badge, PageLoading } from "@/components/ui";
import { FACILITY_STATUS } from "@/lib/catalog";

import { useFacilityQuery, type FacilityContext } from "./hooks";

const TABS = [
  { to: "", label: "Overview", managerOnly: false, end: true },
  { to: "bookings", label: "Bookings", managerOnly: false },
  { to: "details", label: "Details", managerOnly: true },
  { to: "photos", label: "Photos", managerOnly: true },
  { to: "courts", label: "Courts", managerOnly: false },
  { to: "schedule", label: "Schedule", managerOnly: false },
  { to: "pricing", label: "Pricing", managerOnly: true },
  { to: "team", label: "Team", managerOnly: true },
];

function tabClass({ isActive }: { isActive: boolean }) {
  return [
    "inline-flex min-h-11 items-center rounded-lg px-3 font-medium whitespace-nowrap",
    "focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-green-600",
    isActive ? "bg-green-700 text-white" : "text-slate-800 hover:bg-slate-200",
  ].join(" ");
}

export function FacilityLayout() {
  const { facilityId = "" } = useParams();
  const query = useFacilityQuery(facilityId);

  if (query.isPending) return <PageLoading />;
  if (query.isError) {
    const err = query.error;
    if (err instanceof ApiError && err.code === "mfa_enrollment_required") {
      return (
        <Alert tone="warning" title="Two-step verification required">
          Managers must set up two-step verification before opening a facility.
        </Alert>
      );
    }
    return (
      <Alert title="We couldn't open this facility.">
        {err instanceof ApiError && err.status === 404
          ? "It doesn't exist or you're not on its team."
          : errorMessage(err)}
      </Alert>
    );
  }

  const facility = query.data;
  const isManager = facility.my_role === "manager";
  const ctx: FacilityContext = {
    facility,
    isManager,
    canEdit: isManager && facility.status !== "suspended",
  };
  const status = FACILITY_STATUS[facility.status];

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold text-slate-900 sm:text-3xl">{facility.name}</h1>
          <Badge tone={status.tone}>{status.label}</Badge>
        </div>
        <nav aria-label="Facility sections" className="-mx-1 flex gap-1 overflow-x-auto px-1 py-1">
          {TABS.filter((t) => isManager || !t.managerOnly).map((t) => (
            <NavLink
              key={t.label}
              to={`/manage/${facility.id}${t.to ? `/${t.to}` : ""}`}
              end={t.end}
              className={tabClass}
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      </header>
      {facility.status === "suspended" && (
        <Alert title="This facility is suspended">
          {facility.status_reason ?? "Contact CourtBook support."} Settings are read-only until
          it&apos;s reinstated.
        </Alert>
      )}
      <Outlet context={ctx} />
    </div>
  );
}
