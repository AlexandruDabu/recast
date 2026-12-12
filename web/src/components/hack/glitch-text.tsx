import { cn } from "@/lib/utils";

export function GlitchText({
  text,
  className,
  as: Tag = "span",
}: {
  text: string;
  className?: string;
  as?: "span" | "h1" | "h2";
}) {
  return (
    <Tag data-text={text} className={cn("glitch", className)}>
      {text}
    </Tag>
  );
}
