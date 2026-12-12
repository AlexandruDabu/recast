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
  /** likely market rate: what the creator will probably ask per integration */
  rate?: MoneyRange | null;
  /** what the views are worth to the brand at a CPM (settled views only) */
  value?: MoneyRange | null;
  rateInputs?: {
    followers: number | null;
    medianViews: number | null;
    typicalViews?: number | null;
    settledPosts: number;
    tier: string;
    sponsoredPosts?: number;
    viewsFrom?: string;
    viewsBasis?: ViewsBasis | null;
  } | null;
};

/** how "typical views" was computed: pinned and <7-day posts dropped, then a 10% trimmed mean (n ≥ 10) or the median */
export type ViewsBasis = {
  n: number;
  excludedPinned: number;
  excludedFresh: number;
  trimmed: number;
  method: "trimmed_mean" | "median" | string;
  median: number | null;
  unsettled?: boolean;
};

export function viewsBasisText(b?: ViewsBasis | null): string {
  if (!b) return "average of recent posts";
  const how = b.method === "trimmed_mean" ? `trimmed mean (top & bottom 10% cut) of ${b.n} posts` : `median of ${b.n} posts`;
  const out = [b.excludedPinned && `${b.excludedPinned} pinned`, b.excludedFresh && `${b.excludedFresh} under 7 days`].filter(Boolean).join(", ");
  return `${how}${out ? `; excluded ${out}` : ""}${b.median != null ? `; median ${Intl.NumberFormat("en", { notation: "compact" }).format(b.median)}` : ""}${b.unsettled ? "; posts still fresh" : ""}`;
}

export type MoneyRange = { low: number; high: number; currency: string; basis: string };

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
  // campaigns (§7)
  campaignId?: string;
  stage?: DealStage;
  handle?: string;
  platform?: Platform;
  videos?: number;
  demographics?: Demographics | null;
  valuation?: Valuation | null;
  internal?: InternalNote[];
};

// ───────────────────────── campaigns (CONTRACT §7)

export type CampaignApproach = "discovery" | "direct";
export type DealStage = "outreach" | "awaiting_data" | "valuing" | "offer" | "negotiating" | "agreed" | "declined" | "stalled";

export type Demographics = {
  source: "creator" | "estimate";
  ageRanges?: { range: string; pct: number }[];
  gender?: { female: number; male: number; other?: number };
  topCountries?: { code: string; pct: number }[];
  topCities?: { name: string; pct: number }[];
  avgViews?: number | null;
  avgReach?: number | null;
  notes?: string;
};

export type Valuation = {
  audienceMatch: number;
  expectedViews: number | null;
  fairFee: number;
  openingOffer: number;
  walkAway: number;
  rationale: string[];
};

export type InternalNote = { at: string; kind: "valuation" | "approval" | "budget" | "strategy"; text: string };

export type Campaign = {
  id: string;
  name: string;
  brand: string;
  product: string;
  audience: string;
  approach: CampaignApproach;
  currency: "EUR" | "USD" | "RON";
  budget: number;
  creatorsTarget: number;
  videosPerCreator: number;
  feeRange: [number, number];
  usage: string;
  maxRoyaltyPct?: number;
  allowRecast?: boolean;
  senderName: string;
  language?: string;
  status: "draft" | "running" | "paused" | "done";
  createdAt: string;
  updatedAt: string;
  dealIds: string[];
  spend: {
    agreed: number;
    inNegotiation: number;
    remaining: number;
    agreedCreators: number;
    agreedVideos: number;
    costPerVideo: number | null;
    projectedViews: number | null;
    cpm: number | null;
  };
  log: { at: string; change: string }[];
};

export type CampaignInput = Omit<Campaign, "id" | "createdAt" | "updatedAt" | "dealIds" | "spend" | "log">;

