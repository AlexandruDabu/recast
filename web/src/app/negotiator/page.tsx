import { Suspense } from "react";
import { CampaignsView } from "@/components/negotiator/campaigns-view";

export const metadata = { title: "Negotiator // RECAST" };

export default function NegotiatorPage() {
  return (
    <Suspense fallback={<div className="px-6 py-10 font-mono text-sm text-muted-foreground">› loading negotiator…</div>}>
      <CampaignsView />
    </Suspense>
  );
}
