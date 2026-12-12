import { Suspense } from "react";
import { NegotiatorView } from "@/components/negotiator/negotiator-view";

export const metadata = { title: "Negotiator // RECAST" };

export default function NegotiatorPage() {
  return (
    <Suspense fallback={<div className="px-6 py-10 font-mono text-sm text-muted-foreground">› loading negotiator…</div>}>
      <NegotiatorView />
    </Suspense>
  );
}
