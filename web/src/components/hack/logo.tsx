import { cn } from "@/lib/utils";

/** reverseAI mark: a mirrored R ("Я") in a bracket box. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "relative inline-flex size-7 items-center justify-center rounded-[3px] border border-primary/60 bg-primary/10 font-mono text-[15px] font-bold leading-none text-primary text-glow",
        className,
      )}
      aria-hidden
    >
      Я
      <span className="absolute -right-px -bottom-px size-1.5 bg-primary" />
    </span>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      <span className="flex flex-col leading-none">
        <span className="font-mono text-[13px] font-semibold tracking-tight">
          <span className="text-primary">Я</span>everse<span className="text-primary">AI</span>
        </span>
        <span className="label-mono mt-0.5 text-[9px] text-muted-foreground">recast // v0.1</span>
      </span>
    </span>
  );
}
