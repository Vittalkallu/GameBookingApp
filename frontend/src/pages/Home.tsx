import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { useMe } from "@/auth/useMe";
import { Button, Card, SelectField, TextField } from "@/components/ui";
import { SPORTS } from "@/lib/catalog";

export function HomePage() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const [sport, setSport] = useState("");
  const [q, setQ] = useState("");
  const [date, setDate] = useState(() =>
    new Intl.DateTimeFormat("en-CA", { dateStyle: "short" }).format(new Date()),
  );
  const search = (e: FormEvent) => {
    e.preventDefault();
    const params = new URLSearchParams(
      Object.entries({ sport, q: q.trim(), date }).filter(([, v]) => v),
    );
    navigate(`/search?${params.toString()}`);
  };
  return (
    <div className="flex flex-col gap-8">
      <section className="rounded-3xl bg-gradient-to-br from-green-700 to-green-900 px-6 py-12 text-white sm:px-10">
        <h1 className="text-3xl font-bold sm:text-4xl">Find a court. Book it in seconds.</h1>
        <p className="mt-3 max-w-xl text-lg text-green-50">
          Pickleball, badminton, tennis and more at local clubs and academies.
        </p>
        {!me && (
          <div className="mt-6 flex flex-wrap gap-3">
            <Link
              to="/signup"
              className="inline-flex min-h-11 items-center rounded-lg bg-white px-5 font-semibold text-green-900 hover:bg-green-50"
            >
              Create a free account
            </Link>
            <Link
              to="/login"
              className="inline-flex min-h-11 items-center rounded-lg px-5 font-semibold text-white ring-1 ring-white/70 hover:bg-white/10"
            >
              Sign in
            </Link>
          </div>
        )}
      </section>
      <Card>
        <h2 className="text-xl font-semibold">
          {me ? `Welcome, ${me.full_name.split(" ")[0]}. Where are you playing?` : "Find a court"}
        </h2>
        <form
          onSubmit={search}
          className="mt-4 grid gap-4 sm:grid-cols-3"
          aria-label="Quick search"
        >
          <SelectField label="Sport" value={sport} onChange={(e) => setSport(e.target.value)}>
            <option value="">Any sport</option>
            {SPORTS.map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </SelectField>
          <TextField label="City, ZIP or name" value={q} onChange={(e) => setQ(e.target.value)} />
          <TextField
            label="Date"
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
          <div className="sm:col-span-3">
            <Button type="submit">Search courts</Button>
          </div>
        </form>
      </Card>
    </div>
  );
}

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-md text-center">
      <h1 className="text-2xl font-bold">Page not found</h1>
      <p className="mt-2 text-slate-700">The page you're looking for doesn't exist.</p>
      <Link to="/" className="mt-4 inline-block font-semibold text-green-800 underline">
        Go home
      </Link>
    </div>
  );
}
