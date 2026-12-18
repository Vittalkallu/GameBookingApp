import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import { ApiError, api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { useMe } from "@/auth/useMe";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  PageLoading,
  SelectField,
  TextField,
} from "@/components/ui";
import {
  addDays,
  isSelected,
  policyLines,
  SLOT_STATUS_LABEL,
  toggleSlot,
  type Selection,
} from "@/lib/booking";
import { amenityLabel, asSport, sportLabel, WEEKDAYS } from "@/lib/catalog";
import { formatDate, formatMoney, formatTime } from "@/lib/format";

type Facility = Schemas["PublicFacilityOut"];
type Availability = Schemas["AvailabilityOut"];

export function FacilityPublicPage() {
  const { slug = "" } = useParams();
  const facility = useQuery({
    queryKey: ["public-facility", slug],
    queryFn: () => unwrap(api.GET("/public/facilities/{slug}", { params: { path: { slug } } })),
  });
  if (facility.isPending) return <PageLoading />;
  if (facility.isError) {
    const missing = facility.error instanceof ApiError && facility.error.status === 404;
    return (
      <Alert title={missing ? "Facility not found" : "We couldn't load this facility"}>
        {missing ? (
          <>
            It may have moved or stopped taking bookings.{" "}
            <Link to="/search" className="font-semibold underline">
              Find another court
            </Link>
          </>
        ) : (
          errorMessage(facility.error)
        )}
      </Alert>
    );
  }
  return <FacilityView facility={facility.data} />;
}

