import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { ApiError, api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { Alert, Badge, Button, Card, EmptyState, PageLoading, PageTitle } from "@/components/ui";
import { BOOKING_STATUS, policyLines } from "@/lib/booking";
import { sportLabel } from "@/lib/catalog";
import { formatLocalDateTime, formatMoney, formatTime } from "@/lib/format";

import { bookingKey, useBooking } from "./Checkout";

type Booking = Schemas["BookingOut"];

function when(b: Pick<Booking, "starts_local" | "ends_local">): string {
  return `${formatLocalDateTime(b.starts_local)} – ${formatTime(b.ends_local.slice(11))}`;
}

// ------------------------------------------------------------------ list

export function MyBookingsPage() {
  const [params] = useSearchParams();
  const scope = params.get("scope") === "history" ? "history" : "upcoming";
  const list = useQuery({
    queryKey: ["my-bookings", scope],
    queryFn: () => unwrap(api.GET("/bookings", { params: { query: { scope, limit: 50 } } })),
  });

  return (
    <div className="flex flex-col gap-6">
      <PageTitle>My bookings</PageTitle>
      <nav aria-label="Booking lists" className="flex gap-2">
        {(["upcoming", "history"] as const).map((s) => (
          <Link
            key={s}
            to={s === "upcoming" ? "/bookings" : "/bookings?scope=history"}
            aria-current={scope === s ? "page" : undefined}
            className={[
              "inline-flex min-h-11 items-center rounded-lg px-4 font-semibold",
              scope === s
                ? "bg-green-700 text-white"
                : "bg-white text-slate-900 ring-1 ring-slate-300 hover:bg-slate-50",
            ].join(" ")}
          >
            {s === "upcoming" ? "Upcoming" : "Past & cancelled"}
          </Link>
        ))}
      </nav>
      {list.isPending ? (
        <PageLoading />
      ) : list.isError ? (
        <Alert>{errorMessage(list.error)}</Alert>
      ) : list.data.items.length === 0 ? (
        <EmptyState title={scope === "upcoming" ? "No upcoming bookings" : "Nothing here yet"}>
          <Link to="/search" className="font-semibold text-green-800 underline">
            Find a court
          </Link>
        </EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {list.data.items.map((b) => (
            <li key={b.id}>
              <Link
                to={b.status === "held" ? `/checkout/${b.id}` : `/bookings/${b.id}`}
                className="flex flex-col gap-1 rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200 hover:ring-green-600 sm:flex-row sm:items-center sm:justify-between"
              >
                <span>
                  <span className="block font-semibold">{when(b)}</span>
                  <span className="block text-slate-700">
                    {b.facility.name} · {b.court.name}
                  </span>
                </span>
                <span className="flex items-center gap-3">
                  <Badge tone={BOOKING_STATUS[b.status].tone}>
                    {BOOKING_STATUS[b.status].label}
                  </Badge>
                  <span className="font-medium">{formatMoney(b.price_minor, b.currency)}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ detail

export function BookingDetailPage() {
  const { bookingId = "" } = useParams();
  const [params] = useSearchParams();
  const booking = useBooking(bookingId);
  if (booking.isPending) return <PageLoading />;
  if (booking.isError) {
    const missing = booking.error instanceof ApiError && booking.error.status === 404;
    return (
      <Alert title={missing ? "Booking not found" : "We couldn't load this booking"}>
        {missing ? (
          <Link to="/bookings" className="underline">
            See your bookings
          </Link>
        ) : (
          errorMessage(booking.error)
        )}
      </Alert>
    );
  }
  return <BookingDetail booking={booking.data} justConfirmed={params.get("confirmed") === "1"} />;
}

function BookingDetail({
  booking: b,
  justConfirmed,
}: {
  booking: Booking;
  justConfirmed: boolean;
}) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const cancel = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/bookings/{booking_id}/cancel", { params: { path: { booking_id: b.id } } })),
    onSuccess: (done) => {
      setAsking(false);
      qc.setQueryData(bookingKey(b.id), { ...done, receivedAt: Date.now() });
      void qc.invalidateQueries({ queryKey: ["my-bookings"] });
    },
  });
  const status = BOOKING_STATUS[b.status];

  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6">
      {justConfirmed && b.status === "confirmed" && (
        <Alert tone="success" title="You're booked!">
          We've emailed your confirmation. Show reference <strong>{b.reference}</strong> at the
          desk.
        </Alert>
      )}
      <PageTitle lead={`Reference ${b.reference}`}>
        {b.court.name} at {b.facility.name}
      </PageTitle>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-lg font-semibold">{when(b)}</p>
          <Badge tone={status.tone}>{status.label}</Badge>
        </div>
        <dl className="mt-4 grid gap-3 sm:grid-cols-2">
          <div>
            <dt className="text-sm text-slate-600">Court</dt>
            <dd>
              {b.court.name} ({sportLabel(b.court.sport)})
            </dd>
          </div>
          <div>
            <dt className="text-sm text-slate-600">Where</dt>
            <dd>
              <Link to={`/f/${b.facility.slug}`} className="underline">
                {b.facility.name}
              </Link>
              {b.facility.address && <span className="block">{b.facility.address}</span>}
            </dd>
          </div>
          {b.facility.phone && (
            <div>
              <dt className="text-sm text-slate-600">Facility phone</dt>
              <dd>
                <a href={`tel:${b.facility.phone}`} className="underline">
                  {b.facility.phone}
                </a>
              </dd>
            </div>
          )}
          <div>
            <dt className="text-sm text-slate-600">Total</dt>
            <dd className="font-semibold">{formatMoney(b.price_minor, b.currency)}</dd>
          </div>
        </dl>
        <ul className="mt-4 text-sm text-slate-700">
          {b.price_lines.map((line) => (
            <li key={line.start_local}>
              {formatTime(line.start_local)} – {formatTime(line.end_local)}: {line.label},{" "}
              {formatMoney(line.price_minor, b.currency)}
            </li>
          ))}
        </ul>
        {b.status === "confirmed" && (
          <a
            href={`/api/v1/bookings/${b.id}/calendar.ics`}
            download={`${b.reference}.ics`}
            className="mt-4 inline-flex min-h-11 items-center rounded-lg px-4 font-semibold ring-1 ring-slate-300 hover:bg-slate-50"
          >
            Add to calendar
          </a>
        )}
      </Card>

      {b.status === "cancelled" && (
        <Alert
          tone="info"
          title={
            b.cancelled_by_facility ? "Cancelled by the facility" : "You cancelled this booking"
          }
        >
          {b.cancel_reason && <p>Reason: {b.cancel_reason}</p>}
          <p>
            Refund due: {formatMoney(b.refund_due_minor ?? 0, b.currency)}. Payments are simulated
            in this version, so no money moves.
          </p>
        </Alert>
      )}

      <Card>
        <h2 className="text-lg font-semibold">Cancellation policy you agreed to</h2>
        <ul className="mt-2 list-disc pl-5">
          {policyLines(b.cancellation_policy).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {b.can_cancel && !asking && (
          <Button variant="secondary" className="mt-4" onClick={() => setAsking(true)}>
            Cancel booking
          </Button>
        )}
        {asking && (
          <div className="mt-4 flex flex-col gap-3 rounded-xl bg-red-50 p-4 ring-1 ring-red-200">
            <p>
              If you cancel now you'll get back{" "}
              <strong>{formatMoney(b.refund_if_cancelled_minor ?? 0, b.currency)}</strong> (
              {b.refund_if_cancelled_percent ?? 0}%).
            </p>
            {cancel.isError && <Alert>{errorMessage(cancel.error)}</Alert>}
            <div className="flex flex-wrap gap-2">
              <Button variant="danger" onClick={() => cancel.mutate()} loading={cancel.isPending}>
                Yes, cancel booking
              </Button>
              <Button variant="secondary" onClick={() => setAsking(false)}>
                Keep booking
              </Button>
            </div>
          </div>
        )}
      </Card>
      <Link to="/bookings" className="font-semibold text-green-800 underline">
        All my bookings
      </Link>
    </div>
  );
}
