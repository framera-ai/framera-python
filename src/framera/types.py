"""Typed shapes of what the Framera API sends back (plain dicts at runtime).

Keys are exactly the API's JSON keys (camelCase), so ``job["price"]["amount"]`` and
``job["createdAt"]`` read as they do in the API reference.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, TypedDict, Union

__all__ = [
    "Product",
    "JobType",
    "JobStatus",
    "ToolOperation",
    "AudioOperation",
    "Operation",
    "EventType",
    "PermissionDeniedReason",
    "Price",
    "Output",
    "JobError",
    "Job",
    "ListPage",
    "ModelPricing",
    "Model",
    "ModelList",
    "Quote",
    "LegacyQuote",
    "AutoRecharge",
    "Balance",
    "Upload",
    "WebhookEndpoint",
    "DeletedObject",
    "Event",
    "DescribedImage",
    "NamedVoice",
    "ReferenceImage",
    "ReferenceVoice",
    "VideoReferences",
    "UgcProduct",
]

Product = Literal["video", "avatar", "ugc", "image", "tool", "audio", "swap"]
JobType = Product
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
ToolOperation = Literal["upscale", "remove-background", "inpaint"]
AudioOperation = Literal["speech", "voice-change", "translate"]
Operation = Literal["upscale", "remove-background", "inpaint", "speech", "voice-change", "translate"]
# "job.succeeded" | "job.failed" | "job.cancelled" | "balance.low" | "balance.topped_up"
# | "balance.recharge_failed" | "webhook.test"; endpoints also take "*".
EventType = str
PermissionDeniedReason = Literal["key_monthly_limit", "monthly_limit", "key_permission", "ip_not_allowed"]
TERMINAL_STATUSES = ("succeeded", "failed", "cancelled")


class Price(TypedDict):
    amount: float
    currency: str


class Output(TypedDict):
    type: Literal["video", "image", "audio"]
    #: A signed link valid for an hour. Fetch the job again for a fresh one.
    url: Optional[str]
    #: When ``url`` stops working.
    expiresAt: Optional[str]


class JobError(TypedDict):
    code: str
    message: str


class _JobBase(TypedDict):
    id: str
    object: str
    type: JobType
    status: JobStatus
    model: str
    price: Price
    outputs: List[Output]
    error: Optional[JobError]
    metadata: Dict[str, str]
    createdAt: str
    completedAt: Optional[str]


class Job(_JobBase, total=False):
    """Every product returns this, with the settings you sent echoed on it.

    Job ids are UUIDs.
    """

    operation: Operation
    prompt: str
    durationSeconds: float
    resolution: str
    aspectRatio: str
    width: int
    height: int
    script: str
    transcript: str
    translation: str
    sourceLanguage: str


class ListPage(TypedDict):
    object: str
    data: List[Any]
    hasMore: bool


class ModelPricing(TypedDict, total=False):
    """A model's ``pricing``; which keys it has depends on the product (see the README)."""

    currency: str
    unit: str
    perSecond: Dict[str, float]
    billedPer: str
    examples: List[Dict[str, Any]]
    minBilledSeconds: int
    musicAddOn: float
    #: Images: by size. Background removal: one number.
    perImage: Union[Dict[str, float], float]
    byOutputMegapixels: List[Dict[str, float]]
    perMegapixel: float
    per1000Characters: float
    perMinute: float


class _ModelBase(TypedDict):
    id: str
    object: str
    type: Product
    name: str
    pricing: ModelPricing


class Model(_ModelBase, total=False):
    paused: bool
    operation: AudioOperation
    modes: List[str]
    resolutions: List[str]
    aspectRatios: List[str]
    durations: List[int]
    maxDurationSeconds: int
    minDurationSeconds: int
    endImageMaxSeconds: int
    minBilledSeconds: int
    sound: bool
    music: bool
    references: Dict[str, int]
    sizes: List[str]
    maxCount: int
    maxReferences: int
    factors: List[int]
    maxCharacters: int
    emotions: List[str]
    voices: List[Dict[str, str]]
    languages: List[Dict[str, str]]


class ModelList(TypedDict):
    """``GET /v1/models``: every product's models, grouped by product."""

    object: str
    video: List[Model]
    avatar: List[Model]
    ugc: List[Model]
    image: List[Model]
    tool: List[Model]
    audio: List[Model]
    swap: List[Model]


class _QuoteBase(TypedDict):
    object: str
    product: Product
    model: str
    price: Price


class Quote(_QuoteBase, total=False):
    operation: Operation


class LegacyQuote(TypedDict, total=False):
    """The older ``/v1/quotes/video`` and ``/v1/quotes/image`` answers."""

    object: str
    type: str
    product: str
    model: str
    price: Price
    credits: int


class AutoRecharge(TypedDict):
    enabled: bool
    threshold: float
    amount: float


class Balance(TypedDict):
    object: str
    available: float
    held: float
    currency: str
    autoRecharge: AutoRecharge


class Upload(TypedDict):
    id: str
    object: str
    #: PUT the bytes here with exactly ``contentType`` and ``size`` (Content-Length).
    uploadUrl: str
    expiresAt: str
    contentType: str
    size: int


class _WebhookEndpointBase(TypedDict):
    id: str
    object: str
    url: str
    events: List[EventType]
    description: Optional[str]
    disabled: bool
    createdAt: str


class WebhookEndpoint(_WebhookEndpointBase, total=False):
    #: Only in the answer to ``create`` and ``roll_secret``.
    secret: str


class DeletedObject(TypedDict):
    id: str
    object: str
    deleted: bool


class Event(TypedDict):
    id: str
    object: str
    type: EventType
    createdAt: str
    data: Any


class _DescribedImage(TypedDict, total=False):
    kind: Literal["person", "object", "place"]
    name: str


class DescribedImage(_DescribedImage):
    image: str


class _NamedVoice(TypedDict, total=False):
    name: str


class NamedVoice(_NamedVoice):
    audio: str


ReferenceImage = Union[str, DescribedImage]
ReferenceVoice = Union[str, NamedVoice]


class VideoReferences(TypedDict, total=False):
    """For films from text only: up to 4 images, 3 clips and 3 voices."""

    images: List[ReferenceImage]
    clips: List[str]
    voices: List[ReferenceVoice]


class _UgcProductBase(TypedDict):
    name: str
    #: One to four product pictures.
    images: List[str]


class UgcProduct(_UgcProductBase, total=False):
    description: str
