import { notFound } from "next/navigation";
import { StudioShell } from "@/components/studio/studio-shell";
import { getProject, PROJECTS } from "@/lib/demo-data";

export function generateStaticParams() {
  return PROJECTS.map((p) => ({ id: p.id }));
}

export async function generateMetadata(props: PageProps<"/studio/[id]">) {
  const { id } = await props.params;
  const p = getProject(id);
  return { title: p ? `${p.title} // RECAST` : "Studio // RECAST" };
}

export default async function StudioPage(props: PageProps<"/studio/[id]">) {
  const { id } = await props.params;
  const project = getProject(id);
  if (!project) notFound();
  return <StudioShell project={project} />;
}