function FacilityView({ facility: f }: { facility: Facility }) {
  const [params, setParams] = useSearchParams();
  const requested = params.get("date");
  const date =
    requested && requested >= f.today && requested <= f.last_bookable_date ? requested : f.today;
  const sport = params.get("sport") ?? "";
  const setQuery = (next: Record<string, string>) => {
    const merged = { date, sport, ...next };
    setParams(new URLSearchParams(Object.entries(merged).filter(([, v]) => v)), {
      replace: true,
    });
  };
  const cover = f.photos[0];

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-3">
        {cover && (
          <img
            src={cover.url}
            alt={cover.caption}
            className="h-48 w-full rounded-3xl object-cover sm:h-64"
          />
        )}
        <h1 className="text-2xl font-bold sm:text-3xl">{f.name}</h1>
        <p className="text-slate-700">
          {[f.address_line1, f.city, f.state].filter(Boolean).join(", ")}
        </p>
        <div className="flex flex-wrap gap-1">
          {f.sports.map((s) => (
            <Badge key={s} tone="bg-green-50 text-green-900 ring-1 ring-green-200">
              {sportLabel(s)}
            </Badge>
          ))}
        </div>
      </header>

      <Card>
        <h2 className="text-xl font-semibold">Book a court</h2>
        <p className="mt-1 text-slate-700">
          Times are local to the facility ({f.timezone.replace("_", " ")}). Pick up to 3 back-to-
          back slots on one court.
        </p>
        <div className="mt-4 flex flex-wrap items-end gap-2">
          <Button
            variant="secondary"
            disabled={date <= f.today}
            onClick={() => setQuery({ date: addDays(date, -1) })}
          >
            <span aria-hidden="true">←</span> Previous day
          </Button>
          <TextField
            label="Date"
            type="date"
            value={date}
            min={f.today}
            max={f.last_bookable_date}
            onChange={(e) => e.target.value && setQuery({ date: e.target.value })}
          />
          <Button
            variant="secondary"
            disabled={date >= f.last_bookable_date}
            onClick={() => setQuery({ date: addDays(date, 1) })}
          >
            Next day <span aria-hidden="true">→</span>
          </Button>
          {f.sports.length > 1 && (
            <SelectField
              label="Sport"
              value={sport}
              onChange={(e) => setQuery({ sport: e.target.value })}
            >
              <option value="">All sports</option>
              {f.sports.map((s) => (
                <option key={s} value={s}>
                  {sportLabel(s)}
                </option>
              ))}
            </SelectField>
          )}
        </div>
        <SlotPicker facility={f} date={date} sport={sport} />
      </Card>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <h2 className="text-xl font-semibold">About</h2>
          {f.description && <p className="mt-2 whitespace-pre-line">{f.description}</p>}
          <dl className="mt-4 grid gap-2 text-slate-800">
            {f.phone && (
              <div>
                <dt className="font-medium">Phone</dt>
                <dd>
                  <a href={`tel:${f.phone}`} className="underline">
                    {f.phone}
                  </a>
                </dd>
              </div>
            )}
            {f.contact_email && (
              <div>
                <dt className="font-medium">Email</dt>
                <dd>
                  <a href={`mailto:${f.contact_email}`} className="underline">
                    {f.contact_email}
                  </a>
                </dd>
              </div>
            )}
            {f.website && (
              <div>
                <dt className="font-medium">Website</dt>
                <dd>
                  <a href={f.website} className="underline" rel="noopener noreferrer nofollow">
                    {f.website}
                  </a>
                </dd>
              </div>
            )}
          </dl>
          {f.amenities.length > 0 && (
            <>
              <h3 className="mt-4 font-semibold">Amenities</h3>
              <ul className="mt-1 flex flex-wrap gap-2">
                {f.amenities.map((a) => (
                  <li key={a}>
                    <Badge tone="bg-slate-100 text-slate-800">{amenityLabel(a)}</Badge>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
        <Card>
          <h2 className="text-xl font-semibold">Opening hours</h2>
          <table className="mt-2 w-full text-left">
            <caption className="sr-only">Weekly opening hours</caption>
            <tbody>
              {f.hours.days.map((d) => (
                <tr key={d.weekday} className="border-b border-slate-100 last:border-0">
                  <th scope="row" className="py-1 pr-4 font-medium">
                    {WEEKDAYS[d.weekday]}
                  </th>
                  <td className="py-1">
                    {d.intervals?.length
                      ? d.intervals
                          .map((i) => `${formatTime(i.open)} – ${formatTime(i.close)}`)
                          .join(", ")
                      : "Closed"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {f.closures.length > 0 && (
            <>
              <h3 className="mt-4 font-semibold">Upcoming closures</h3>
              <ul className="mt-1 list-disc pl-5">
                {f.closures.map((c) => (
                  <li key={c.start_date}>
                    {formatDate(c.start_date)}
                    {c.end_date !== c.start_date && ` – ${formatDate(c.end_date)}`}: {c.reason}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3 className="mt-4 font-semibold">Cancellation policy</h3>
          <ul className="mt-1 list-disc pl-5">
            {policyLines(f.cancellation_policy).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function SlotPicker({
  facility: f,
  date,
  sport,
}: {
  facility: Facility;
  date: string;
  sport: string;
}) {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const location = useLocation();
  const [selection, setSelection] = useState<Selection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = ["availability", f.slug, date, sport];
  const avail = useQuery({
    queryKey: key,
    refetchInterval: 30_000,
    queryFn: () =>
      unwrap(
        api.GET("/public/facilities/{slug}/availability", {
          params: {
            path: { slug: f.slug },
            query: { date, sport: asSport(sport) },
          },
        }),
      ),
  });
  // A new date or sport starts a fresh selection.
  const [shownFor, setShownFor] = useState(`${date}|${sport}`);
  if (shownFor !== `${date}|${sport}`) {
    setShownFor(`${date}|${sport}`);
    setSelection(null);
    setError(null);
  }

  const hold = useMutation({
    mutationFn: (s: { court_id: string; start: string; slot_count: number }) =>
      unwrap(api.POST("/bookings/holds", { body: s })),
    onSuccess: (booking) => navigate(`/checkout/${booking.id}`),
    onError: (e) => {
      setError(errorMessage(e));
      setSelection(null);
      void avail.refetch();
    },
  });

  if (avail.isPending) return <PageLoading />;
  if (avail.isError) return <Alert>{errorMessage(avail.error)}</Alert>;
  const data = avail.data;
  if (data.closed_reason) {
    return (
      <div className="mt-4">
        <EmptyState title={`Closed on ${formatDate(date)}`}>{data.closed_reason}</EmptyState>
      </div>
    );
  }
  if (data.courts.length === 0 || data.courts.every((c) => c.slots.length === 0)) {
    return (
      <div className="mt-4">
        <EmptyState title="No courts open this day">Try another date.</EmptyState>
      </div>
    );
  }

  const chosen = selected(data, selection);
  const book = () => {
    if (!chosen) return;
    if (!me) {
      navigate(`/login?next=${encodeURIComponent(location.pathname + location.search)}`);
      return;
    }
    setError(null);
    hold.mutate({
      court_id: chosen.court.court_id,
      start: chosen.first.start,
      slot_count: chosen.slots.length,
    });
  };

  return (
    <div className="mt-4 flex flex-col gap-5">
      {error && <Alert title="That didn't work">{error}</Alert>}
      <Legend />
      {data.courts.map((court) => (
        <section key={court.court_id} aria-labelledby={`court-${court.court_id}`}>
          <h3 id={`court-${court.court_id}`} className="font-semibold">
            {court.name}{" "}
            <span className="font-normal text-slate-600">
              · {sportLabel(court.sport)} · {court.indoor ? "Indoor" : "Outdoor"} ·{" "}
              {court.slot_minutes} min slots
            </span>
          </h3>
          {court.slots.length === 0 ? (
            <p className="mt-1 text-slate-600">No slots this day.</p>
          ) : (
            <ul className="mt-2 grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-7">
              {court.slots.map((s, i) => {
                const on = isSelected(selection, court.court_id, i);
                const open = s.status === "open";
                const label = s.mine ? "Your hold" : SLOT_STATUS_LABEL[s.status];
                return (
                  <li key={s.start}>
                    <button
                      type="button"
                      disabled={!open}
                      aria-pressed={open ? on : undefined}
                      onClick={() =>
                        setSelection(
                          toggleSlot(
                            selection,
                            court.court_id,
                            i,
                            court.slots,
                            data.max_slots_per_booking,
                          ),
                        )
                      }
                      className={[
                        "flex min-h-14 w-full flex-col items-center justify-center rounded-lg px-1 py-1 text-sm",
                        "focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-green-600",
                        on
                          ? "bg-green-700 font-semibold text-white"
                          : open
                            ? "bg-white text-slate-900 ring-1 ring-green-600 hover:bg-green-50"
                            : s.mine
                              ? "bg-amber-50 text-amber-950 ring-1 ring-amber-300"
                              : "cursor-not-allowed bg-slate-100 text-slate-600 line-through decoration-slate-400",
                      ].join(" ")}
                    >
                      <span>{formatTime(s.start_local)}</span>
                      <span className={on ? "text-green-50" : "text-slate-700"}>
                        {open && s.price_minor !== null
                          ? formatMoney(s.price_minor, data.currency)
                          : label}
                      </span>
                      {open && <span className="sr-only">, {label}</span>}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      ))}

      <div
        className="sticky bottom-0 -mx-5 flex flex-col gap-2 border-t border-slate-200 bg-white/95 px-5 py-3 backdrop-blur sm:-mx-6 sm:flex-row sm:items-center sm:justify-between sm:px-6"
        aria-live="polite"
      >
        {chosen ? (
          <p>
            <strong>{chosen.court.name}</strong>, {formatDate(date)},{" "}
            {formatTime(chosen.first.start_local)} – {formatTime(chosen.last.end_local)} ·{" "}
            <strong>{formatMoney(chosen.total, data.currency)}</strong>
          </p>
        ) : (
          <p className="text-slate-700">Select a time to continue.</p>
        )}
        <Button onClick={book} disabled={!chosen} loading={hold.isPending}>
          {me ? "Continue" : "Sign in to book"}
        </Button>
      </div>
      <p className="text-sm text-slate-600">
        We hold your selection for {data.hold_minutes} minutes while you check out.
      </p>
    </div>
  );
}

function selected(data: Availability, sel: Selection | null) {
  if (!sel) return null;
  const court = data.courts.find((c) => c.court_id === sel.courtId);
  const slots = court?.slots.slice(sel.start, sel.start + sel.count) ?? [];
  const first = slots[0];
  const last = slots[slots.length - 1];
  if (!court || !first || !last || slots.some((s) => s.status !== "open")) return null;
  return {
    court,
    slots,
    first,
    last,
    total: slots.reduce((sum, s) => sum + (s.price_minor ?? 0), 0),
  };
}

function Legend() {
  const items: [string, string][] = [
    ["bg-white ring-1 ring-green-600", "Available (shows price)"],
    ["bg-green-700", "Selected"],
    ["bg-amber-50 ring-1 ring-amber-300", "Your hold"],
    ["bg-slate-100", "Booked, being booked or unavailable"],
  ];
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-slate-700" aria-label="Legend">
      {items.map(([tone, label]) => (
        <li key={label} className="flex items-center gap-2">
          <span aria-hidden="true" className={`inline-block size-4 rounded ${tone}`} />
          {label}
        </li>
      ))}
    </ul>
  );
}
