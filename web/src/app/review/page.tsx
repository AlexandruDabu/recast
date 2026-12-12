import { SectionLabel } from "@/components/hack/frame";
import { ReviewBoard } from "@/components/review/review-board";

export const metadata = { title: "Review // RECAST" };

export default function ReviewPage() {
  return (
    <main className="mx-auto w-full max-w-7xl px-5 py-10">
      <SectionLabel>review · renders to rate</SectionLabel>
      <h1 className="mt-3 font-mono text-3xl font-semibold tracking-tight">Would Selly spot it?</h1>
      <div className="mt-6">
        <ReviewBoard />
      </div>
    </main>
  );
}
