from typing import List, Optional

from pydantic import BaseModel, Field

from core.admin.dto.admin_dto import OnboardingAnswer


class SupportSummary(BaseModel):
    total: int
    needsOutreach: int
    onboarding: int
    inactive: int
    noProducts: int
    lowCredits: int
    disabled: int
    active: int


class SupportUserRow(BaseModel):
    id: str
    company: str
    fullName: str
    email: str
    phone: str
    whatsappUrl: Optional[str] = None
    location: str = ""
    currency: str
    accountStatus: str
    enabled: bool
    onboardingCompleted: bool
    planName: str
    productCount: int
    orderCount: int
    customerCount: int
    creditsRemaining: float
    lastSeen: str
    lastSeenAt: str = ""
    signedUp: str
    signedUpAt: str = ""
    outreachReason: Optional[str] = None
    segments: List[str]
    priority: int
    senderIdStatus: str = ""
    noteCount: int = 0


class SupportQueueResponse(BaseModel):
    summary: SupportSummary
    users: List[SupportUserRow]


class SupportActivityItem(BaseModel):
    at: str
    kind: str
    label: str


class SupportNoteResponse(BaseModel):
    id: str
    authorName: str
    body: str
    created: str


class SupportNoteCreate(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)


class SupportUserDetail(SupportUserRow):
    onboardingAnswers: Optional[List[OnboardingAnswer]] = None
    activity: List[SupportActivityItem] = []
    notes: List[SupportNoteResponse] = []
