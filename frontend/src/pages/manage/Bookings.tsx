import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { Alert, Badge, Button, Card, EmptyState, PageLoading, TextField } from "@/components/ui";
import { addDays, BOOKING_STATUS } from "@/lib/booking";
import { formatDate, formatMoney, formatTime, todayIn } from "@/lib/format";

import { useFacility } from "./hooks";

type Schedule = Schemas["FacilityScheduleOut"];
type Row = Schemas["ScheduleBookingOut"];

export function BookingsPage() {
  const { facility, isManager, canEdit } = useFacility();
  const today = todayIn(facility.timezone);
  const [date, setDate] = useState(today);
  const schedule = useQuery({
    queryKey: ["facility", facility.id, "bookings", date],
    refetchInterval: 30_000,
    queryFn: () =>
      unwrap(
        api.GET("/facilities/{facility_id}/bookings", {
          params: { path: { facility_id: facility.id }, query: { date } },
        }),
      ),
  });

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <h2 className="text-xl font-semibold">Bookings</h2>
        <p className="mt-1 text-slate-700">
          One day at a time, in {facility.timezone}. Refreshes every 30 seconds.
        </p>
        <div className="mt-4 flex flex-wrap items-end gap-2">
          <Button variant="secondary" onClick={() => setDate(addDays(date, -1))}>
            <span aria-hidden="true">←</span> Previous day
          </Button>
          <TextField
            label="Date"
            type="date"
            value={date}
            onChange={(e) => e.target.value && setDate(e.target.value)}
          />
          <Button variant="secondary" onClick={() => setDate(addDays(date, 1))}>
            Next day <span aria-hidden="true">→</span>
          </Button>
          {date !== today && (
            <Button variant="link" onClick={() => setDate(today)}>
              Today
            </Button>
          )}
        </div>
      </Card>

      {schedule.isPending ? (
        <PageLoading />
      ) : schedule.isError ? (
        <Alert>{errorMessage(schedule.error)}</Alert>
      ) : (
        <DayView
          schedule={schedule.data}
          showPrices={isManager}
          canCancel={canEdit}
          now={schedule.dataUpdatedAt}
        />
      )}
    </div>
  );
}

