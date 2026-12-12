import { Suspense } from "react";
import { CreateView } from "@/components/create/create-view";

export const metadata = { title: "Create // RECAST" };

export default function CreatePage() {
  return (
    <Suspense fallback={null}>
      <CreateView />
    </Suspense>
  );
}