export const STAGES: Record<DealStage, { label: string; tone: string }> = {
  outreach: { label: "outreach sent", tone: "text-muted-foreground border-border" },
  awaiting_data: { label: "waiting for data", tone: "text-cyan border-cyan/40" },
  valuing: { label: "valuing", tone: "text-cyan border-cyan/40" },
  offer: { label: "offer sent", tone: "text-primary border-primary/40" },
  negotiating: { label: "negotiating", tone: "text-amber border-amber/40" },
  agreed: { label: "agreed", tone: "text-primary border-primary/60 bg-primary/10" },
  declined: { label: "declined", tone: "text-ember border-ember/40" },
  stalled: { label: "stalled", tone: "text-muted-foreground border-border" },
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

// ───────────────────────── Discover (CONTRACT §6)

export type Platform = "youtube" | "tiktok" | "instagram";
export type Range = [number | null, number | null];

export type DiscoverQuery = {
  /** what you sell and what it does (price, goal of the campaign) */
  product: string;
  /** the creators you want: content style, tone, formats, paid-promo experience, things to avoid */
  creatorBrief?: string;
  /** quick style tags from the chips (also folded into the brief by the backend) */
  creatorStyles?: string[];
  /** re-rank the accounts of an earlier search with this brief (no new scraping) */
  reuseFrom?: string;
  audience: string;
  ageRange?: [number, number];
  country: string;
  languages: string[];
  platforms: Platform[];
  followers?: Range;
  avgViews?: Range;
  avgLikes?: Range;
  minEngagement?: number;
  activeDays?: number;
  formats?: ("long" | "short")[];
  exclude?: string[];
  seeds?: string[];
  sponsorFriendly?: boolean;
  limit?: number;
};

export type CreatorHit = {
  id: string;
  platform: Platform;
  handle: string;
  name: string;
  url: string;
  avatar?: string | null;
  country?: string | null;
  language?: string | null;
  followers: number | null;
  avgViews: number | null;
  avgLikes: number | null;
  avgComments?: number | null;
  /** avgViews is the typical value: see ViewsBasis */
  viewsBasis?: ViewsBasis | null;
  engagement: number | null;
  /** "views" = likes ÷ views (TikTok, YouTube); "followers" = likes ÷ followers (Instagram hides views) */
  engagementBasis?: "views" | "followers";
  postsPer30d: number | null;
  lastPostAt: string | null;
  sampled: number;
  metricsSource: "youtube-api" | "yt-dlp" | "apify" | "none";
  verified: boolean;
  fit: number;
  /** 0–100: how well their content style matches the creator brief */
  styleFit?: number | null;
  productFit?: number | null;
  fitParts?: { style: number; product: number; promoBonus: number } | null;
  /** recent posts that look like paid promos (#ad, #publicitate, paid-partnership, tagged brands) */
  promoPosts?: number | null;
  pastBrands?: string[];
  why: string;
  reasons: string[];
  risks: string[];
  tags: string[];
  audienceEst?: string | null;
  pastSponsors: string[];
  recastable: boolean;
  recent: { title: string; url: string; thumb?: string | null; views?: number | null; likes?: number | null; postedAt?: string | null }[];
};

export type DiscoverResult = {
  id: string;
  createdAt: string;
  query: DiscoverQuery;
  status: "running" | "done" | "error";
  searchQueries: string[];
  funnel: { searched: number; candidates: number; enriched: number; matched: number };
  creators: CreatorHit[];
  rejected: { handle: string; platform: Platform; reason: string }[];
  warnings?: string[];
  reusedFrom?: string | null;
};

export const CREATOR_STYLES = [
  "UGC-style",
  "already does paid promos",
  "funny / sketches",
  "stand-up comedians",
  "talking head",
  "reviews & taste tests",
  "tutorials / how-to",
  "aesthetic / ASMR",
  "family-friendly",
  "faith-based",
] as const;

/** cachedId: a finished search for this brief, opened instantly when the sample is clicked */
export type DiscoverPreset = { key: string; kind: string; label: string; cachedId?: string; query: DiscoverQuery };

const base: Omit<DiscoverQuery, "product" | "audience"> = {
  country: "RO",
  languages: ["ro"],
  platforms: ["tiktok", "instagram"],
  followers: [20_000, 5_000_000],
  activeDays: 60,
  formats: ["long", "short"],
  exclude: ["alcohol", "gambling"],
  seeds: [],
  sponsorFriendly: true,
  limit: 20,
};

export const DISCOVER_PRESETS: DiscoverPreset[] = [
  {
    key: "aurum",
    kind: "food",
    label: "AURUM desserts",
    cachedId: "d9e995d6e60",
    query: {
      ...base,
      product: "AURUM: premium dessert brand launching in Romania. Desserts for sharing: mousse, panna cotta, macarons, cheesecake. Goal: awareness and first purchase in supermarkets.",
      creatorBrief:
        "Food creators who taste and review desserts on camera, home bakers and recipe makers, and family-friendly comedy creators who eat on camera. Ideally they already do paid collabs that feel natural (taste tests, honest-review format). No pranks or shock content.",
      creatorStyles: ["reviews & taste tests", "already does paid promos", "family-friendly"],
      audience: "18–34, fun and family-friendly, into food, lifestyle and comedy",
      ageRange: [18, 34],
    },
  },
  {
    key: "biblechat",
    kind: "mobile app",
    label: "BibleChat",
    cachedId: "d14f97db329",
    query: {
      ...base,
      product: "BibleChat: AI Bible study app for iOS and Android. Ask questions about scripture, get daily verses, devotionals and guided prayer. Freemium with a subscription. Goal: app installs.",
      creatorBrief:
        "Christian faith creators: daily devotionals, worship, Bible journaling, faith and family life, wholesome Christian comedy. Talking-head or UGC-style app walkthroughs (\"I asked an AI about…\"). Warm, sincere tone; ideally they have promoted an app before.",
      creatorStyles: ["faith-based", "talking head", "UGC-style", "already does paid promos"],
      audience: "18–45, Christian, faith and family, US",
      ageRange: [18, 45],
      country: "US",
      languages: ["en"],
      followers: [10_000, 2_000_000],
      exclude: ["alcohol", "gambling", "politics"],
    },
  },
  {
    key: "blankets",
    kind: "home goods",
    label: "Hygge & Co. blankets",
    cachedId: "d2a3b915ca5",
    query: {
      ...base,
      product: "Hygge & Co.: chunky-knit and weighted blankets, handmade in Romania, 290–590 lei. Winter launch, sold online. Goal: sales through a personal discount code.",
      creatorBrief:
        "Cozy home and lifestyle creators: home decor, cozy night in, morning and evening routines, unboxings and ASMR, moms and couples at home. Natural UGC-style product demos with warm, aesthetic visuals. They should have run discount-code promos before.",
      creatorStyles: ["UGC-style", "aesthetic / ASMR", "already does paid promos"],
      audience: "22–40, mostly women, home and lifestyle",
      ageRange: [22, 40],
      followers: [5_000, 1_000_000],
    },
  },
  {
    key: "moneta",
    kind: "fintech app",
    label: "Moneta budgeting",
    cachedId: "d75c890cac0",
    query: {
      ...base,
      product: "Moneta: budgeting app that splits your salary into spending pots and roasts you when you overspend. Free, made in Romania. Launch campaign, goal: installs.",
      creatorBrief:
        "Comedy creators: stand-up comedians, sketch and skit creators, relatable jokes about salary day, rent and adulting. They must be genuinely funny and comfortable doing an ad inside a sketch. No finance gurus, no crypto, no get-rich content.",
      creatorStyles: ["stand-up comedians", "funny / sketches"],
      audience: "20–30, students and people in their first jobs",
      ageRange: [20, 30],
      exclude: ["alcohol", "gambling", "crypto"],
    },
  },
  {
    key: "pulse",
    kind: "snack",
    label: "Pulse protein bars",
    cachedId: "da86f387228",
    query: {
      ...base,
      product: "Pulse: high-protein bars with real ingredients and no added sugar, in 4 flavours, sold in gyms and online. Goal: trial with a free-sample code.",
      creatorBrief:
        "Fitness creators: gym routines, what I eat in a day, running and calisthenics, real transformation stories. UGC-style taste tests and honest reviews. Avoid extreme dieting, steroids or supplement-scam vibes.",
      creatorStyles: ["reviews & taste tests", "UGC-style", "talking head"],
      audience: "18–35, gym-goers and runners",
      ageRange: [18, 35],
      followers: [10_000, 2_000_000],
    },
  },
];

export const DEMO_DISCOVER_QUERY: DiscoverQuery = DISCOVER_PRESETS[0].query;

const sampleHit = (i: number, p: Partial<CreatorHit>): CreatorHit => ({
  id: `sample:${i}`,
  platform: "youtube",
  handle: `@sample.creator${i}`,
  name: `Sample creator ${i}`,
  url: "#",
  avatar: null,
  country: "RO",
  language: "ro",
  followers: null,
  avgViews: null,
  avgLikes: null,
  engagement: null,
  postsPer30d: null,
  lastPostAt: null,
  sampled: 0,
  metricsSource: "none",
  verified: false,
  fit: 70,
  why: "",
  reasons: [],
  risks: [],
  tags: [],
  audienceEst: null,
  pastSponsors: [],
  recastable: false,
  recent: [],
  ...p,
});

/** Shown only when the backend is unreachable. Fictional accounts, labeled "sample" in the UI. */
export const SAMPLE_DISCOVER: DiscoverResult = {
  id: "sample",
  createdAt: "2026-12-12T09:00:00Z",
  query: DEMO_DISCOVER_QUERY,
  status: "done",
  searchQueries: ["gustăm deserturi", "recenzie dulciuri", "vlog mâncare românia", "challenge mâncare"],
  funnel: { searched: 160, candidates: 94, enriched: 41, matched: 3 },
  creators: [
    sampleHit(1, {
      followers: 1_200_000,
      avgViews: 410_000,
      avgLikes: 24_000,
      engagement: 5.9,
      postsPer30d: 6,
      lastPostAt: "2026-12-08",
      sampled: 12,
      metricsSource: "yt-dlp",
      verified: true,
      fit: 91,
      why: "Tasting videos with products on the desk for the whole video, sponsor reads already native.",
      reasons: ["Food content is a recurring format", "Audience skews 18–30 from comments and topics"],
      risks: ["Occasional strong language"],
      tags: ["food", "comedy", "tasting"],
      audienceEst: "mostly 18–30, RO (estimate from content)",
      pastSponsors: ["a supermarket chain"],
      recastable: true,
    }),
    sampleHit(2, {
      platform: "tiktok",
      followers: 640_000,
      avgViews: 220_000,
      avgLikes: 18_500,
      engagement: 8.4,
      postsPer30d: 22,
      lastPostAt: "2026-12-11",
      sampled: 12,
      metricsSource: "apify",
      verified: true,
      fit: 84,
      why: "Short recipe and dessert reviews, very high engagement.",
      tags: ["recipes", "shorts", "desserts"],
      recastable: false,
    }),
    sampleHit(3, {
      fit: 72,
      why: "Family lifestyle vlogs, but stats could not be fetched.",
      tags: ["family", "lifestyle"],
    }),
  ],
  rejected: [{ handle: "@sample.creator9", platform: "youtube", reason: "last post 140 days ago" }],
};

export const FOLLOWER_TIERS: { key: string; label: string; range: [number, number | null] }[] = [
  { key: "nano", label: "nano 1k–10k", range: [1_000, 10_000] },
  { key: "micro", label: "micro 10k–100k", range: [10_000, 100_000] },
  { key: "mid", label: "mid 100k–500k", range: [100_000, 500_000] },
  { key: "macro", label: "macro 500k–1M", range: [500_000, 1_000_000] },
  { key: "mega", label: "mega 1M+", range: [1_000_000, null] },
];

// ───────────────────────── sample campaign (offline fallback, clearly labelled "sample")

const T0 = "2026-12-12T09:00:00Z";
export const SAMPLE_CAMPAIGN: Campaign = {
  id: "sample",
  name: "AURUM launch · RO food creators",
  brand: "AURUM",
  product: "Premium desserts for sharing: mousse, panna cotta, macarons, cheesecake. Launching in Romanian supermarkets.",
  audience: "18–34 in Romania, mostly urban, into food and lifestyle",
  approach: "discovery",
  currency: "EUR",
  budget: 10_000,
  creatorsTarget: 5,
  videosPerCreator: 2,
  feeRange: [800, 3000],
  usage: "organic + 30 days paid usage",
  maxRoyaltyPct: 10,
  allowRecast: true,
  senderName: "Ana",
  status: "running",
  createdAt: T0,
  updatedAt: T0,
  dealIds: ["sd1", "sd2", "sd3"],
  spend: { agreed: 2350, inNegotiation: 2100, remaining: 5550, agreedCreators: 1, agreedVideos: 2, costPerVideo: 1175, projectedViews: 410_000, cpm: 5.7 },
  log: [{ at: T0, change: "campaign created · €10,000 · 5 creators × 2 videos · €800–€3,000 per creator" }],
};

const sTerms = (fee: number): Terms => ({ fee, currency: "EUR", deliverables: ["2 TikTok videos (30–60s)"], usageMonths: 1, recastReuse: true, royaltyPct: 8, exclusivityDays: 0 });
const sDeal = (id: string, creator: string, stage: DealStage, fee: number, extra: Partial<Deal>): Deal => ({
  id, createdAt: T0, creator, handle: creator, platform: "tiktok", brand: "AURUM", brief: SAMPLE_CAMPAIGN.product,
  limits: { currency: "EUR", targetFee: 2000, maxFee: 3000, deliverables: ["2 TikTok videos (30–60s)"], usageMonths: 1, recastReuse: true, maxRoyaltyPct: 10 },
  status: stage === "agreed" ? "agreed" : stage === "declined" ? "walked" : "open", terms: sTerms(fee), messages: [], campaignId: "sample", stage, videos: 2, internal: [], ...extra,
});
export const SAMPLE_CAMPAIGN_DEALS: Deal[] = [
  sDeal("sd1", "Sample creator A", "agreed", 2350, {
    demographics: { source: "creator", ageRanges: [{ range: "18-24", pct: 38 }, { range: "25-34", pct: 41 }, { range: "35-44", pct: 14 }], gender: { female: 64, male: 36 }, topCountries: [{ code: "RO", pct: 88 }], topCities: [{ name: "București", pct: 31 }, { name: "Cluj-Napoca", pct: 9 }], avgViews: 210_000 },
    valuation: { audienceMatch: 86, expectedViews: 205_000, fairFee: 2400, openingOffer: 1900, walkAway: 2700, rationale: ["79% of the audience is 18–34, 88% in Romania", "~205k views per video at our audience match", "€5.7 CPM, under the €7 campaign target"] },
    internal: [
      { at: T0, kind: "valuation", text: "86% audience match, ~205k expected views per video → fair €2,400, opening €1,900, walk-away €2,700." },
      { at: T0, kind: "approval", text: "Creator asked €2,800. Asked for +€450 headroom → approved up to €2,350 for this one (budget room after reserve: €7,650)." },
    ],
    messages: [
      { id: "m1", from: "agent", at: T0, subject: "AURUM × you: desserts worth sharing", text: "Salut! Sunt Ana, mă ocup de parteneriate la AURUM. Am văzut clipul cu tortul de ciocolată de săptămâna trecută și chiar ne-a convins: exact tonul ăsta îl căutam.\n\nLansăm în ianuarie o gamă de deserturi premium pentru împărțit și ne-ar plăcea să facem ceva împreună. Ca să-ți putem face o propunere care chiar are sens pentru tine, ne poți trimite un screenshot cu audiența ta (vârstă, gen, orașe)?\n\nMersi mult!\nAna" },
      { id: "m2", from: "creator", at: T0, simulated: true, text: "Hey Ana! Sună bine. Îți las aici: 38% 18-24, 41% 25-34, 64% femei, 88% România, mai ales București și Cluj. Media pe clip e cam 210k." },
      { id: "m3", from: "agent", at: T0, terms: sTerms(1900), text: "Super, mersi! Audiența ta e practic fix publicul nostru: aproape 80% între 18 și 34 de ani, majoritatea din orașe mari.\n\nPropunerea noastră: 2 clipuri TikTok, 1.900 €, plus 30 de zile în care putem promova clipurile. Cum ți se pare?" },
      { id: "m4", from: "creator", at: T0, simulated: true, text: "Mersi! Pentru 2 clipuri de obicei cer 2.800 €, mai ales cu drept de promovare." },
      { id: "m5", from: "agent", at: T0, terms: sTerms(2350), text: "Înțeleg perfect. Am vorbit cu echipa și am reușit să mai obțin puțin spațiu pentru colaborarea asta: putem merge până la 2.350 € pentru cele 2 clipuri, cu cele 30 de zile incluse. Sincer, e maximul pe care îl putem face în runda asta." },
      { id: "m6", from: "creator", at: T0, simulated: true, text: "Ok, deal. Trimite-mi detaliile 🙌" },
    ],
  }),
  sDeal("sd2", "Sample creator B", "negotiating", 2100, {
    valuation: { audienceMatch: 71, expectedViews: 150_000, fairFee: 2100, openingOffer: 1700, walkAway: 2400, rationale: ["55% of the audience is 18–34", "strong engagement but 30% outside Romania"] },
    internal: [{ at: T0, kind: "valuation", text: "71% audience match (30% of viewers outside RO) → fair €2,100, walk-away €2,400." }],
    messages: [{ id: "n1", from: "agent", at: T0, text: "Salut! Sunt Ana de la AURUM…" }],
  }),
  sDeal("sd3", "Sample creator C", "awaiting_data", 0, { messages: [{ id: "o1", from: "agent", at: T0, text: "Salut! Sunt Ana de la AURUM…" }] }),
];
