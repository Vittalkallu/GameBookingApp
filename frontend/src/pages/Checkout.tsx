import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router";

import { ApiError, api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { Alert, Button, Card, Checkbox, PageLoading, PageTitle } from "@/components/ui";
import { formatCountdown, holdSecondsLeft, policyLines } from "@/lib/booking";
import { sportLabel } from "@/lib/catalog";
import { formatLocalDateTime, formatMoney, formatTime } from "@/lib/format";

type Booking = Schemas["BookingOut"];

export function bookingKey(id: string) {
  return ["booking", id] as const;
}

/** Fetch one booking, remembering when it arrived (for a skew-free hold countdown). */
export function useBooking(id: string) {
  return useQuery({
    queryKey: bookingKey(id),
    queryFn: async () => {
      const data = await unwrap(
        api.GET("/bookings/{booking_id}", { params: { path: { booking_id: id } } }),
      );
      return { ...data, receivedAt: Date.now() };
    },
  });
}

export function CheckoutPage() {
  const { bookingId = "" } = useParams();
  const booking = useBooking(bookingId);
  if (booking.isPending) return <PageLoading />;
  if (booking.isError) {
    return <Alert title="We couldn't load your booking">{errorMessage(booking.error)}</Alert>;
  }
  const b = booking.data;
  if (b.status === "confirmed") {
    // Just confirmed (here, or in another tab a moment ago): show the "You're booked" banner.
    const fresh =
      b.confirmed_at !== null && Date.parse(b.server_now) - Date.parse(b.confirmed_at) < 120_000;
    return <Navigate to={`/bookings/${b.id}${fresh ? "?confirmed=1" : ""}`} replace />;
  }
  if (b.status !== "held") {
    return (
      <Alert tone="warning" title="This checkout has ended">
        Your hold was released or ran out.{" "}
        <Link
          to={`/f/${b.facility.slug}?date=${b.starts_local.slice(0, 10)}`}
          className="underline"
        >
          Pick a time again
        </Link>
      </Alert>
    );
  }
  return <CheckoutForm booking={b} receivedAt={b.receivedAt} />;
}

function useCountdown(b: Booking, receivedAt: number): number {
  const compute = () =>
    b.hold_expires_at ? holdSecondsLeft(b.hold_expires_at, b.server_now, receivedAt) : 0;
  const [left, setLeft] = useState(compute);
  useEffect(() => {
    const t = setInterval(() => setLeft(compute()), 1000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [b.hold_expires_at, b.server_now, receivedAt]);
  return left;
}

function CheckoutForm({ booking: b, receivedAt }: { booking: Booking; receivedAt: number }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const left = useCountdown(b, receivedAt);
  const [acceptPolicy, setAcceptPolicy] = useState(false);
  const [acceptWaiver, setAcceptWaiver] = useState(b.waiver_accepted);
  const [problem, setProblem] = useState<string | null>(null);
  const errorRef = useRef<HTMLDivElement>(null);
  const backToFacility = `/f/${b.facility.slug}?date=${b.starts_local.slice(0, 10)}`;

  // Screen-reader announcements at a few milestones, not every second (the live region only
  // speaks when this text changes).
  const announce =
    left === 0
      ? "Your hold has run out."
      : left <= 60
        ? "1 minute left to confirm."
        : left <= 120
          ? "2 minutes left to confirm."
          : "";

  const confirm = useMutation({
    mutationFn: async () => {
      if (!b.waiver_accepted && b.waiver_version) {
        await unwrap(
          api.POST("/me/legal-acceptances", {
            body: { kind: "waiver", version: b.waiver_version },
          }),
        );
      }
      return unwrap(
        api.POST("/bookings/{booking_id}/confirm", {
          params: { path: { booking_id: b.id } },
          body: { accept_cancellation_policy: true },
        }),
      );
    },
    onSuccess: (done) => {
      qc.setQueryData(bookingKey(b.id), { ...done, receivedAt: Date.now() });
      void qc.invalidateQueries({ queryKey: ["my-bookings"] });
      navigate(`/bookings/${b.id}?confirmed=1`, { replace: true });
    },
    onError: (e) => {
      setProblem(
        e instanceof ApiError && e.code === "legal_version_outdated"
          ? "The waiver was just updated. Please reload the page to read the new version."
          : errorMessage(e),
      );
      setTimeout(() => errorRef.current?.focus(), 0);
    },
  });

  const release = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/bookings/{booking_id}/release", { params: { path: { booking_id: b.id } } }),
      ),
    onSettled: () => navigate(backToFacility, { replace: true }),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setProblem(null);
    if (!acceptPolicy || !acceptWaiver) {
      setProblem("Please tick the boxes above to confirm.");
      return;
    }
    confirm.mutate();
  };

  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6">
      <PageTitle lead={`${b.facility.name} · ${b.court.name} (${sportLabel(b.court.sport)})`}>
        Confirm your booking
      </PageTitle>

      <div aria-live="polite" className="sr-only">
        {announce}
      </div>
      {left > 0 ? (
        <Alert tone="info" title="We're holding this time for you">
          <span role="timer" aria-live="off">
            {formatCountdown(left)}
          </span>{" "}
          left to confirm.
        </Alert>
      ) : (
        <Alert tone="warning" title="Your hold has run out">
          You can still try to confirm: if nobody else has taken the time, it's yours.
        </Alert>
      )}

      <Card>
        <h2 className="text-lg font-semibold">Summary</h2>
        <p className="mt-2">
          {formatLocalDateTime(b.starts_local)} – {formatTime(b.ends_local.slice(11))}
        </p>
        {b.facility.address && <p className="text-slate-700">{b.facility.address}</p>}
        <table className="mt-4 w-full text-left">
          <caption className="sr-only">Price breakdown</caption>
          <thead className="text-sm text-slate-600">
            <tr>
              <th scope="col" className="pb-1 font-medium">
                Slot
              </th>
              <th scope="col" className="pb-1 font-medium">
                Rate
              </th>
              <th scope="col" className="pb-1 text-right font-medium">
                Price
              </th>
            </tr>
          </thead>
          <tbody>
            {b.price_lines.map((line) => (
              <tr key={line.start_local} className="border-t border-slate-100">
                <td className="py-1">
                  {formatTime(line.start_local)} – {formatTime(line.end_local)}
                </td>
                <td className="py-1 text-slate-700">
                  {line.label} ({formatMoney(line.rate_minor, b.currency)}/h)
                </td>
                <td className="py-1 text-right">{formatMoney(line.price_minor, b.currency)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-slate-300 font-semibold">
              <th scope="row" colSpan={2} className="pt-2">
                Total
              </th>
              <td className="pt-2 text-right">{formatMoney(b.price_minor, b.currency)}</td>
            </tr>
          </tfoot>
        </table>
      </Card>

      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Card>
          <h2 className="text-lg font-semibold">Cancellation policy</h2>
          <ul className="mt-2 list-disc pl-5">
            {policyLines(b.cancellation_policy).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="mt-2 text-sm text-slate-600">
            If the facility cancels, you always get a full refund.
          </p>
          <div className="mt-4 flex flex-col gap-2">
            <Checkbox
              label="I accept the cancellation policy and the price above."
              checked={acceptPolicy}
              onChange={(e) => setAcceptPolicy(e.target.checked)}
            />
            {!b.waiver_accepted && (
              <Checkbox
                label={
                  <span>
                    I've read and accept the{" "}
                    <Link to="/legal/waiver" target="_blank" className="underline">
                      liability waiver
                      <span className="sr-only"> (opens in a new tab)</span>
                    </Link>
                    .
                  </span>
                }
                checked={acceptWaiver}
                onChange={(e) => setAcceptWaiver(e.target.checked)}
              />
            )}
          </div>
        </Card>

        <Alert tone="info">
          Payments are simulated in this version: confirming books the court without charging you.
        </Alert>

        {problem && (
          <div ref={errorRef} tabIndex={-1}>
            <Alert title="Couldn't confirm">
              {problem}{" "}
              {confirm.error instanceof ApiError && confirm.error.code === "hold_expired" && (
                <Link to={backToFacility} className="font-semibold underline">
                  Pick another time
                </Link>
              )}
            </Alert>
          </div>
        )}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
          <Button variant="secondary" onClick={() => release.mutate()} loading={release.isPending}>
            Release this time
          </Button>
          <Button type="submit" loading={confirm.isPending}>
            Confirm booking · {formatMoney(b.price_minor, b.currency)}
          </Button>
        </div>
      </form>
    </div>
  );
}
