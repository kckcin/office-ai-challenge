from src.models import CampaignBrief, CreativeDraft
from src.services.llm_service import LLMService


class CreativeAgent:
    def __init__(self) -> None:
        self.llm = LLMService()

    def generate_creative(
        self,
        brief: CampaignBrief,
        creative_id: str,
        feedback: str | None = None,
    ) -> CreativeDraft:
        llm_fields = self.llm.generate_creative_copy(brief, feedback=feedback)

        objective_angle = {
            "awareness": "Introduce the brand with high visual recall.",
            "traffic": "Drive curiosity and click intent.",
            "leads": "Emphasize value exchange and trust.",
            "sales": "Highlight urgency and product benefit.",
        }[brief.objective.value]
        feedback_suffix = f" Revision notes: {feedback}" if feedback else ""

        generation_prompt = llm_fields.get(
            "generation_prompt",
            (
                "Create a single static 1:1 ad image. "
                f"Concept: {brief.hero_creative_prompt}. "
                f"Audience: {brief.audience_description}. "
                f"Locations: {', '.join(brief.locations)}. "
                "No logos from competitors. Keep text minimal and legible."
            ),
        )

        creative = CreativeDraft(
            creative_id=creative_id,
            image_concept=llm_fields.get(
                "image_concept",
                f"{brief.hero_creative_prompt} {objective_angle}{feedback_suffix}",
            ),
            visual_style=llm_fields.get(
                "visual_style", "Clean, high-contrast, mobile-first composition"
            ),
            copy_primary_text=llm_fields.get(
                "copy_primary_text",
                f"{brief.campaign_name}: built for {brief.audience_description}",
            ),
            headline=llm_fields.get(
                "headline",
                f"{brief.campaign_name} | {brief.objective.value.title()} Campaign",
            ),
            call_to_action=llm_fields.get(
                "call_to_action",
                "Learn More" if brief.objective.value != "sales" else "Shop Now",
            ),
            generation_prompt=generation_prompt,
        )

        image_path = self.llm.generate_image(generation_prompt, creative_id)
        if image_path:
            creative.image_url = image_path
        return creative
