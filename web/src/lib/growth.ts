/** Creator Scanner + Negotiator shapes (docs/CONTRACT.md §5). */

export type ScanVideo = {
  id: string;
  url: string;
  title: string;
  poster?: string;
  duration: number;
  postedAt?: string | null;
  views?: number | null;
  sponsor?: string | null;
  summary: string;
  fit: number;
};

export type ScanReport = {
  id: string;
  createdAt: string;
  handle: string;
  platform: "youtube" | "tiktok" | "instagram" | "mixed";
  name?: string | null;
  followers?: number | null;
  brief: string;
  score: number;
  verdict: string;
  language: string;
  audience: { label: string; value: number }[];
  style: string[];
  flags: { ok: boolean; text: string; videoId?: string; t?: number }[];
  reasons: { text: string; videoId?: string; t?: number }[];
  pastSponsors: string[];
  videos: ScanVideo[];
  recast: { videoId: string; why: string }[];
  rate?: { low: number; high: number; currency: string; basis: string } | null;
};

export type Terms = {
  fee: number;
  currency: string;
  deliverables: string[];
  usageMonths: number;
  recastReuse: boolean;
  royaltyPct: number;
  exclusivityDays: number;
};

export type DealLimits = {
  currency: string;
  targetFee: number;
  maxFee: number;
  deliverables: string[];
  usageMonths: number;
  recastReuse: boolean;
  maxRoyaltyPct: number;
};

export type DealMessage = {
  id: string;
  from: "agent" | "creator";
  subject?: string;
  text: string;
  terms?: Terms;
  note?: string;
  simulated?: boolean;
  at: string;
};

export type Deal = {
  id: string;
  createdAt: string;
  scanId?: string | null;
  creator: string;
  brand: string;
  brief: string;
  limits: DealLimits;
  status: "open" | "agreed" | "walked";
  terms: Terms;
  messages: DealMessage[];
  license?: { creator: string; brand: string; terms: Terms; approvals: string[]; signedAt: string } | null;
};

export const money = (n: number, currency: string) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(n);

export const compact = (n: number) => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(n);

export const duration = (s: number) => {
  const m = Math.floor(s / 60);
  const ss = Math.round(s % 60);
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${m}:${String(ss).padStart(2, "0")}`;
};

/** Shown only when the backend is unreachable; the UI labels it "sample output". */
export const SAMPLE_SCAN: ScanReport = {
  id: "sample",
  createdAt: "2026-12-12T09:00:00Z",
  handle: "@creator",
  platform: "youtube",
  name: "Sample creator",
  followers: null,
  brief: "Premium dessert brand launching in Romania. Target 18–34, fun and family-friendly.",
  score: 84,
  verdict: "Strong fit: food content is native to the channel and sponsor reads are short and isolated.",
  language: "ro",
  audience: [
    { label: "16–24", value: 0.46 },
    { label: "25–34", value: 0.34 },
    { label: "35+", value: 0.2 },
  ],
  style: ["comedy", "food & tasting", "high energy", "native sponsor reads"],
  flags: [
    { ok: true, text: "No alcohol or gambling sponsors in sampled videos" },
    { ok: true, text: "Sponsor disclosure present in every sampled ad" },
    { ok: false, text: "Occasional strong language: check brand guidelines" },
  ],
  reasons: [
    { text: "Products stay on screen for minutes: ideal for static plate recasts" },
    { text: "Spoken sponsor reads are short and isolated: easy to rewrite" },
    { text: "Audience overlaps the brief's 18–34 target" },
  ],
  pastSponsors: ["Lidl Deluxe"],
  videos: [],
  recast: [],
  rate: null,
};

const SAMPLE_TERMS: Terms = {
  fee: 3000,
  currency: "EUR",
  deliverables: ["1 YouTube integration (60–90s)", "1 TikTok / Reel cut-down"],
  usageMonths: 6,
  recastReuse: true,
  royaltyPct: 10,
  exclusivityDays: 30,
};

/** Shown only when the backend is unreachable; the UI labels it "sample". */
export const SAMPLE_DEAL: Deal = {
  id: "sample",
  createdAt: "2026-12-12T09:00:00Z",
  scanId: null,
  creator: "Sample creator",
  brand: "AURUM",
  brief: "Premium dessert brand launching in Romania. Target 18–34, fun and family-friendly.",
  limits: {
    currency: "EUR",
    targetFee: 3000,
    maxFee: 4500,
    deliverables: SAMPLE_TERMS.deliverables,
    usageMonths: 6,
    recastReuse: true,
    maxRoyaltyPct: 15,
  },
  status: "agreed",
  terms: { ...SAMPLE_TERMS, fee: 3800, royaltyPct: 12 },
  messages: [
    {
      id: "m1",
      from: "agent",
      subject: "AURUM × you: a dessert launch that fits your desk",
      text: "Hi! We're launching AURUM, a premium dessert range, in Romania and your tasting videos are exactly the tone we want.\n\nWe'd love one integration plus a short cut-down, €3,000. We'd also like Recast reuse rights: if we re-sponsor the video later, you earn a 10% royalty on every reuse, with your approval on each version.",
      terms: SAMPLE_TERMS,
      note: "Open at target. Lead with the royalty: passive income makes the reuse clause attractive.",
      at: "2026-12-12T09:00:00Z",
    },
    {
      id: "m2",
      from: "creator",
      text: "Thanks! Rate for an integration + cut-down is €5,000. Reuse rights are interesting, but 10% feels low if the video keeps earning for you.",
      simulated: true,
      at: "2026-12-12T09:02:00Z",
    },
    {
      id: "m3",
      from: "agent",
      subject: "Re: AURUM × you",
      text: "Fair point on the reuse. We can do €3,800 and raise the royalty to 12%, and you approve every recast before it goes out. That keeps the upfront fee in our budget while the long tail pays you.",
      terms: { ...SAMPLE_TERMS, fee: 3800, royaltyPct: 12 },
      note: "€5,000 is above the €4,500 cap. Trade royalty for fee: royalty costs nothing unless the reuse works.",
      at: "2026-12-12T09:03:00Z",
    },
    {
      id: "m4",
      from: "creator",
      text: "Deal at €3,800 + 12%, as long as I approve each version.",
      simulated: true,
      at: "2026-12-12T09:05:00Z",
    },
  ],
  license: {
    creator: "Sample creator",
    brand: "AURUM",
    terms: { ...SAMPLE_TERMS, fee: 3800, royaltyPct: 12 },
    approvals: ["creator approves every recast before release", "exports labeled AI-edited"],
    signedAt: "2026-12-12T09:05:00Z",
  },
};
