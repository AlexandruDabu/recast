/** The product story: one campaign (AURUM) walked end to end with real data. Used by the homepage and the story bar. */

export type StoryKey = "research" | "vet" | "negotiate" | "recast" | "create";

export type StoryStep = {
  n: string;
  key: StoryKey;
  verb: string;
  title: string;
  line: string;
  href: string;
  module: string;
  proof: string[];
};

export const STORY_BRAND = "AURUM launch";

export const STORY: StoryStep[] = [
  {
    n: "01",
    key: "research",
    verb: "Research",
    title: "Find who your buyers already watch",
    line: "Describe the product and the kind of creators you want. We search TikTok and Instagram, pull real stats and rank every account against your brief.",
    href: "/scanner?d=d9e995d6e60",
    module: "scanner · discover",
    proof: ["205 posts searched", "34 creators fit the AURUM brief", "past paid promos detected"],
  },
  {
    n: "02",
    key: "vet",
    verb: "Vet",
    title: "Check one creator, video by video",
    line: "Before any money moves, we watch their recent videos, read the audience, find past sponsors and explain every brand-safety flag.",
    href: "/scanner?id=s47dfefaa98",
    module: "scanner · deep scan",
    proof: ["@selly · fit 68 / 100", "past festive food deal found", "risks explained, not hidden"],
  },
  {
    n: "03",
    key: "negotiate",
    verb: "Negotiate",
    title: "Close every deal inside your budget",
    line: "Set one budget, how many creators and videos, and a fee range. The agent asks for audience data, prices each creator and negotiates like your partnerships lead.",
    href: "/negotiator?c=cbe54c1b91f",
    module: "negotiator",
    proof: ["6 creators, the same ones the scan found", "3 signed · €5,200 of €8,000", "€8.50 CPM, under target"],
  },
  {
    n: "04",
    key: "recast",
    verb: "Recast",
    title: "Adapt the video anywhere",
    line: "Once the video exists, we re-make it for a new product, city or country: the products on the desk, the product in hand, the script and the voice. No reshoot.",
    href: "/studio/selly-aurum",
    module: "studio",
    proof: ["new products, his hands stay live", "new script in his own voice", "any product · city · country"],
  },
  {
    n: "05",
    key: "create",
    verb: "Create",
    title: "Make the next videos from scratch",
    line: "With everything learned on the way (the audience, the formats that work, the brief), we generate short UGC-style videos for a song or a product: 10–20 s, captioned, on the beat, ready for TikTok and Instagram.",
    href: "/create",
    module: "create",
    proof: ["the hook found in the song", "formats picked for the audience", "fictional creators, real song"],
  },
];

/** The one step that stays human. Sits between negotiate and recast. */
export const CREATOR_STEP = { title: "The creator films", line: "The one job we leave to them: making the content." };

export const TEAM_JOBS: { job: string; us: boolean }[] = [
  { job: "market research", us: true },
  { job: "creator discovery", us: true },
  { job: "vetting & brand safety", us: true },
  { job: "outreach", us: true },
  { job: "rate negotiation", us: true },
  { job: "budget & CPM tracking", us: true },
  { job: "hero content: the creator's craft", us: false },
  { job: "content at scale: UGC for every audience", us: true },
  { job: "localisation: city, country, language", us: true },
  { job: "re-use for the next product", us: true },
];

export function storyKeyFor(pathname: string, search: URLSearchParams): StoryKey | null {
  if (pathname.startsWith("/scanner")) return search.get("mode") === "scan" || search.get("id") || search.get("job") ? "vet" : "research";
  if (pathname.startsWith("/negotiator")) return "negotiate";
  if (pathname.startsWith("/studio")) return "recast";
  if (pathname.startsWith("/create")) return "create";
  return null;
}
