import { Suspense } from "react";
import { ScannerHub } from "@/components/scanner/scanner-hub";

export const metadata = { title: "Creator Scanner // RECAST" };

export default function ScannerPage() {
  return (
    <Suspense fallback={<div className="px-6 py-10 font-mono text-sm text-muted-foreground">› loading scanner…</div>}>
      <ScannerHub />
    </Suspense>
  );
}
