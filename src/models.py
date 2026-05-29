from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator


class CampaignObjective(str, Enum):
    awareness = "awareness"
    traffic = "traffic"
    leads = "leads"
    sales = "sales"


class MetaGeoCity(BaseModel):
    key: str
    name: str
    country_code: str
    region: Optional[str] = None


class MetaTargetingItem(BaseModel):
    id: str
    name: str


class CampaignBrief(BaseModel):
    campaign_name: str = Field(..., min_length=3)
    objective: CampaignObjective
    start_date: date
    end_date: date
    total_budget: float = Field(..., gt=0)
    locations: List[str] = Field(..., min_length=1)
    target_country_codes: List[str] = Field(default_factory=list)
    target_cities: List[MetaGeoCity] = Field(default_factory=list)
    target_interests: List[MetaTargetingItem] = Field(default_factory=list)
    target_behaviors: List[MetaTargetingItem] = Field(default_factory=list)
    audience_description: str = Field(..., min_length=10)
    audience_age_min: int = Field(default=18, ge=18, le=65)
    audience_age_max: int = Field(default=65, ge=18, le=65)
    audience_genders: List[int] = Field(default_factory=list)
    hero_creative_prompt: str = Field(
        default="Product hero image sourced from PDP for Meta campaign.",
        min_length=10,
    )
    pdp_url: Optional[str] = None
    creative_instructions: Optional[str] = None
    brand_guidelines: Optional[str] = None

    @model_validator(mode="after")
    def validate_dates(self) -> "CampaignBrief":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if self.audience_age_min > self.audience_age_max:
            raise ValueError("audience_age_min cannot exceed audience_age_max")
        if self.audience_genders:
            invalid = [g for g in self.audience_genders if g not in (1, 2)]
            if invalid:
                raise ValueError("audience_genders must use Meta values 1 (male) or 2 (female)")
        return self


class CreativeStatus(str, Enum):
    draft = "draft"
    approved = "approved"
    rejected = "rejected"


class CampaignPlanStatus(str, Enum):
    draft = "draft"
    approved = "approved"
    rejected = "rejected"


class CreativeDraft(BaseModel):
    creative_id: str
    image_concept: str
    visual_style: str
    copy_primary_text: str
    headline: str
    call_to_action: str
    generation_prompt: str
    image_url: Optional[str] = None
    pdp_url: Optional[str] = None
    product_title: Optional[str] = None
    product_price: Optional[str] = None
    extracted_image_url: Optional[str] = None
    enhanced_image_url: Optional[str] = None
    creative_instructions: Optional[str] = None
    hero_ready: bool = False
    status: CreativeStatus = CreativeStatus.draft


class CampaignPlan(BaseModel):
    plan_id: str
    campaign_name: str
    objective: CampaignObjective
    ad_set_strategy: str
    daily_budget: float
    schedule_summary: str
    targeting_summary: str
    placements: List[str]
    optimization_goal: str
    status: CampaignPlanStatus = CampaignPlanStatus.draft


class MetaPublishProgress(BaseModel):
    """Tracks Meta objects created during a multi-step publish (supports resume)."""

    campaign_id: Optional[str] = None
    ad_set_id: Optional[str] = None
    ad_creative_id: Optional[str] = None
    ad_id: Optional[str] = None
    failed_step: Optional[str] = None

    @property
    def is_complete(self) -> bool:
        return bool(self.campaign_id and self.ad_set_id and self.ad_creative_id and self.ad_id)


class SessionState(BaseModel):
    session_id: str
    brief: CampaignBrief
    creative: Optional[CreativeDraft] = None
    plan: Optional[CampaignPlan] = None
    is_activated: bool = False
    meta_publish_progress: Optional[MetaPublishProgress] = None
    created_at: datetime
    updated_at: datetime


class StartSessionResponse(BaseModel):
    session_id: str
    creative: Optional[CreativeDraft] = None
    plan: Optional[CampaignPlan] = None


class ApprovalRequest(BaseModel):
    approved: bool
    feedback: Optional[str] = None


class ActivationResponse(BaseModel):
    success: bool
    external_campaign_id: Optional[str] = None
    ad_set_id: Optional[str] = None
    ad_id: Optional[str] = None
    ad_creative_id: Optional[str] = None
    integration_mode: str = "stub"
    message: str


class AgentMode(str, Enum):
    creative = "creative"
    planner = "planner"


class ChatPhase(str, Enum):
    selecting_agent = "selecting_agent"
    collecting_brief = "collecting_brief"
    awaiting_meta_selection = "awaiting_meta_selection"
    resolving_targeting = "resolving_targeting"
    awaiting_pdp_image_confirmation = "awaiting_pdp_image_confirmation"
    awaiting_hero_approval = "awaiting_hero_approval"
    awaiting_creative_approval = "awaiting_creative_approval"
    awaiting_plan_approval = "awaiting_plan_approval"
    ready_to_activate = "ready_to_activate"
    activated = "activated"
    completed = "completed"


class PdpPreview(BaseModel):
    pdp_url: str
    product_title: str
    product_price: str
    extracted_image_url: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: Optional[str] = None


class ChatResponse(BaseModel):
    session_id: str
    phase: ChatPhase
    reply: str
    agent_mode: Optional[AgentMode] = None
    context_reset: bool = False
    collected_fields: Optional[dict] = None
    pdp_preview: Optional[PdpPreview] = None
    creative: Optional[CreativeDraft] = None
    plan: Optional[CampaignPlan] = None
    activation: Optional[ActivationResponse] = None
    orchestrator_session_id: Optional[str] = None
    can_publish: bool = False
    meta_ready: bool = False
    requires_meta_selection: bool = False


class ChatStateResponse(BaseModel):
    session_id: str
    phase: ChatPhase
    agent_mode: Optional[AgentMode] = None
    pdp_preview: Optional[PdpPreview] = None
    creative: Optional[CreativeDraft] = None
    plan: Optional[CampaignPlan] = None
    orchestrator_session_id: Optional[str] = None
    can_publish: bool = False
    meta_ready: bool = False
    requires_meta_selection: bool = False
    is_activated: bool = False


class ChatPlanMetaRequest(BaseModel):
    ad_account_id: str
    page_id: str
    ad_account_name: Optional[str] = None
    page_name: Optional[str] = None


class MetaActivationResult(BaseModel):
    campaign_id: str
    ad_set_id: str
    ad_id: str
    ad_creative_id: str
    integration_mode: str


class MetaAdAccount(BaseModel):
    id: str
    name: str
    account_status: Optional[int] = None
    currency: Optional[str] = None


class MetaPage(BaseModel):
    id: str
    name: str


class MetaConnectionStatus(BaseModel):
    connected: bool
    meta_user_name: Optional[str] = None
    ad_account_id: Optional[str] = None
    ad_account_name: Optional[str] = None
    page_id: Optional[str] = None
    page_name: Optional[str] = None
    ready_for_activation: bool = False


class MetaLoginUrlResponse(BaseModel):
    url: str


class MetaOAuthSetupInfo(BaseModel):
    configured: bool
    app_id: str
    redirect_uri: str
    redirect_is_https: bool
    needs_https_tunnel: bool
    setup_hint: str


class MetaSelectAccountRequest(BaseModel):
    ad_account_id: str
    page_id: str
