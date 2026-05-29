import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass
class EnhancementSpec:
    price_position: str = "bottom_right"
    badge_rgba: Tuple[int, int, int, int] = (0, 0, 0, 190)
    text_rgba: Tuple[int, int, int, int] = (255, 255, 255, 255)
    font_scale: float = 1.0
    show_price: bool = True
    extra_overlay_text: Optional[str] = None


@dataclass
class CopySpec:
    headline: Optional[str] = None
    primary_text: Optional[str] = None
    call_to_action: Optional[str] = None
    visual_style: Optional[str] = None
    image_concept_note: Optional[str] = None


def parse_creative_instructions(instructions: Optional[str]) -> Tuple[EnhancementSpec, CopySpec]:
    if not instructions or not instructions.strip():
        return EnhancementSpec(), CopySpec()

    text = instructions.strip()
    llm_plan = _llm_parse_instructions(text)
    if llm_plan:
        return _plan_to_specs(llm_plan)

    return _heuristic_parse(text)


def _heuristic_parse(text: str) -> Tuple[EnhancementSpec, CopySpec]:
    lower = text.lower()
    spec = EnhancementSpec()
    copy = CopySpec(image_concept_note=text, visual_style=text)

    if any(p in lower for p in ("hide price", "no price", "without price")):
        spec.show_price = False

    position_map = {
        "top left": "top_left",
        "top-right": "top_right",
        "top right": "top_right",
        "bottom left": "bottom_left",
        "bottom-left": "bottom_left",
        "bottom right": "bottom_right",
        "bottom-right": "bottom_right",
    }
    for phrase, position in position_map.items():
        if phrase in lower:
            spec.price_position = position
            break

    if "red" in lower and "badge" in lower:
        spec.badge_rgba = (200, 30, 30, 220)
    elif "white" in lower and "badge" in lower:
        spec.badge_rgba = (255, 255, 255, 220)
        spec.text_rgba = (20, 20, 20, 255)

    if any(w in lower for w in ("larger price", "bigger price", "large price")):
        spec.font_scale = 1.45
    elif any(w in lower for w in ("smaller price", "small price")):
        spec.font_scale = 0.85

    sale_match = re.search(r"(?:banner|tag|badge|text)\s*[:=]?\s*['\"]?([^'\".\n]+)", text, re.I)
    if sale_match:
        spec.extra_overlay_text = sale_match.group(1).strip()[:40]
    elif "sale" in lower:
        spec.extra_overlay_text = "SALE"

    if "shop now" in lower:
        copy.call_to_action = "Shop Now"
    elif "learn more" in lower:
        copy.call_to_action = "Learn More"

    return spec, copy


def _llm_parse_instructions(text: str) -> Optional[Dict[str, Any]]:
    try:
        from src.config import get_settings
        from openai import OpenAI

        settings = get_settings()
        if not settings.openai_configured:
            return None

        client = OpenAI(api_key=settings.openai_api_key)
        completion = client.chat.completions.create(
            model=settings.openai_model,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You interpret ad creative formatting instructions. Return JSON with keys: "
                        "price_position (bottom_right|bottom_left|top_right|top_left), "
                        "show_price (boolean), font_scale (number, default 1), "
                        "badge_color (red|black|white), extra_overlay_text (string or null), "
                        "headline (string or null), primary_text (string or null), "
                        "call_to_action (string or null), visual_style (string or null)."
                    ),
                },
                {"role": "user", "content": text},
            ],
            temperature=0.2,
        )
        content = completion.choices[0].message.content or "{}"
        parsed = json.loads(content)
        return parsed if isinstance(parsed, dict) else None
    except Exception as exc:
        logger.warning("LLM instruction parse failed: %s", exc)
        return None


def _plan_to_specs(plan: Dict[str, Any]) -> Tuple[EnhancementSpec, CopySpec]:
    spec = EnhancementSpec()
    copy = CopySpec()

    position = str(plan.get("price_position", "bottom_right")).lower()
    if position in {"bottom_right", "bottom_left", "top_right", "top_left"}:
        spec.price_position = position

    spec.show_price = bool(plan.get("show_price", True))
    try:
        spec.font_scale = float(plan.get("font_scale", 1.0))
    except (TypeError, ValueError):
        spec.font_scale = 1.0

    color = str(plan.get("badge_color", "black")).lower()
    if color == "red":
        spec.badge_rgba = (200, 30, 30, 220)
    elif color == "white":
        spec.badge_rgba = (255, 255, 255, 220)
        spec.text_rgba = (20, 20, 20, 255)

    extra = plan.get("extra_overlay_text")
    if extra:
        spec.extra_overlay_text = str(extra)[:40]

    copy.headline = plan.get("headline")
    copy.primary_text = plan.get("primary_text")
    copy.call_to_action = plan.get("call_to_action")
    copy.visual_style = plan.get("visual_style")
    copy.image_concept_note = plan.get("visual_style")

    return spec, copy
