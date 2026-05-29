import uuid
from pathlib import Path
from typing import Optional

from src.config import get_settings
from src.models import CampaignBrief, CreativeDraft, CreativeStatus
from src.services.creative_instructions import CopySpec, EnhancementSpec, parse_creative_instructions
from src.services.image_enhancer import enhance_product_image
from src.services.pdp_scraper import PdpScrapeResult, scrape_pdp


class PdpCreativeService:
    def __init__(self) -> None:
        self.settings = get_settings()

    def scrape_and_store(
        self, pdp_url: str, chat_session_id: str
    ) -> tuple[PdpScrapeResult, str]:
        result = scrape_pdp(pdp_url)
        filename = f"pdp_{chat_session_id[:8]}_extracted.png"
        path = self.settings.media_dir / filename
        path.write_bytes(result.image_bytes)
        public_url = f"/media/{filename}"
        return result, public_url

    def enhance_and_store(
        self,
        image_bytes: bytes,
        price_text: str,
        chat_session_id: str,
        creative_instructions: Optional[str] = None,
    ) -> str:
        enhancement_spec, _ = parse_creative_instructions(creative_instructions)
        filename = f"pdp_{chat_session_id[:8]}_hero.png"
        path = self.settings.media_dir / filename
        enhance_product_image(
            image_bytes,
            price_text,
            path,
            spec=enhancement_spec,
        )
        return f"/media/{filename}"

    def build_creative_draft(
        self,
        brief: CampaignBrief,
        scrape: PdpScrapeResult,
        extracted_image_url: str,
        hero_image_url: str,
    ) -> CreativeDraft:
        _, copy_spec = parse_creative_instructions(brief.creative_instructions)
        creative_id = f"cr_{uuid.uuid4().hex[:8]}"
        title = scrape.product_title
        price = scrape.product_price
        instructions = (brief.creative_instructions or "").strip()

        visual_style = copy_spec.visual_style or (
            "Transparent background with price badge, optimized for Meta feed"
        )
        if instructions:
            visual_style = f"{visual_style} | Applied brief: {instructions}"

        primary_text = copy_spec.primary_text or f"{title} — {price}"
        headline = copy_spec.headline or f"{title}"
        cta = copy_spec.call_to_action or (
            "Shop Now" if brief.objective.value == "sales" else "Learn More"
        )

        concept = copy_spec.image_concept_note or f"Hero product image from PDP: {title}"
        generation_prompt = (
            f"PDP hero for {title}. Price: {price}. Source: {scrape.pdp_url}."
        )
        if instructions:
            generation_prompt += f" Creative brief: {instructions}"

        return CreativeDraft(
            creative_id=creative_id,
            image_concept=concept,
            visual_style=visual_style,
            copy_primary_text=primary_text,
            headline=headline,
            call_to_action=cta,
            generation_prompt=generation_prompt,
            image_url=hero_image_url,
            pdp_url=scrape.pdp_url,
            product_title=title,
            product_price=price,
            extracted_image_url=extracted_image_url,
            enhanced_image_url=hero_image_url,
            creative_instructions=instructions or None,
            hero_ready=False,
            status=CreativeStatus.draft,
        )
