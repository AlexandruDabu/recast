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
