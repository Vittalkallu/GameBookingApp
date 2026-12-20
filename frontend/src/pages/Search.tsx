import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
import {
  Alert,
  Badge,
  Button,
  EmptyState,
  PageLoading,
  PageTitle,
  SelectField,
  TextField,
} from "@/components/ui";
import { asSport, SPORTS, sportLabel } from "@/lib/catalog";
import { formatDate, formatMoney, formatTime, moneyInput, parseMoney } from "@/lib/format";

const FacilityMap = lazy(() =>
  import("@/components/FacilityMap").then((m) => ({ default: m.FacilityMap })),
);

type Result = Schemas["SearchResultOut"];
const PAGE_SIZE = 20;
const HOURS = Array.from({ length: 19 }, (_, i) => `${String(i + 5).padStart(2, "0")}:00`);

/** Today in the browser's zone: a sensible default; facilities check their own "today". */
function localToday(): string {
  return new Intl.DateTimeFormat("en-CA", { dateStyle: "short" }).format(new Date());
}

export function facilityHref(slug: string, date?: string | null): string {
  return `/f/${slug}${date ? `?date=${date}` : ""}`;
}

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [showMap, setShowMap] = useState(false);
  const p = Object.fromEntries(params.entries());
  const offset = Number(p.offset ?? 0) || 0;
  const near = p.lat && p.lng ? { lat: Number(p.lat), lng: Number(p.lng) } : null;

  const results = useQuery({
    queryKey: ["search", p],
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(
        api.GET("/public/facilities", {
          params: {
            query: {
              sport: asSport(p.sport),
              q: p.q || undefined,
              lat: near?.lat,
              lng: near?.lng,
              radius_miles: p.radius ? Number(p.radius) : undefined,
              date: p.date || undefined,
              time_from: p.date && p.from ? p.from : undefined,
              time_to: p.date && p.to ? p.to : undefined,
              max_price_minor: p.date && p.max ? Number(p.max) : undefined,
              limit: PAGE_SIZE,
              offset,
            },
          },
        }),
      ),
  });

  const points = useMemo(
    () =>
      (results.data?.items ?? [])
        .filter((r) => r.latitude !== null && r.longitude !== null)
        .map((r) => ({
          id: r.id,
          name: r.name,
          href: facilityHref(r.slug, p.date),
          lat: r.latitude as number,
          lng: r.longitude as number,
        })),
    [results.data, p.date],
  );
  const openFromMap = useCallback((href: string) => navigate(href), [navigate]);

  const update = (next: Record<string, string | undefined>) => {
    const merged = { ...p, ...next, offset: next.offset ?? undefined };
    const clean = Object.entries(merged).filter(([, v]) => v !== undefined && v !== "");
    setParams(new URLSearchParams(clean as [string, string][]));
  };

  return (
    <div className="flex flex-col gap-6">
      <PageTitle lead="Search by sport, place and time. Prices are per slot.">
        Find a court
      </PageTitle>
      <Filters values={p} near={near} onSubmit={update} />

      <section aria-labelledby="results-heading" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="results-heading" className="text-xl font-semibold">
            {results.data
              ? `${results.data.total} ${results.data.total === 1 ? "place" : "places"}${
                  p.date ? ` with open courts on ${formatDate(p.date)}` : ""
                }`
              : "Results"}
          </h2>
          {points.length > 0 && (
            <Button variant="secondary" onClick={() => setShowMap((v) => !v)}>
              {showMap ? "Hide map" : "Show map"}
            </Button>
          )}
        </div>
        {showMap && (
          <>
            <p className="text-sm text-slate-600">
              Map tiles load from OpenStreetMap when the map is open.
            </p>
            <Suspense fallback={<PageLoading />}>
              <FacilityMap points={points} center={near} onOpen={openFromMap} />
            </Suspense>
          </>
        )}
        {results.isPending ? (
          <PageLoading />
        ) : results.isError ? (
          <Alert title="Search failed">{errorMessage(results.error)}</Alert>
        ) : results.data.items.length === 0 ? (
          <EmptyState title="No courts match">
            Try another date or time, a wider distance, or fewer filters.
          </EmptyState>
        ) : (
          <>
            <ul className="flex flex-col gap-3" aria-busy={results.isFetching || undefined}>
              {results.data.items.map((r) => (
                <ResultCard key={r.id} result={r} date={p.date} />
              ))}
            </ul>
            <nav aria-label="Result pages" className="flex justify-between gap-2">
              <Button
                variant="secondary"
                disabled={offset === 0}
                onClick={() => update({ offset: String(Math.max(0, offset - PAGE_SIZE)) })}
              >
                Previous
              </Button>
              <Button
                variant="secondary"
                disabled={offset + PAGE_SIZE >= results.data.total}
                onClick={() => update({ offset: String(offset + PAGE_SIZE) })}
              >
                Next
              </Button>
            </nav>
          </>
        )}
      </section>
    </div>
  );
}

