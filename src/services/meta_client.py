import json
import logging
import uuid
from datetime import date, datetime, time, timezone
from typing import Any, Dict, Optional

import httpx

from src.config import get_settings
from src.meta_credentials import MetaCredentials
from src.models import CampaignBrief, CampaignPlan, CreativeDraft, MetaActivationResult, MetaPublishProgress
from src.services.meta_targeting import build_meta_targeting_spec, validate_brief_for_meta

logger = logging.getLogger(__name__)

OBJECTIVE_TO_META = {
    "awareness": "OUTCOME_AWARENESS",
    "traffic": "OUTCOME_TRAFFIC",
    "leads": "OUTCOME_LEADS",
    "sales": "OUTCOME_SALES",
}

CTA_TO_META = {
    "Learn More": "LEARN_MORE",
    "Shop Now": "SHOP_NOW",
    "Sign Up": "SIGN_UP",
    "Contact Us": "CONTACT_US",
}


class MetaApiError(Exception):
    def __init__(self, message: str, details: Optional[dict] = None) -> None:
        super().__init__(message)
        self.details = details or {}


class MetaPartialActivationError(MetaApiError):
    """Raised when publish fails partway; includes IDs created before the failure."""

    def __init__(
        self,
        message: str,
        details: Optional[dict] = None,
        progress: Optional[MetaPublishProgress] = None,
        failed_step: str = "unknown",
    ) -> None:
        super().__init__(message, details)
        self.progress = progress or MetaPublishProgress()
        self.failed_step = failed_step


class MetaClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    def is_live_ready(self, credentials: Optional[MetaCredentials] = None) -> bool:
        if credentials:
            return bool(
                credentials.access_token
                and credentials.ad_account_id
                and credentials.page_id
            )
        return self.settings.meta_configured

    def credentials_from_env(self) -> Optional[MetaCredentials]:
        if not self.settings.meta_configured:
            return None
        return MetaCredentials(
            access_token=self.settings.meta_access_token or "",
            ad_account_id=(self.settings.meta_ad_account_id or "").replace("act_", ""),
            page_id=self.settings.meta_page_id or "",
        )

    def activate_campaign(
        self,
        brief: CampaignBrief,
        creative: CreativeDraft,
        plan: CampaignPlan,
        credentials: Optional[MetaCredentials] = None,
        resume: Optional[MetaPublishProgress] = None,
    ) -> MetaActivationResult:
        active_credentials = credentials or self.credentials_from_env()

        if not self.is_live_ready(active_credentials):
            stub_id = f"meta_{uuid.uuid4().hex[:12]}"
            return MetaActivationResult(
                campaign_id=stub_id,
                ad_set_id=f"adset_{uuid.uuid4().hex[:8]}",
                ad_id=f"ad_{uuid.uuid4().hex[:8]}",
                ad_creative_id=f"creative_{uuid.uuid4().hex[:8]}",
                integration_mode="stub",
            )

        assert active_credentials is not None
        progress = resume or MetaPublishProgress()
        if progress.campaign_id:
            progress = progress.model_copy(update={"failed_step": None})

        steps = [
            ("campaign", lambda: self._ensure_campaign(brief, plan, active_credentials, progress)),
            ("ad set", lambda: self._ensure_ad_set(brief, plan, active_credentials, progress)),
            ("ad creative", lambda: self._ensure_ad_creative(creative, plan, active_credentials, progress)),
            ("ad", lambda: self._ensure_ad(plan, active_credentials, progress)),
        ]

        for step_name, step_fn in steps:
            try:
                step_fn()
            except MetaApiError as exc:
                progress.failed_step = step_name
                raise MetaPartialActivationError(
                    str(exc),
                    details=exc.details,
                    progress=progress,
                    failed_step=step_name,
                ) from exc

        assert progress.campaign_id and progress.ad_set_id and progress.ad_creative_id and progress.ad_id
        return MetaActivationResult(
            campaign_id=progress.campaign_id,
            ad_set_id=progress.ad_set_id,
            ad_id=progress.ad_id,
            ad_creative_id=progress.ad_creative_id,
            integration_mode="live",
        )

    def _ensure_campaign(
        self,
        brief: CampaignBrief,
        plan: CampaignPlan,
        credentials: MetaCredentials,
        progress: MetaPublishProgress,
    ) -> None:
        if not progress.campaign_id:
            progress.campaign_id = self._create_campaign(brief, plan, credentials)

    def _ensure_ad_set(
        self,
        brief: CampaignBrief,
        plan: CampaignPlan,
        credentials: MetaCredentials,
        progress: MetaPublishProgress,
    ) -> None:
        if not progress.ad_set_id:
            assert progress.campaign_id
            progress.ad_set_id = self._create_ad_set(
                brief, plan, progress.campaign_id, credentials
            )

    def _ensure_ad_creative(
        self,
        creative: CreativeDraft,
        plan: CampaignPlan,
        credentials: MetaCredentials,
        progress: MetaPublishProgress,
    ) -> None:
        if not progress.ad_creative_id:
            progress.ad_creative_id = self._create_ad_creative(creative, plan, credentials)

    def _ensure_ad(
        self,
        plan: CampaignPlan,
        credentials: MetaCredentials,
        progress: MetaPublishProgress,
    ) -> None:
        if not progress.ad_id:
            assert progress.ad_set_id and progress.ad_creative_id
            progress.ad_id = self._create_ad(
                plan, progress.ad_set_id, progress.ad_creative_id, credentials
            )

    def _graph_post(
        self,
        path: str,
        payload: Dict[str, Any],
        credentials: MetaCredentials,
    ) -> Dict[str, Any]:
        url = f"{self.settings.meta_graph_base}/{path.lstrip('/')}"
        params = {"access_token": credentials.access_token}

        with httpx.Client(timeout=60.0) as client:
            response = client.post(url, params=params, data=payload)

        try:
            body = response.json()
        except ValueError as exc:
            raise MetaApiError(
                f"Meta API returned non-JSON response ({response.status_code}).",
                {"status_code": response.status_code, "text": response.text},
            ) from exc

        if response.status_code >= 400 or "error" in body:
            error = body.get("error", {})
            message = error.get("message", "Unknown Meta API error")
            raise MetaApiError(message, details=error)

        return body

    def _create_campaign(
        self,
        brief: CampaignBrief,
        plan: CampaignPlan,
        credentials: MetaCredentials,
    ) -> str:
        objective = OBJECTIVE_TO_META.get(brief.objective.value, "OUTCOME_TRAFFIC")
        payload = {
            "name": plan.campaign_name,
            "objective": objective,
            "status": self.settings.meta_campaign_status,
            "special_ad_categories": "[]",
            "is_adset_budget_sharing_enabled": "false",
        }
        body = self._graph_post(
            f"{credentials.ad_account_path}/campaigns",
            payload,
            credentials,
        )
        return str(body["id"])

    def _create_ad_set(
        self,
        brief: CampaignBrief,
        plan: CampaignPlan,
        campaign_id: str,
        credentials: MetaCredentials,
    ) -> str:
        targeting = build_meta_targeting_spec(brief)
        geo = targeting.get("geo_locations", {})
        if not geo.get("countries") and not geo.get("cities"):
            raise MetaApiError(
                "No valid Meta geo targeting on brief. "
                "Add countries or cities resolved via Meta targeting search."
            )
        daily_budget_cents = max(int(round(plan.daily_budget * 100)), 100)

        payload: Dict[str, Any] = {
            "name": f"{plan.campaign_name} Ad Set",
            "campaign_id": campaign_id,
            "daily_budget": str(daily_budget_cents),
            "billing_event": "IMPRESSIONS",
            "optimization_goal": self._optimization_goal(brief.objective.value),
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "targeting": json.dumps(targeting),
            "status": self.settings.meta_campaign_status,
            "start_time": self._to_meta_timestamp(brief.start_date),
            "end_time": self._to_meta_timestamp(brief.end_date, end_of_day=True),
        }

        body = self._graph_post(
            f"{credentials.ad_account_path}/adsets",
            payload,
            credentials,
        )
        return str(body["id"])

    def _resolve_image_url(self, creative: CreativeDraft) -> str:
        if creative.image_url:
            return self.settings.absolute_url(creative.image_url)
        if self.settings.meta_image_url:
            return self.settings.meta_image_url
        raise MetaApiError(
            "A public image URL is required for live Meta activation. "
            "Generate a creative image (OPENAI_API_KEY) and set PUBLIC_BASE_URL, "
            "or provide META_IMAGE_URL."
        )

    def _upload_ad_image(self, image_url: str, credentials: MetaCredentials) -> str:
        """Upload image to Meta ad account library; returns image hash."""
        body = self._graph_post(
            f"{credentials.ad_account_path}/adimages",
            {"url": image_url},
            credentials,
        )
        images = body.get("images") or {}
        if not images:
            raise MetaApiError(
                "Meta could not ingest the creative image URL.",
                {"image_url": image_url, "response": body},
            )
        first = next(iter(images.values()))
        image_hash = first.get("hash")
        if not image_hash:
            raise MetaApiError(
                "Meta ad image upload did not return a hash.",
                {"image_url": image_url, "response": body},
            )
        return str(image_hash)

    def _create_ad_creative(
        self,
        creative: CreativeDraft,
        plan: CampaignPlan,
        credentials: MetaCredentials,
    ) -> str:
        image_url = self._resolve_image_url(creative)
        image_hash = self._upload_ad_image(image_url, credentials)
        cta_type = CTA_TO_META.get(creative.call_to_action, "LEARN_MORE")
        object_story_spec = {
            "page_id": credentials.page_id,
            "link_data": {
                "message": creative.copy_primary_text,
                "link": self.settings.meta_destination_url,
                "name": creative.headline,
                "description": plan.ad_set_strategy[:100],
                "image_hash": image_hash,
                "call_to_action": {"type": cta_type},
            },
        }

        payload = {
            "name": f"{plan.campaign_name} Creative",
            "object_story_spec": json.dumps(object_story_spec),
        }
        body = self._graph_post(
            f"{credentials.ad_account_path}/adcreatives",
            payload,
            credentials,
        )
        return str(body["id"])

    def _create_ad(
        self,
        plan: CampaignPlan,
        ad_set_id: str,
        ad_creative_id: str,
        credentials: MetaCredentials,
    ) -> str:
        payload = {
            "name": f"{plan.campaign_name} Ad",
            "adset_id": ad_set_id,
            "creative": f'{{"creative_id":"{ad_creative_id}"}}',
            "status": self.settings.meta_campaign_status,
        }
        body = self._graph_post(
            f"{credentials.ad_account_path}/ads",
            payload,
            credentials,
        )
        return str(body["id"])

    @staticmethod
    def _optimization_goal(objective: str) -> str:
        mapping = {
            "awareness": "REACH",
            "traffic": "LINK_CLICKS",
            "leads": "LEAD_GENERATION",
            "sales": "OFFSITE_CONVERSIONS",
        }
        return mapping.get(objective, "LINK_CLICKS")

    @staticmethod
    def _to_meta_timestamp(value: date, end_of_day: bool = False) -> str:
        if isinstance(value, date):
            if end_of_day:
                dt = datetime.combine(value, time(23, 59, 59), tzinfo=timezone.utc)
            else:
                dt = datetime.combine(value, time(0, 0, 0), tzinfo=timezone.utc)
            return dt.isoformat()
        return str(value)
