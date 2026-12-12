import type { ChatMessage, PlanItem, Project } from "./types";

/**
 * Local stand-in for the Director agent until the backend is wired.
 * Maps a request onto the Promo Map deterministically. Replies are flagged `simulated`.
 */

const stamp = () => new Date().toLocaleTimeString("en-GB", { hour12: false });

export function greeting(project: Project, at = "boot"): ChatMessage {
  const n = project.moments.length;
  return {
    id: "hello",
    role: "director",
    at,
    text: `Decompiled “${project.title}”. Found ${n} promo moments. Sponsor: ${project.pitch.sponsor}. Tell me what this video should promote now. Attach product shots, or I can generate them.`,
    log: [
      `ingest ${project.width}x${project.height}@${project.fps} · ${project.duration.toFixed(2)}s`,
      `transcript ${project.transcript.length} lines · ${project.pitch.language.toLowerCase()}`,
      `promo map ${n} moments ✓`,
    ],
  };
}

function linesIn(project: Project, start: number, end: number) {
  return project.transcript
    .filter((l) => l.start < end && l.end > start)
    .map((l) => l.text)
    .join(" ");
}

export function simulateDirector(project: Project, request: string): { reply: ChatMessage; plan: PlanItem[] } {
  const r = request.toLowerCase();
  const translate = /english|engleză|translate|spanish|german/.test(r);
  const speechOnly = /only.*(spoken|speech|line)|doar/.test(r);

  const plan: PlanItem[] = [];
  for (const m of project.moments) {
    if (m.id === "standup-cta") continue; // non-brand, keep
    const isVoice = m.lane === "speech" || m.lane === "cta";
    if (translate && !isVoice) continue;
    if (speechOnly && !isVoice) continue;

    if (isVoice) {
      plan.push({
        id: `p-${m.id}`,
        momentId: m.id,
        change: translate ? "Translate line, keep timing" : "Rewrite line for the new brief",
        original: linesIn(project, m.start, m.end),
        newLine: translate
          ? "Translation queued: same duration (±10%), Selly’s voice"
          : "Rewrite queued: same length (±10%), Selly’s tone",
        asset: { kind: "generate", label: "Voice clone · Selly" },
        methods: m.methods,
        difficulty: m.difficulty,
        enabled: true,
      });
    } else if (m.methods.includes("ai-video")) {
      plan.push({
        id: `p-${m.id}`,
        momentId: m.id,
        change: `Replace ${m.title.toLowerCase()} on short segments`,
        asset: { kind: "attach", label: "Product photo: front + 2 angles" },
        methods: m.methods,
        difficulty: m.difficulty,
        enabled: m.difficulty !== "risky",
      });
    } else {
      plan.push({
        id: `p-${m.id}`,
        momentId: m.id,
        change: m.lane === "logo" ? "Re-brand packaging wordmarks" : `Replace ${m.title} with the new range`,
        asset: {
          kind: "generate",
          label: m.lane === "logo" ? "Brand wordmark (vector)" : "Hero still: new products, same angle & light",
        },
        methods: m.methods,
        difficulty: m.difficulty,
        enabled: true,
      });
    }
  }

  const lanes = new Set(plan.map((p) => project.moments.find((m) => m.id === p.momentId)!.lane));
  const risky = plan.filter((p) => p.difficulty === "risky");
  const intent = translate ? "localize" : speechOnly ? "rewrite_speech" : "sponsor_swap";

  const text =
    `Mapped your request to ${plan.length} moment${plan.length === 1 ? "" : "s"} across ${lanes.size} lane${lanes.size === 1 ? "" : "s"}. ` +
    (translate
      ? "Every spoken line gets translated in Selly’s cloned voice with lip sync; visuals stay untouched. "
      : "Product, packaging and spoken sponsor lines stay consistent with each other. ") +
    (risky.length
      ? `${risky.length} risky moment${risky.length > 1 ? "s are" : " is"} disabled by default; enable after a key-frame preview. `
      : "") +
    "Review the Edit Plan, then hit Recast.";

  return {
    plan,
    reply: {
      id: `d-${Date.now()}`,
      role: "director",
      at: stamp(),
      simulated: true,
      text,
      log: [
        `parse brief → intent: ${intent}`,
        `resolve → ${plan.map((p) => p.momentId).join(", ")}`,
        "lane consistency check ✓",
        `voice budget ${plan
          .map((p) => project.moments.find((m) => m.id === p.momentId)!)
          .filter((m) => m.lane === "speech" || m.lane === "cta")
          .reduce((s, m) => s + (m.end - m.start), 0)
          .toFixed(1)}s → rewrite ±10%`,
      ],
    },
  };
}
