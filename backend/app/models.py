"""Pydantic mirror of docs/CONTRACT.md §1 (validation of what we persist / return)."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

Lane = Literal["speech", "screen", "product", "logo", "text", "cta"]
Difficulty = Literal["easy", "ok", "risky"]
Method = Literal["static", "planar", "text", "voice", "lipsync", "ai-video"]


class Box(BaseModel):
    label: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(ge=0, le=1)
    h: float = Field(ge=0, le=1)


class TrackKey(BaseModel):
    t: float
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(ge=0, le=1)
    h: float = Field(ge=0, le=1)


class Moment(BaseModel):
    id: str
    lane: Lane
    start: float
    end: float
    title: str
    detail: str
    methods: list[Method]
    difficulty: Difficulty
    confidence: float = Field(ge=0, le=1)
    boxes: Optional[list[Box]] = None
    links: Optional[list[str]] = None
    track: Optional[list[TrackKey]] = None


class TranscriptLine(BaseModel):
    start: float
    end: float
    text: str


class Pitch(BaseModel):
    format: str
    sponsor: str
    product: str
    claim: str
    cta: str
    audience: str
    language: str
    note: Optional[str] = None


class PlanAsset(BaseModel):
    kind: Literal["attach", "generate"]
    label: str
    assetId: Optional[str] = None


class PlanItem(BaseModel):
    id: str
    momentId: str
    change: str
    original: Optional[str] = None
    newLine: Optional[str] = None
    asset: Optional[PlanAsset] = None
    methods: list[Method]
    difficulty: Difficulty
    enabled: bool


class ChatMessage(BaseModel):
    id: str
    role: Literal["director", "user"]
    text: str
    at: str
    log: Optional[list[str]] = None
    simulated: Optional[bool] = None


def clean(d: dict) -> dict:
    """Drop None-valued optional keys (TS optional fields)."""
    return {k: v for k, v in d.items() if v is not None}
