"""Pydantic models: the request (DiscoverQuery, CONTRACT §6) and the two Claude structured outputs."""
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Platform = Literal["youtube", "tiktok", "instagram"]


class DiscoverQuery(BaseModel):
    product: str = Field(min_length=2, max_length=2000)
    creatorBrief: str = Field(default="", max_length=3000)   # WHO we want: style, tone, formats, promo experience
    creatorStyles: list[str] = Field(default_factory=list)   # UI tags: "funny / sketches", "UGC-style", ...
    audience: str = ""
    ageRange: list[int] | None = None
    country: str = "RO"
    languages: list[str] = Field(default_factory=lambda: ["ro"])
    platforms: list[Platform] = Field(default_factory=lambda: ["tiktok", "instagram"])
    followers: list[float | None] | None = None
    avgViews: list[float | None] | None = None
    avgLikes: list[float | None] | None = None
    minEngagement: float | None = None
    activeDays: int | None = None
    formats: list[Literal["long", "short"]] | None = None
    exclude: list[str] = Field(default_factory=list)
    seeds: list[str] = Field(default_factory=list)
    sponsorFriendly: bool = False
    limit: int = 20
    reuseFrom: str | None = None  # re-score the accounts an earlier search fetched (24h cache) instead of searching

    @field_validator("followers", "avgViews", "avgLikes")
    @classmethod
    def _range(cls, v):
        if v is None:
            return None
        v = list(v) + [None, None]
        return [v[0], v[1]]

    @field_validator("limit")
    @classmethod
    def _limit(cls, v):
        return max(1, min(int(v or 20), 50))

    @field_validator("country")
    @classmethod
    def _country(cls, v):
        return (v or "").upper()[:2]

    @field_validator("platforms")
    @classmethod
    def _plats(cls, v):
        return list(dict.fromkeys(v)) or ["tiktok", "instagram"]


class KnownCreator(BaseModel):
    platform: Literal["youtube", "tiktok", "instagram"]
    handle: str = Field(description="exact handle without @")


class SearchPlan(BaseModel):
    youtube: list[str] = Field(description="10-14 YouTube search queries in the target language(s), as creators title videos")
    tiktokQueries: list[str] = Field(description="3-4 TikTok video search phrases in the target language")
    tiktokHashtags: list[str] = Field(description="3-4 TikTok hashtags (no #) used by creators in that country/language")
    instagramHashtags: list[str] = Field(description="4-6 Instagram hashtags (no #) used by creators in that country/language")
    niche: list[str] = Field(description="10-20 niche keywords (target language + English) that signal relevant content")
    excludeKeywords: list[str] = Field(description="unambiguous words/brand names signalling the excluded topics")
    competitors: list[str] = Field(description="competitor brand names in this market and category")
    knownCreators: list[KnownCreator] = Field(description="up to 12 well-known creators in this country+niche whose exact handle you are sure of")


class Judgement(BaseModel):
    id: str
    productFit: int = Field(description="0-100: product/niche relevance + audience match + brand safety for the PRODUCT")
    styleFit: int = Field(description="0-100: how well the creator's content style matches the CREATOR BRIEF and styles")
    why: str = Field(description="one line, max ~18 words")
    reasons: list[str] = Field(description="2-4 short reasons; the FIRST cites style evidence with counts from the shown posts")
    risks: list[str] = Field(description="0-3 risks: brand safety, excluded topics, competitor sponsors, audience or style mismatch")
    tags: list[str] = Field(description="3-6 short content/tone tags")
    audienceEst: str = Field(description="ESTIMATED audience from the content, e.g. 'RO, 18-30, mixed gender (est.)'")
    language: str = Field(description="ISO-639-1 code of the content language, '' if unclear")
    sponsors: list[str] = Field(description="brands visibly promoted in the shown posts, written exactly as in the text")


class RankBatch(BaseModel):
    items: list[Judgement]
