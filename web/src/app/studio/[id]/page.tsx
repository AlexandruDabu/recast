import { Suspense } from "react";
import { StudioShell } from "@/components/studio/studio-shell";
import { getProject, PROJECTS } from "@/lib/demo-data";

export function generateStaticParams() {
  return PROJECTS.map((p) => ({ id: p.id }));
}

export async function generateMetadata(props: PageProps<"/studio/[id]">) {
  const { id } = await props.params;
  const p = getProject(id);
  return { title: p ? `${p.title} // RECAST` : `${id} // RECAST` };
}

export default function StudioPage(props: PageProps<"/studio/[id]">) {
  return (
    <Suspense fallback={<div className="px-6 py-10 font-mono text-sm text-muted-foreground">› loading studio…</div>}>
      <StudioRoute params={props.params} />
    </Suspense>
  );
}

async function StudioRoute({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Fixtures render instantly; the shell upgrades to live backend data on mount.
  return <StudioShell id={id} initial={getProject(id) ?? null} />;
}