function DayView({
  schedule: s,
  showPrices,
  canCancel,
  now,
}: {
  schedule: Schedule;
  showPrices: boolean;
  canCancel: boolean;
  /** When the schedule was fetched (ms): "has this booking ended?" is judged against it. */
  now: number;
}) {
  const courtName = (id: string) =>
    s.courts.find((c) => c.court_id === id)?.name ?? "Archived court";
  const totalSlots = s.courts.reduce((n, c) => n + c.slots.length, 0);
  const taken = s.courts.reduce(
    (n, c) => n + c.slots.filter((x) => x.status === "booked" || x.status === "held").length,
    0,
  );
  const live = s.bookings.filter((b) => b.status !== "cancelled");
  const revenue = live
    .filter((b) => b.status === "confirmed")
    .reduce((sum, b) => sum + (b.price_minor ?? 0), 0);

  return (
    <>
      {s.closed_reason && (
        <Alert tone="info" title={`Closed on ${formatDate(s.date)}`}>
          {s.closed_reason}
        </Alert>
      )}
      <Card>
        <h3 className="text-lg font-semibold">{formatDate(s.date, { year: "numeric" })}</h3>
        <p className="mt-1 text-slate-700">
          {taken} of {totalSlots} slots booked or being booked
          {showPrices && ` · ${formatMoney(revenue, s.currency)} confirmed`}
        </p>
        {s.courts.length > 0 && totalSlots > 0 && (
          <ul className="mt-4 flex flex-col gap-2" aria-label="Court occupancy">
            {s.courts.map((c) => (
              <li key={c.court_id} className="flex items-center gap-3">
                <span className="w-28 shrink-0 truncate text-sm font-medium">{c.name}</span>
                <span className="flex flex-1 gap-0.5" aria-hidden="true">
                  {c.slots.map((x) => (
                    <span
                      key={x.start}
                      title={`${formatTime(x.start_local)} ${x.status}`}
                      className={[
                        "h-5 flex-1 rounded-sm",
                        x.status === "booked"
                          ? "bg-green-700"
                          : x.status === "held"
                            ? "bg-amber-400"
                            : x.status === "blocked"
                              ? "bg-slate-400"
                              : "bg-slate-100 ring-1 ring-slate-200 ring-inset",
                      ].join(" ")}
                    />
                  ))}
                </span>
                <span className="sr-only">
                  {c.slots.filter((x) => x.status === "booked").length} of {c.slots.length} slots
                  booked
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {s.bookings.length === 0 ? (
        <EmptyState title="No bookings this day" />
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left">
              <caption className="sr-only">Bookings on {formatDate(s.date)}</caption>
              <thead className="text-sm text-slate-600">
                <tr>
                  <th scope="col" className="py-2 font-medium">
                    Time
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    Court
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    Player
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    Reference
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    Status
                  </th>
                  {showPrices && (
                    <th scope="col" className="py-2 text-right font-medium">
                      Price
                    </th>
                  )}
                  {canCancel && (
                    <th scope="col" className="py-2">
                      <span className="sr-only">Actions</span>
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {s.bookings.map((b) => (
                  <BookingRow
                    key={b.id}
                    booking={b}
                    court={courtName(b.court_id)}
                    currency={s.currency}
                    showPrices={showPrices}
                    canCancel={canCancel}
                    ended={Date.parse(b.ends_at) <= now}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

function BookingRow({
  booking: b,
  court,
  currency,
  showPrices,
  canCancel,
  ended,
}: {
  booking: Row;
  court: string;
  currency: string;
  showPrices: boolean;
  canCancel: boolean;
  ended: boolean;
}) {
  const { facility } = useFacility();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | undefined>();
  const cancel = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/facilities/{facility_id}/bookings/{booking_id}/cancel", {
          params: { path: { facility_id: facility.id, booking_id: b.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: (fresh) => {
      setOpen(false);
      qc.setQueryData(["facility", facility.id, "bookings", fresh.date], fresh);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (reason.trim().length < 3) return setError("Tell the player why (at least 3 characters).");
    setError(undefined);
    cancel.mutate();
  };
  const status = BOOKING_STATUS[b.status];
  const cols = 5 + (showPrices ? 1 : 0) + (canCancel ? 1 : 0);

  return (
    <>
      <tr className="border-t border-slate-100 align-top">
        <td className="py-2 whitespace-nowrap">
          {formatTime(b.start_local)} – {formatTime(b.end_local)}
        </td>
        <td className="py-2">{court}</td>
        <td className="py-2">{b.player_name}</td>
        <td className="py-2 font-mono text-sm">{b.reference}</td>
        <td className="py-2">
          <Badge tone={status.tone}>{status.label}</Badge>
          {b.cancelled_by_facility && (
            <span className="block text-sm text-slate-600">by facility</span>
          )}
        </td>
        {showPrices && (
          <td className="py-2 text-right">
            {b.price_minor !== null && formatMoney(b.price_minor, currency)}
            {b.refund_due_minor !== null && (
              <span className="block text-sm text-slate-600">
                refund {formatMoney(b.refund_due_minor, currency)}
              </span>
            )}
          </td>
        )}
        {canCancel && (
          <td className="py-2 text-right">
            {b.status === "confirmed" && !ended && !open && (
              <Button variant="secondary" onClick={() => setOpen(true)}>
                Cancel<span className="sr-only"> booking {b.reference}</span>
              </Button>
            )}
          </td>
        )}
      </tr>
      {open && (
        <tr>
          <td colSpan={cols} className="pb-4">
            <form
              onSubmit={submit}
              className="flex flex-col gap-3 rounded-xl bg-red-50 p-4 ring-1 ring-red-200"
            >
              <p>
                Cancel {b.player_name}'s booking {b.reference}? They get a full refund and an email
                with your reason.
              </p>
              <TextField
                label="Reason for the player"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={500}
                error={error}
                required
              />
              {cancel.isError && <Alert>{errorMessage(cancel.error)}</Alert>}
              <div className="flex flex-wrap gap-2">
                <Button type="submit" variant="danger" loading={cancel.isPending}>
                  Cancel booking and refund
                </Button>
                <Button variant="secondary" onClick={() => setOpen(false)}>
                  Keep it
                </Button>
              </div>
            </form>
          </td>
        </tr>
      )}
    </>
  );
}
