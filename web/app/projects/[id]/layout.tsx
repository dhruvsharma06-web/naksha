import { Suspense, type ReactNode } from "react";
import { Loading } from "@/components/States";

// Project pages read the project id from the URL, which is only known at request time.
// Suspense lets Next.js prerender the shell and stream the page in.
export default function ProjectLayout({ children }: { children: ReactNode }) {
  return <Suspense fallback={<Loading />}>{children}</Suspense>;
}
