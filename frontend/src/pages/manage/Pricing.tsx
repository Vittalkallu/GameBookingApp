import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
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
import { WEEKDAYS } from "@/lib/catalog";
import { formatDate, formatMoney, formatTime, moneyInput, parseMoney, todayIn } from "@/lib/format";

import { CancellationPolicyCard } from "./CancellationPolicy";
import { useCourts, useFacility, useRefreshFacility, type Court } from "./hooks";

type Rule = Schemas["PriceRuleOut"];
type RuleKind = Schemas["PriceRuleKind"];

const KIND_LABEL: Record<RuleKind, string> = {
  date: "Specific date",
  time_window: "Time of day",
  day_type: "Weekdays / weekends",
};

const TIER_LABEL: Record<Schemas["TierName"], string> = {
  date: "Specific date",
  time_window: "Time of day",
  day_type: "Weekday/weekend",
  court_base: "Court rate",
  facility_default: "Standard rate",
};

const SHORT_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function describeRule(
  rule: Pick<Rule, "kind" | "on_date" | "days_of_week" | "day_type" | "start_time" | "end_time">,
): string {
  const window =
    rule.start_time && rule.end_time
      ? `${formatTime(rule.start_time)} – ${formatTime(rule.end_time)}`
      : "";
  switch (rule.kind) {
    case "date":
      return [formatDate(rule.on_date ?? "", { year: "numeric" }), window || "all day"].join(", ");
    case "time_window": {
      const days = rule.days_of_week?.length
        ? rule.days_of_week.map((d) => SHORT_DAYS[d]).join(", ")
        : "Every day";
      return `${days}, ${window}`;
    }
    case "day_type":
      return rule.day_type === "weekend"
        ? "Saturday and Sunday, all day"
        : "Monday to Friday, all day";
  }
}

const KIND_ORDER: RuleKind[] = ["date", "time_window", "day_type"];

export function PricingPage() {
  const { facility, canEdit } = useFacility();
  const courts = useCourts(facility.id);
  const rules = useQuery({
    queryKey: ["facility", facility.id, "price-rules"],
    queryFn: () =>
      unwrap(
        api.GET("/facilities/{facility_id}/price-rules", {
          params: { path: { facility_id: facility.id } },
        }),
      ),
  });
  const [editing, setEditing] = useState<Rule | "new" | null>(null);
  const courtName = (id: string | null) =>
    id ? (courts.data?.find((c) => c.id === id)?.name ?? "Archived court") : "All courts";
  const sorted = [...(rules.data ?? [])].sort(
    (a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind),
  );

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <h2 className="text-xl font-semibold">How prices are chosen</h2>
        <p className="mt-1 text-slate-700">
          Every rate is per hour; a slot costs rate × minutes ÷ 60. For each slot, the first match
          from this list wins, checked at the slot&apos;s start time:
        </p>
        <ol className="mt-3 list-decimal space-y-1 pl-6 text-slate-800">
          <li>Specific date rules (holidays, events)</li>
          <li>Time-of-day rules (e.g. weekday peak 5–9 PM)</li>
          <li>Weekday or weekend rules</li>
          <li>
            The court&apos;s own rate (set on{" "}
            <Link to="../courts" className="underline">
              Courts
            </Link>
            )
          </li>
          <li>
            Your standard rate (
            {facility.default_hourly_rate_minor !== null
              ? `${formatMoney(facility.default_hourly_rate_minor, facility.currency)}/h`
              : "not set"}
            , on{" "}
            <Link to="../details" className="underline">
              Details
            </Link>
            )
          </li>
        </ol>
        <p className="mt-3 text-sm text-slate-600">
          If two rules of the same kind match, a rule for one court beats an all-courts rule, then
          the higher priority wins, then the newest. Changing prices never changes existing
          bookings.
        </p>
      </Card>

      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-xl font-semibold">Pricing rules</h2>
          {canEdit && editing === null && (
            <Button onClick={() => setEditing("new")}>Add rule</Button>
          )}
        </div>
        {editing === "new" && (
          <RuleForm courts={courts.data ?? []} onDone={() => setEditing(null)} />
        )}
        {rules.isPending ? (
          <PageLoading />
        ) : rules.isError ? (
          <Alert>{errorMessage(rules.error)}</Alert>
        ) : sorted.length === 0 ? (
          editing === null && (
            <EmptyState title="No rules yet">
              Every slot uses the court or standard rate.
            </EmptyState>
          )
        ) : (
          <ul className="mt-2 flex flex-col gap-3" aria-label="Pricing rules">
            {sorted.map((rule) =>
              editing !== "new" && editing?.id === rule.id ? (
                <li key={rule.id}>
                  <RuleForm
                    rule={rule}
                    courts={courts.data ?? []}
                    onDone={() => setEditing(null)}
                  />
                </li>
              ) : (
                <li
                  key={rule.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl p-4 ring-1 ring-slate-200"
                >
                  <div>
                    <p className="font-semibold">
                      {rule.label} · {formatMoney(rule.rate_minor, facility.currency)}/h
                    </p>
                    <p className="text-sm text-slate-700">
                      {KIND_LABEL[rule.kind]}: {describeRule(rule)} · {courtName(rule.court_id)}
                      {rule.priority > 0 && ` · priority ${rule.priority}`}
                    </p>
                  </div>
                  {canEdit && editing === null && (
                    <Button variant="secondary" onClick={() => setEditing(rule)}>
                      Edit<span className="sr-only"> rule {rule.label}</span>
                    </Button>
                  )}
                </li>
              ),
            )}
          </ul>
        )}
      </Card>

      <PricePreview courts={courts.data ?? []} />

      <CancellationPolicyCard />
    </div>
  );
}

