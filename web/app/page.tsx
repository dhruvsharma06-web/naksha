import Link from "next/link";
import { getApi, SAMPLE_PROJECTS } from "@/lib/api/client";

export default function Home() {
  const sample = getApi().isSample;
  return (
    <div className="space-y-8">
      <section>
        <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Design your home to the centimetre</h1>
        <p className="mt-2 max-w-2xl text-stone-600">
          Describe the house or draw it with exact measurements. Naksha checks it against building rules and Vastu,
          shows it in 3D and works out the bill of quantities.
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <Link href="/projects/new" className="rounded-md bg-amber-700 px-4 py-2 text-sm font-medium text-white hover:bg-amber-800">
            Start a new project
          </Link>
          <Link href="/editor" className="rounded-md border border-stone-300 bg-white px-4 py-2 text-sm font-medium hover:bg-stone-100">
            Open the plan editor
          </Link>
        </div>
      </section>

      {sample && (
        <section>
          <h2 className="text-lg font-semibold">Sample projects</h2>
          <p className="text-sm text-stone-500">Example plans from the repo fixtures.</p>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {Object.entries(SAMPLE_PROJECTS).map(([id, p]) => (
              <li key={id}>
                <Link
                  href={`/projects/${id}/designs/1`}
                  className="block rounded-lg border border-stone-200 bg-white p-4 hover:border-amber-500"
                  data-testid={`project-${id}`}
                >
                  <span className="text-xs font-semibold uppercase text-amber-700">Sample</span>
                  <p className="font-medium">{p.title}</p>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
