"use client";

import { useState } from "react";
import { BadgeCheck, Coins, FileSignature, Stamp } from "lucide-react";
import { Frame } from "@/components/hack/frame";
import { Switch } from "@/components/ui/switch";
import type { Project } from "@/lib/types";

/** Consent & reuse license: the creator approves every version and earns per export. */
export function LicensePanel({ project }: { project: Project }) {
  const [label, setLabel] = useState(true);
  const rows = [
    {
      icon: FileSignature,
      k: "reuse license",
      v: "Sponsor swaps + localization of this video",
      tone: "text-foreground/90",
    },
    {
      icon: BadgeCheck,
      k: "approval",
      v: `Every new version needs ${project.creator}'s sign-off before export`,
      tone: "text-foreground/90",
    },
    {
      icon: Coins,
      k: "royalty",
      v: "Creator is paid on every exported recast",
      tone: "text-primary",
    },
  ];

  return (
    <Frame
      index="05"
      label="consent & license"
      brackets={false}
      actions={<span className="label-mono text-[9.5px] text-muted-foreground">terms shown are illustrative</span>}
    >
      <div className="grid gap-x-6 gap-y-3 p-4 md:grid-cols-2 xl:grid-cols-4">
        {rows.map(({ icon: Icon, k, v, tone }) => (
          <div key={k} className="flex items-start gap-2.5">
            <Icon className="mt-0.5 size-4 shrink-0 text-primary/80" />
            <div className="min-w-0">
              <div className="label-mono text-[9.5px] text-muted-foreground/70">{k}</div>
              <div className={`text-[12.5px] leading-snug ${tone}`}>{v}</div>
            </div>
          </div>
        ))}
        <label className="flex cursor-pointer items-start gap-2.5">
          <Stamp className="mt-0.5 size-4 shrink-0 text-primary/80" />
          <div className="min-w-0 flex-1">
            <div className="label-mono text-[9.5px] text-muted-foreground/70">export label</div>
            <div className="flex items-center justify-between gap-2 text-[12.5px] text-foreground/90">
              “AI-edited” disclosure
              <Switch size="sm" checked={label} onCheckedChange={setLabel} />
            </div>
          </div>
        </label>
      </div>
    </Frame>
  );
}
