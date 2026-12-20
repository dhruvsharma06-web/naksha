"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export function ProjectTabs({ projectId }: { projectId: string }) {
  const path = usePathname();
  const base = `/projects/${encodeURIComponent(projectId)}`;
  const tabs = [
    { href: `${base}/designs/1`, label: "Design", match: `${base}/designs` },
    { href: `${base}/boq`, label: "BOQ" },
    { href: `${base}/quotes`, label: "Quotes" },
    { href: `${base}/value`, label: "Rent & resale" },
    { href: `${base}/renovation`, label: "Renovation" },
    { href: `${base}/care`, label: "Stages & care" },
    { href: `${base}/deviations`, label: "Site deviations" },
    { href: `${base}/studio`, label: "Studio" },
  ];
  return (
    <nav aria-label="Project sections" className="mb-4 flex gap-1 overflow-x-auto border-b border-stone-200 text-sm">
      {tabs.map((t) => {
        const active = path.startsWith(t.match ?? t.href);
        return (
          <Link
            key={t.href}
            href={t.href}
            aria-current={active ? "page" : undefined}
            className={`whitespace-nowrap border-b-2 px-3 py-2 ${active ? "border-amber-600 font-medium text-stone-900" : "border-transparent text-stone-600 hover:text-stone-800"}`}
          >
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
