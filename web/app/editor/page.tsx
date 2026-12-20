"use client";

import dynamic from "next/dynamic";
import { Loading } from "@/components/States";

// The editor keeps its draft in localStorage, so it renders only in the browser.
const EditorApp = dynamic(() => import("@/components/editor/EditorApp"), {
  ssr: false,
  loading: () => <Loading what="Loading editor" />,
});

export default function EditorPage() {
  return <EditorApp />;
}
