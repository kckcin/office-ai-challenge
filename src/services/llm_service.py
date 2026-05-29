import json
import logging
from typing import Any, Dict, Optional
from urllib.request import urlopen

from src.config import get_settings
from src.models import CampaignBrief

logger = logging.getLogger(__name__)


class LLMService:
    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def enabled(self) -> bool:
        return self.settings.openai_configured

    def generate_creative_copy(
        self, brief: CampaignBrief, feedback: Optional[str] = None
    ) -> Dict[str, str]:
        if not self.enabled:
            return {}

        system = (
            "You are a Meta ads creative strategist. Return strict JSON with keys: "
            "image_concept, visual_style, copy_primary_text, headline, call_to_action, "
            "generation_prompt. Keep CTA short (e.g. Learn More, Shop Now)."
        )
        user = (
            f"Campaign: {brief.campaign_name}\n"
            f"Objective: {brief.objective.value}\n"
            f"Audience: {brief.audience_description}\n"
            f"Locations: {', '.join(brief.locations)}\n"
            f"Hero image brief: {brief.hero_creative_prompt}\n"
            f"Brand guidelines: {brief.brand_guidelines or 'None'}\n"
            f"Feedback: {feedback or 'None'}"
        )
        return self._chat_json(system, user)

    def generate_plan_copy(
        self, brief: CampaignBrief, feedback: Optional[str] = None
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {}

        duration_days = (brief.end_date - brief.start_date).days + 1
        daily_budget = round(brief.total_budget / max(duration_days, 1), 2)
        system = (
            "You are a Meta media planner. Return strict JSON with keys: "
            "ad_set_strategy, schedule_summary, targeting_summary, placements (array), "
            "optimization_goal, daily_budget (number)."
        )
        user = (
            f"Campaign: {brief.campaign_name}\n"
            f"Objective: {brief.objective.value}\n"
            f"Budget total: {brief.total_budget}\n"
            f"Suggested daily budget: {daily_budget}\n"
            f"Dates: {brief.start_date} to {brief.end_date}\n"
            f"Locations: {', '.join(brief.locations)}\n"
            f"Audience: {brief.audience_description}\n"
            f"Feedback: {feedback or 'None'}"
        )
        return self._chat_json(system, user)

    def generate_image(self, prompt: str, creative_id: str) -> Optional[str]:
        if not self.enabled:
            return None

        try:
            from openai import OpenAI

            client = OpenAI(api_key=self.settings.openai_api_key)
            response = client.images.generate(
                model=self.settings.openai_image_model,
                prompt=prompt[:4000],
                size="1024x1024",
                quality="standard",
                n=1,
            )
            image_url = response.data[0].url
            if not image_url:
                return None

            extension = ".png"
            target = self.settings.media_dir / f"{creative_id}{extension}"
            with urlopen(image_url, timeout=120) as remote:
                target.write_bytes(remote.read())

            return f"/media/{creative_id}{extension}"
        except Exception as exc:
            logger.warning("Image generation failed: %s", exc)
            return None

    def _chat_json(self, system: str, user: str) -> Dict[str, Any]:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=self.settings.openai_api_key)
            completion = client.chat.completions.create(
                model=self.settings.openai_model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.4,
            )
            content = completion.choices[0].message.content or "{}"
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                return parsed
        except Exception as exc:
            logger.warning("LLM call failed, using fallback: %s", exc)
        return {}