// ------------------------------------------------------------------ rule form

interface RuleDraft {
  kind: RuleKind;
  label: string;
  rate: string;
  court_id: string;
  priority: string;
  on_date: string;
  day_type: "weekday" | "weekend";
  days_of_week: number[];
  start_time: string;
  end_time: string;
}

function draftFrom(rule?: Rule): RuleDraft {
  return {
    kind: rule?.kind ?? "time_window",
    label: rule?.label ?? "",
    rate: moneyInput(rule?.rate_minor),
    court_id: rule?.court_id ?? "",
    priority: String(rule?.priority ?? 0),
    on_date: rule?.on_date ?? "",
    day_type: rule?.day_type ?? "weekend",
    days_of_week: rule?.days_of_week ?? [],
    start_time: rule?.start_time ? (rule.start_time === "24:00" ? "00:00" : rule.start_time) : "",
    end_time: rule?.end_time ? (rule.end_time === "24:00" ? "00:00" : rule.end_time) : "",
  };
}

export function ruleBody(d: RuleDraft): Schemas["PriceRuleIn"] | string {
  const rate = parseMoney(d.rate);
  if (!d.label.trim()) return "Give the rule a name, e.g. Weekday peak.";
  if (rate === null) return "Enter an hourly rate like 30 or 30.50.";
  const end = d.end_time === "00:00" ? "24:00" : d.end_time;
  const hasWindow = Boolean(d.start_time || d.end_time);
  if (hasWindow && (!d.start_time || !d.end_time)) return "Enter both a start and end time.";
  const base = {
    label: d.label.trim(),
    rate_minor: rate,
    court_id: d.court_id || null,
    priority: Number(d.priority) || 0,
  };
  switch (d.kind) {
    case "date":
      if (!d.on_date) return "Choose a date.";
      return {
        ...base,
        kind: "date",
        on_date: d.on_date,
        ...(hasWindow ? { start_time: d.start_time, end_time: end } : {}),
      };
    case "time_window":
      if (!hasWindow) return "Enter a start and end time.";
      return {
        ...base,
        kind: "time_window",
        start_time: d.start_time,
        end_time: end,
        days_of_week: d.days_of_week.length ? d.days_of_week : null,
      };
    case "day_type":
      return { ...base, kind: "day_type", day_type: d.day_type };
  }
}

