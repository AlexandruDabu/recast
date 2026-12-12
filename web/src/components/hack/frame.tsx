import { cn } from "@/lib/utils";

type FrameProps = React.ComponentProps<"section"> & {
  /** Header label, e.g. "promo map". Rendered as `[ 01 // PROMO MAP ]`. */
  label?: string;
  index?: string;
  /** Right side of the header (badges, actions). */
  actions?: React.ReactNode;
  /** Glowing corner brackets. */
  brackets?: boolean;
  bodyClassName?: string;
};

/** Panel with terminal-style header and optional corner brackets. */
export function Frame({
  label,
  index,
  actions,
  brackets = true,
  className,
  bodyClassName,
  children,
  ...props
}: FrameProps) {
  return (
    <section
      className={cn(
        "relative rounded-md border border-border bg-panel/80 backdrop-blur-sm",
        className,
      )}
      {...props}
    >
      {brackets && <Brackets />}
      {(label || actions) && (
        <header className="flex h-9 items-center gap-3 border-b border-border px-3">
          {label && (
            <span className="label-mono flex items-center gap-1.5 text-muted-foreground">
              <span className="text-primary/70">[</span>
              {index && (
                <>
                  <span className="text-primary">{index}</span>
                  <span className="text-muted-foreground/50">{"//"}</span>
                </>
              )}
              <span className="text-foreground/90">{label}</span>
              <span className="text-primary/70">]</span>
            </span>
          )}
          {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cn("relative", bodyClassName)}>{children}</div>
    </section>
  );
}

export function Brackets({ className }: { className?: string }) {
  const c = "pointer-events-none absolute size-2.5 border-primary/70";
  return (
    <span aria-hidden className={cn("contents", className)}>
      <span className={cn(c, "-top-px -left-px rounded-tl-md border-t border-l")} />
      <span className={cn(c, "-top-px -right-px rounded-tr-md border-t border-r")} />
      <span className={cn(c, "-bottom-px -left-px rounded-bl-md border-b border-l")} />
      <span className={cn(c, "-right-px -bottom-px rounded-br-md border-r border-b")} />
    </span>
  );
}

/** Small mono key/value used in metadata rows. */
export function Meta({
  k,
  v,
  className,
}: {
  k: string;
  v: React.ReactNode;
  className?: string;
}) {
  return (
    <span className={cn("flex items-baseline gap-1.5 font-mono text-[11px]", className)}>
      <span className="text-muted-foreground/70">{k}</span>
      <span className="text-foreground/90">{v}</span>
    </span>
  );
}

export function SectionLabel({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("label-mono flex items-center gap-3 text-muted-foreground", className)}>
      <span className="text-primary">{">"}</span>
      {children}
      <span className="h-px flex-1 bg-gradient-to-r from-border to-transparent" />
    </div>
  );
}