function Filters({
  values,
  near,
  onSubmit,
}: {
  values: Record<string, string>;
  near: { lat: number; lng: number } | null;
  onSubmit: (v: Record<string, string | undefined>) => void;
}) {
  const [sport, setSport] = useState(values.sport ?? "");
  const [q, setQ] = useState(values.q ?? "");
  const [date, setDate] = useState(values.date ?? localToday());
  const [from, setFrom] = useState(values.from ?? "");
  const [to, setTo] = useState(values.to ?? "");
  const [max, setMax] = useState(values.max ? moneyInput(Number(values.max)) : "");
  const [radius, setRadius] = useState(values.radius ?? "25");
  const [error, setError] = useState<string | null>(null);
  const [locating, setLocating] = useState(false);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const maxMinor = max.trim() ? parseMoney(max) : null;
    if (max.trim() && maxMinor === null) return setError("Enter a price like 25 or 25.50.");
    if (from && to && from >= to) return setError("The start time must be before the end time.");
    onSubmit({
      sport,
      q: q.trim(),
      date,
      from,
      to,
      max: maxMinor === null ? undefined : String(maxMinor),
      radius: near ? radius : undefined,
    });
  };

  const locate = () => {
    if (!("geolocation" in navigator)) return setError("Your browser can't share a location.");
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        // ~100 m precision is plenty for "near me" and keeps the URL less precise.
        onSubmit({
          lat: pos.coords.latitude.toFixed(3),
          lng: pos.coords.longitude.toFixed(3),
          radius,
        });
      },
      () => {
        setLocating(false);
        setError("We couldn't get your location. Search by city or ZIP instead.");
      },
      { maximumAge: 300_000, timeout: 10_000 },
    );
  };

  return (
    <form
      onSubmit={submit}
      aria-label="Search courts"
      className="grid gap-4 rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200 sm:grid-cols-2 lg:grid-cols-4"
    >
      <SelectField label="Sport" value={sport} onChange={(e) => setSport(e.target.value)}>
        <option value="">Any sport</option>
        {SPORTS.map(([v, label]) => (
          <option key={v} value={v}>
            {label}
          </option>
        ))}
      </SelectField>
      <TextField
        label="City, ZIP or name"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        maxLength={100}
        autoComplete="address-level2"
      />
      <TextField
        label="Date"
        type="date"
        value={date}
        min={localToday()}
        onChange={(e) => setDate(e.target.value)}
      />
      <TextField
        label="Max price per slot ($)"
        inputMode="decimal"
        value={max}
        onChange={(e) => setMax(e.target.value)}
      />
      <SelectField label="From" value={from} onChange={(e) => setFrom(e.target.value)}>
        <option value="">Any time</option>
        {HOURS.map((h) => (
          <option key={h} value={h}>
            {formatTime(h)}
          </option>
        ))}
      </SelectField>
      <SelectField label="Until" value={to} onChange={(e) => setTo(e.target.value)}>
        <option value="">Any time</option>
        {[...HOURS.slice(1), "24:00"].map((h) => (
          <option key={h} value={h}>
            {formatTime(h)}
          </option>
        ))}
      </SelectField>
      <div className="flex flex-col gap-2 sm:col-span-2">
        {near ? (
          <div className="flex flex-wrap items-end gap-2">
            <SelectField
              label="Distance from you"
              value={radius}
              onChange={(e) => setRadius(e.target.value)}
            >
              {["5", "10", "25", "50", "100"].map((r) => (
                <option key={r} value={r}>
                  Within {r} miles
                </option>
              ))}
            </SelectField>
            <Button
              variant="secondary"
              onClick={() => onSubmit({ lat: undefined, lng: undefined, radius: undefined })}
            >
              Stop using my location
            </Button>
          </div>
        ) : (
          <Button variant="secondary" onClick={locate} loading={locating} className="self-start">
            Use my location
          </Button>
        )}
      </div>
      {error && (
        <div className="sm:col-span-2 lg:col-span-4">
          <Alert>{error}</Alert>
        </div>
      )}
      <div className="sm:col-span-2 lg:col-span-4">
        <Button type="submit">Search</Button>
      </div>
    </form>
  );
}

function ResultCard({ result: r, date }: { result: Result; date?: string }) {
  const href = facilityHref(r.slug, date);
  const avail = r.availability;
  return (
    <li className="flex flex-col gap-4 rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200 sm:flex-row">
      {r.cover_photo_url ? (
        <img
          src={r.cover_photo_url}
          alt={r.cover_photo_caption ?? ""}
          className="h-32 w-full rounded-xl object-cover sm:h-28 sm:w-40"
          loading="lazy"
        />
      ) : (
        <div
          aria-hidden="true"
          className="hidden h-28 w-40 rounded-xl bg-gradient-to-br from-green-100 to-green-200 sm:block"
        />
      )}
      <div className="flex flex-1 flex-col gap-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-lg font-semibold">
            <Link to={href} className="text-green-900 underline-offset-2 hover:underline">
              {r.name}
            </Link>
          </h3>
          <p className="text-sm text-slate-700">
            {[r.city, r.state].filter(Boolean).join(", ")}
            {r.distance_miles !== null && ` · ${r.distance_miles} mi`}
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          {r.sports.map((s) => (
            <Badge key={s} tone="bg-green-50 text-green-900 ring-1 ring-green-200">
              {sportLabel(s)}
            </Badge>
          ))}
        </div>
        {avail && (
          <div className="flex flex-col gap-2">
            <p className="text-slate-800">
              {avail.from_price_minor !== null && (
                <>
                  From <strong>{formatMoney(avail.from_price_minor, r.currency)}</strong> ·{" "}
                </>
              )}
              {avail.open_slots} open {avail.open_slots === 1 ? "slot" : "slots"}
            </p>
            <ul className="flex flex-wrap gap-2" aria-label={`Next open times at ${r.name}`}>
              {avail.next_slots.map((s) => (
                <li key={s.start}>
                  <Link
                    to={href}
                    className="inline-flex min-h-11 items-center rounded-lg bg-green-50 px-3 text-sm font-medium text-green-900 ring-1 ring-green-300 hover:bg-green-100"
                  >
                    {formatTime(s.start_local)}
                    <span className="sr-only">
                      , from {formatMoney(s.price_minor, r.currency)}, {s.courts_open}{" "}
                      {s.courts_open === 1 ? "court" : "courts"} open
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </li>
  );
}