function RuleForm({ rule, courts, onDone }: { rule?: Rule; courts: Court[]; onDone: () => void }) {
  const { facility } = useFacility();
  const qc = useQueryClient();
  const refresh = useRefreshFacility(facility.id);
  const [d, setD] = useState<RuleDraft>(() => draftFrom(rule));
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof RuleDraft>(k: K, v: RuleDraft[K]) => setD((x) => ({ ...x, [k]: v }));

  const save = useMutation({
    mutationFn: (body: Schemas["PriceRuleIn"]) =>
      rule
        ? unwrap(
            api.PUT("/facilities/{facility_id}/price-rules/{rule_id}", {
              params: { path: { facility_id: facility.id, rule_id: rule.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/facilities/{facility_id}/price-rules", {
              params: { path: { facility_id: facility.id } },
              body,
            }),
          ),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["facility", facility.id] });
      onDone();
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (ruleId: string) =>
      unwrap(
        api.DELETE("/facilities/{facility_id}/price-rules/{rule_id}", {
          params: { path: { facility_id: facility.id, rule_id: ruleId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      onDone();
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const body = ruleBody(d);
    if (typeof body === "string") return setError(body);
    setError(null);
    save.mutate(body);
  };

  return (
    <form
      onSubmit={onSubmit}
      aria-label={rule ? `Edit rule ${rule.label}` : "New pricing rule"}
      className="mb-4 grid gap-4 rounded-xl bg-slate-50 p-4 ring-1 ring-slate-200 sm:grid-cols-2"
    >
      <SelectField
        label="Rule type"
        value={d.kind}
        onChange={(e) => set("kind", e.target.value as RuleKind)}
      >
        <option value="time_window">Time of day (e.g. peak hours)</option>
        <option value="day_type">Weekdays or weekends</option>
        <option value="date">Specific date (holiday, event)</option>
      </SelectField>
      <TextField
        label="Name"
        required
        maxLength={60}
        placeholder="e.g. Weekday peak"
        value={d.label}
        onChange={(e) => set("label", e.target.value)}
      />
      <TextField
        label="Hourly rate (USD)"
        required
        inputMode="decimal"
        placeholder="30.00"
        value={d.rate}
        onChange={(e) => set("rate", e.target.value)}
      />
      <SelectField
        label="Applies to"
        value={d.court_id}
        onChange={(e) => set("court_id", e.target.value)}
      >
        <option value="">All courts</option>
        {courts.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </SelectField>

      {d.kind === "date" && (
        <TextField
          label="Date"
          type="date"
          required
          value={d.on_date}
          onChange={(e) => set("on_date", e.target.value)}
        />
      )}
      {d.kind === "day_type" && (
        <SelectField
          label="Days"
          value={d.day_type}
          onChange={(e) => set("day_type", e.target.value as RuleDraft["day_type"])}
        >
          <option value="weekday">Weekdays (Mon–Fri)</option>
          <option value="weekend">Weekends (Sat–Sun)</option>
        </SelectField>
      )}
      {d.kind !== "day_type" && (
        <div className="grid grid-cols-2 gap-3 sm:col-span-2">
          <TextField
            label={d.kind === "date" ? "From (optional)" : "From"}
            type="time"
            step={900}
            value={d.start_time}
            onChange={(e) => set("start_time", e.target.value)}
          />
          <TextField
            label={d.kind === "date" ? "Until (optional)" : "Until"}
            type="time"
            step={900}
            hint="00:00 means midnight."
            value={d.end_time}
            onChange={(e) => set("end_time", e.target.value)}
          />
        </div>
      )}
      {d.kind === "time_window" && (
        <fieldset className="sm:col-span-2">
          <legend className="font-medium text-slate-900">On these days (none = every day)</legend>
          <div className="mt-2 flex flex-wrap gap-2">
            {WEEKDAYS.map((name, i) => (
              <Checkbox
                key={name}
                label={name.slice(0, 3)}
                aria-label={name}
                checked={d.days_of_week.includes(i)}
                onChange={(e) =>
                  set(
                    "days_of_week",
                    e.target.checked
                      ? [...d.days_of_week, i].sort()
                      : d.days_of_week.filter((x) => x !== i),
                  )
                }
              />
            ))}
          </div>
        </fieldset>
      )}
      <TextField
        label="Priority (0–100)"
        type="number"
        min={0}
        max={100}
        hint="Only matters when two rules of the same type match."
        value={d.priority}
        onChange={(e) => set("priority", e.target.value)}
      />
      {error && (
        <div className="sm:col-span-2">
          <Alert>{error}</Alert>
        </div>
      )}
      <div className="flex flex-wrap gap-3 sm:col-span-2">
        <Button type="submit" loading={save.isPending}>
          {rule ? "Save rule" : "Add rule"}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        {rule && (
          <Button
            variant="danger"
            loading={remove.isPending}
            onClick={() => {
              if (window.confirm(`Delete the rule “${rule.label}”?`)) remove.mutate(rule.id);
            }}
          >
            Delete rule
          </Button>
        )}
      </div>
    </form>
  );
}

// ------------------------------------------------------------------ preview

function PricePreview({ courts }: { courts: Court[] }) {
  const { facility } = useFacility();
  const [courtId, setCourtId] = useState("");
  const [start, setStart] = useState(() => todayIn(facility.timezone));
  const selected = courtId || courts[0]?.id || "";
  const calendar = useQuery({
    queryKey: ["facility", facility.id, "price-calendar", selected, start],
    enabled: Boolean(selected),
    queryFn: () =>
      unwrap(
        api.GET("/facilities/{facility_id}/price-calendar", {
          params: {
            path: { facility_id: facility.id },
            query: { court_id: selected, start, days: 7 },
          },
        }),
      ),
  });

  return (
    <Card>
      <h2 className="text-xl font-semibold">Price preview</h2>
      <p className="mt-1 mb-4 text-slate-700">
        What players would pay for each slot over the next week.
      </p>
      {courts.length === 0 ? (
        <EmptyState title="Add a court to preview prices" />
      ) : (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2">
            <SelectField
              label="Court"
              value={selected}
              onChange={(e) => setCourtId(e.target.value)}
            >
              {courts.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </SelectField>
            <TextField
              label="Starting"
              type="date"
              value={start}
              onChange={(e) => e.target.value && setStart(e.target.value)}
            />
          </div>
          {calendar.isPending ? (
            <PageLoading />
          ) : calendar.isError ? (
            <Alert>{errorMessage(calendar.error)}</Alert>
          ) : (
            <div className="flex flex-col gap-2">
              {calendar.data.days.map((day, i) => (
                <details key={day.date} open={i === 0} className="rounded-lg ring-1 ring-slate-200">
                  <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-2 px-3 font-medium">
                    <span>{formatDate(day.date)}</span>
                    <span className="text-sm font-normal text-slate-700">
                      {day.closed_reason
                        ? `Closed: ${day.closed_reason}`
                        : day.slots.length === 0
                          ? "Closed"
                          : priceRange(day.slots, facility.currency)}
                    </span>
                  </summary>
                  {day.slots.length > 0 && (
                    <table className="w-full text-left text-sm">
                      <caption className="sr-only">Prices on {formatDate(day.date)}</caption>
                      <thead className="bg-slate-50 text-slate-700">
                        <tr>
                          <th scope="col" className="px-3 py-2 font-medium">
                            Time
                          </th>
                          <th scope="col" className="px-3 py-2 font-medium">
                            Price
                          </th>
                          <th scope="col" className="px-3 py-2 font-medium">
                            Why
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {day.slots.map((s) => (
                          <tr key={s.start} className="border-t border-slate-100">
                            <td className="px-3 py-2 whitespace-nowrap">
                              {formatTime(s.start_local)} – {formatTime(s.end_local)}
                            </td>
                            <td className="px-3 py-2 font-medium">
                              {s.price_minor !== null
                                ? formatMoney(s.price_minor, facility.currency)
                                : "No price"}
                            </td>
                            <td className="px-3 py-2 text-slate-700">
                              {s.tier
                                ? `${s.label} (${TIER_LABEL[s.tier]})`
                                : "Set a standard rate"}
                              {s.blocked && (
                                <span className="ml-2 font-medium text-amber-900">
                                  · Maintenance
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </details>
              ))}
            </div>
          )}
        </>
      )}
    </Card>
  );
}

function priceRange(slots: Schemas["PriceSlotOut"][], currency: string): string {
  const prices = slots.map((s) => s.price_minor).filter((p): p is number => p !== null);
  if (prices.length === 0) return "No prices set";
  const lo = Math.min(...prices);
  const hi = Math.max(...prices);
  return lo === hi
    ? formatMoney(lo, currency)
    : `${formatMoney(lo, currency)} – ${formatMoney(hi, currency)}`;
}
