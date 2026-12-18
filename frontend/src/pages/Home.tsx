import { Link } from "react-router";

import { useMe } from "@/auth/useMe";
import { Card } from "@/components/ui";

export function HomePage() {
  const { data: me } = useMe();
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
          {me ? `Welcome, ${me.full_name.split(" ")[0]}` : "Coming soon"}
        </h2>
        <p className="mt-2 text-slate-700">
          Court search and booking are on their way. In the meantime you can{" "}
          {me ? (
            <Link to="/account" className="font-medium text-green-800 underline">
              set up your profile
            </Link>
          ) : (
            <Link to="/signup" className="font-medium text-green-800 underline">
              create your account
            </Link>
          )}
          .
        </p>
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
