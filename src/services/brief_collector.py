import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from src.models import AgentMode, CampaignObjective
from src.services.meta_targeting import (
    normalize_country_token,
    parse_audience_for_meta,
    parse_location_input,
)
from src.services.pdp_scraper import normalize_pdp_url

CREATIVE_FIELD_ORDER = [
    "pdp_url",
    "creative_instructions",
]

PLANNER_FIELD_ORDER = [
    "campaign_name",
    "objective",
    "start_date",
    "end_date",
    "total_budget",
    "locations",
    "audience_description",
]

FIELD_PROMPTS = {
    "campaign_name": "What would you like to name this campaign?",
    "objective": (
        "What is the campaign objective? Choose one: "
        "awareness, traffic, leads, or sales."
    ),
    "start_date": "When should the campaign start? (YYYY-MM-DD)",
    "end_date": "When should the campaign end? (YYYY-MM-DD)",
    "total_budget": "What is the total budget for this campaign (in your currency)?",
    "locations": (
        "Which locations should we target on Meta? "
        "Enter countries and/or cities, comma-separated. "
        "Examples: `India, Mumbai, Bangalore` or `United States, New York`. "
        "Countries use ISO codes/names; cities are matched via Meta after you connect your account."
    ),
    "audience_description": (
        "Define your Meta audience with age, gender, and optional interests/behaviors. "
        "Meta requires ages 18-65. Examples: `25-54, all genders, skincare, frequent travelers` "
        "or `18-65, women, online shopping`."
    ),
    "pdp_url": (
        "What is the product detail page (PDP) URL? "
        "We'll extract the product image and price from this page."
    ),
    "creative_instructions": (
        "Any formatting or creative notes for the hero image? "
        "(e.g. larger red price badge top-left, add SALE banner, minimal look). "
        "Reply 'skip' if you have none."
    ),
    "brand_guidelines": (
        "Any brand guidelines for the creative? "
        "Reply with details, or type 'skip' to continue without them."
    ),
}

CREATIVE_INTRO = (
    "You chose **Creative Agent**. Share a **PDP URL** and optionally a **creative brief** "
    "(formatting, colors, price placement, banners, etc.). Campaign details are auto-filled from the page. "
    "I'll extract the image, confirm with you, then apply your brief when enhancing the hero.\n\n"
)

PLANNER_INTRO = (
    "You chose **Campaign Planner**. I'll help you build a Meta campaign plan "
    "(budget, schedule, targeting, placements). Share details in one message or step by step.\n\n"
)

AGENT_SELECTION_PROMPT = (
    "Welcome! Which agent would you like to work with?\n\n"
    "1. **Creative Agent** — create a hero image from a product page URL (PDP only)\n"
    "2. **Campaign Planner** — build your campaign plan (budget, schedule, targeting)\n\n"
    "Reply with `1` or `Creative Agent`, or `2` or `Campaign Planner`.\n"
    "You can switch agents anytime from the sidebar or by typing those names here."
)


def parse_explicit_agent_switch(message: str) -> Optional[AgentMode]:
    """Match explicit agent picks (sidebar buttons, switch commands)."""
    text = message.strip().lower()
    if text in {"1", "creative agent", "switch to creative", "switch to creative agent"}:
        return AgentMode.creative
    if text in {"2", "campaign planner", "switch to planner", "switch to campaign planner"}:
        return AgentMode.planner
    if text in {"/creative", "/planner", "/plan"}:
        return AgentMode.creative if text == "/creative" else AgentMode.planner
    return None

OBJECTIVE_ALIASES = {
    "awareness": CampaignObjective.awareness,
    "brand awareness": CampaignObjective.awareness,
    "reach": CampaignObjective.awareness,
    "traffic": CampaignObjective.traffic,
    "website traffic": CampaignObjective.traffic,
    "clicks": CampaignObjective.traffic,
    "leads": CampaignObjective.leads,
    "lead gen": CampaignObjective.leads,
    "lead generation": CampaignObjective.leads,
    "sales": CampaignObjective.sales,
    "conversions": CampaignObjective.sales,
    "purchase": CampaignObjective.sales,
    "purchases": CampaignObjective.sales,
}


def field_order_for_mode(agent_mode: AgentMode) -> List[str]:
    if agent_mode == AgentMode.creative:
        return CREATIVE_FIELD_ORDER
    return PLANNER_FIELD_ORDER


def missing_fields(partial: Dict[str, Any], agent_mode: AgentMode) -> List[str]:
    missing: List[str] = []
    for field in field_order_for_mode(agent_mode):
        if field in {"brand_guidelines", "creative_instructions"}:
            if field not in partial:
                missing.append(field)
            continue
        if partial.get(field) in (None, "", []):
            missing.append(field)
    return missing


def next_field_prompt(partial: Dict[str, Any], agent_mode: AgentMode) -> Optional[str]:
    missing = missing_fields(partial, agent_mode)
    if not missing:
        return None
    return FIELD_PROMPTS[missing[0]]


def parse_agent_selection(message: str) -> Optional[AgentMode]:
    text = message.strip().lower()
    creative_tokens = {
        "1",
        "creative",
        "creative agent",
        "creative_agent",
        "image",
        "images",
    }
    planner_tokens = {
        "2",
        "planner",
        "campaign planner",
        "campaign_planner",
        "plan",
        "planning",
    }
    if text in creative_tokens or text.startswith("creative"):
        return AgentMode.creative
    if text in planner_tokens or "campaign planner" in text or text.startswith("plan"):
        return AgentMode.planner
    return None


def parse_date(value: str) -> Optional[date]:
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    iso_match = re.search(r"(\d{4}-\d{2}-\d{2})", value)
    if iso_match:
        try:
            return datetime.strptime(iso_match.group(1), "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def parse_budget(value: str) -> Optional[float]:
    cleaned = re.sub(r"[^\d.]", "", value.replace(",", ""))
    if not cleaned:
        return None
    try:
        amount = float(cleaned)
        return amount if amount > 0 else None
    except ValueError:
        return None


def parse_locations(value: str) -> List[str]:
    parts = re.split(r"[,;]|\band\b", value, flags=re.IGNORECASE)
    locations = [part.strip() for part in parts if part.strip()]
    return locations


def parse_objective(value: str) -> Optional[CampaignObjective]:
    normalized = value.strip().lower()
    if normalized in OBJECTIVE_ALIASES:
        return OBJECTIVE_ALIASES[normalized]
    for alias, objective in OBJECTIVE_ALIASES.items():
        if alias in normalized:
            return objective
    return None


def locations_to_country_codes(locations: List[str]) -> List[str]:
    from src.services.meta_targeting import locations_to_country_codes as _codes

    return _codes(locations)


def _initial_target_field(partial: Dict[str, Any], agent_mode: AgentMode) -> Optional[str]:
    missing = missing_fields(partial, agent_mode)
    return missing[0] if missing else None


def field_acknowledgment(field: Optional[str], partial: Dict[str, Any]) -> str:
    if not field:
        return ""
    labels = {
        "campaign_name": "campaign name",
        "objective": "objective",
        "start_date": "start date",
        "end_date": "end date",
        "total_budget": "budget",
        "locations": "locations",
        "audience_description": "audience",
        "pdp_url": "PDP URL",
        "creative_instructions": "creative notes",
    }
    label = labels.get(field, field.replace("_", " "))
    value = partial.get(field)
    if value is None or value == "" or value == []:
        return ""
    if field == "objective" and hasattr(value, "value"):
        display = value.value
    elif field in {"start_date", "end_date"} and hasattr(value, "isoformat"):
        display = value.isoformat()
    elif field == "locations" and isinstance(value, list):
        codes = partial.get("target_country_codes") or []
        cities = partial.get("target_cities") or []
        pending_cities = partial.get("pending_city_tokens") or []
        parts = []
        if codes:
            parts.append(", ".join(codes))
        if cities:
            parts.extend(
                city.get("name", str(city)) if isinstance(city, dict) else city.name
                for city in cities
            )
        if pending_cities:
            parts.extend(f"{name} (pending)" for name in pending_cities)
        display = ", ".join(parts) if parts else ", ".join(str(v) for v in value)
    elif field == "audience_description":
        age_min = partial.get("audience_age_min")
        age_max = partial.get("audience_age_max")
        if age_min is not None and age_max is not None:
            display = f"{age_min}-{age_max}"
            genders = partial.get("audience_genders") or []
            if genders == [1]:
                display += ", men"
            elif genders == [2]:
                display += ", women"
            else:
                display += ", all genders"
            pending = partial.get("pending_audience_tokens") or []
            interests = partial.get("target_interests") or []
            behaviors = partial.get("target_behaviors") or []
            extras = []
            for item in interests:
                extras.append(item.get("name") if isinstance(item, dict) else item.name)
            for item in behaviors:
                extras.append(item.get("name") if isinstance(item, dict) else item.name)
            extras.extend(f"{token} (pending)" for token in pending)
            if extras:
                display += "; " + ", ".join(extras)
        else:
            display = str(value)
    else:
        display = str(value)
    return f"Got it — **{label}**: {display}.\n\n"


def extract_fields_from_message(
    message: str,
    target_field: Optional[str],
    agent_mode: Optional[AgentMode] = None,
    partial: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    text = message.strip()
    if not text:
        return {}

    extracted: Dict[str, Any] = {}

    if target_field in {"brand_guidelines", "creative_instructions"} and text.lower() in {
        "skip",
        "none",
        "n/a",
    }:
        extracted[target_field] = ""
        return extracted

    if target_field:
        extracted.update(_parse_single_field(target_field, text))
        return extracted

    extracted.update(_parse_freeform_message(text, agent_mode, partial=partial or {}))
    return extracted


def _parse_single_field(field: str, text: str) -> Dict[str, Any]:
    if field == "campaign_name":
        return {"campaign_name": text}
    if field == "objective":
        objective = parse_objective(text)
        return {"objective": objective} if objective else {}
    if field == "start_date":
        parsed = parse_date(text)
        return {"start_date": parsed} if parsed else {}
    if field == "end_date":
        parsed = parse_date(text)
        return {"end_date": parsed} if parsed else {}
    if field == "total_budget":
        budget = parse_budget(text)
        return {"total_budget": budget} if budget else {}
    if field == "locations":
        data, err = parse_location_input(text)
        if err:
            return {"__field_error__": err}
        return data or {}
    if field == "audience_description":
        data, err = parse_audience_for_meta(text)
        if err:
            return {"__field_error__": err}
        return data or {}
    if field == "pdp_url":
        return {"pdp_url": normalize_pdp_url(text)} if _is_valid_url(text) else {}
    if field == "hero_creative_prompt":
        return {"hero_creative_prompt": text} if len(text) >= 10 else {}
    if field == "creative_instructions":
        return {"creative_instructions": text} if len(text.strip()) >= 3 else {}
    if field == "brand_guidelines":
        return {"brand_guidelines": text}
    return {}


def _parse_freeform_message(
    text: str,
    agent_mode: Optional[AgentMode] = None,
    partial: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    extracted: Dict[str, Any] = {}
    lower = text.lower()
    partial = partial or {}

    if agent_mode == AgentMode.planner:
        missing = missing_fields(partial, agent_mode)
        if missing and missing[0] == "campaign_name" and len(text.strip()) >= 3:
            if not _looks_like_labeled_brief_field(text):
                extracted["campaign_name"] = text.strip()

    name_match = re.search(
        r"(?:campaign name|name)(?:\s+is)?\s*[:=-]?\s*([^\n,.;]+)",
        text,
        flags=re.IGNORECASE,
    )
    if name_match:
        extracted["campaign_name"] = name_match.group(1).strip()

    objective = parse_objective(lower)
    if objective and "campaign_name" not in extracted:
        extracted["objective"] = objective

    budget_match = re.search(
        r"(?:budget|spend)\s*(?:is|=|:)?\s*([\d,]+(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    if budget_match:
        budget = parse_budget(budget_match.group(1))
        if budget:
            extracted["total_budget"] = budget

    loc_match = re.search(
        r"(?:locations?|target(?:ing)?|countries)\s*(?:are|is|=|:)?\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    if loc_match:
        data, err = parse_location_input(loc_match.group(1))
        if data:
            extracted.update(data)
        elif err:
            extracted["__field_error__"] = err

    if agent_mode == AgentMode.creative:
        url_match = re.search(r"(https?://[^\s\]\)>,]+)", text)
        if url_match:
            extracted["pdp_url"] = normalize_pdp_url(url_match.group(1))
            remainder = (text[: url_match.start()] + text[url_match.end() :]).strip()
            remainder = remainder.strip(" ,;:-")
            if len(remainder) >= 3 and not _is_pdp_placeholder_text(remainder):
                extracted["creative_instructions"] = remainder
        elif _is_valid_url(text):
            extracted["pdp_url"] = normalize_pdp_url(text)
        elif len(text.strip()) >= 3:
            extracted["creative_instructions"] = text.strip()
        return extracted

    audience_match = re.search(
        r"(?:audience|target audience)\s*(?:is|=|:)?\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    if audience_match:
        data, err = parse_audience_for_meta(audience_match.group(1).strip())
        if data:
            extracted.update(data)
        elif err:
            extracted["__field_error__"] = err
    elif agent_mode == AgentMode.planner and "audience_age_min" not in extracted:
        missing = missing_fields({**partial, **extracted}, agent_mode)
        if missing and missing[0] == "audience_description" and len(text.strip()) >= 5:
            data, err = parse_audience_for_meta(text)
            if data:
                extracted.update(data)
            elif err:
                extracted["__field_error__"] = err

    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    if len(dates) >= 1 and "start_date" not in extracted:
        start = parse_date(dates[0])
        if start:
            extracted["start_date"] = start
    if len(dates) >= 2 and "end_date" not in extracted:
        end = parse_date(dates[1])
        if end:
            extracted["end_date"] = end

    return extracted


def _apply_mode_defaults(partial: Dict[str, Any], agent_mode: AgentMode) -> Dict[str, Any]:
    today = date.today()
    merged = dict(partial)

    if merged.get("objective") is None:
        merged["objective"] = CampaignObjective.awareness

    if agent_mode == AgentMode.creative:
        merged.setdefault("campaign_name", "PDP Product Campaign")
        merged.setdefault("objective", CampaignObjective.sales)
        merged.setdefault(
            "audience_description",
            "Online shoppers interested in this product.",
        )
        merged.setdefault("start_date", today)
        merged.setdefault("end_date", today + timedelta(days=30))
        merged.setdefault("total_budget", 1000.0)
        merged.setdefault("locations", ["United States"])
        merged.setdefault("target_country_codes", ["US"])
        merged.setdefault("audience_age_min", 18)
        merged.setdefault("audience_age_max", 65)
        merged.setdefault("audience_genders", [])
        merged.setdefault(
            "hero_creative_prompt",
            "Hero creative from PDP with transparent background and price overlay.",
        )
        if merged.get("pdp_url"):
            merged["pdp_url"] = normalize_pdp_url(str(merged["pdp_url"]))
    else:
        merged.setdefault(
            "hero_creative_prompt",
            "Placeholder visual for campaign planning session.",
        )

    if "brand_guidelines" not in merged:
        merged["brand_guidelines"] = ""
    if agent_mode == AgentMode.creative and "creative_instructions" not in merged:
        merged["creative_instructions"] = ""

    if agent_mode == AgentMode.planner:
        if not merged.get("target_country_codes") and merged.get("locations"):
            codes: List[str] = []
            for loc in merged["locations"]:
                code, _ = normalize_country_token(str(loc))
                if code:
                    codes.append(code)
            merged["target_country_codes"] = list(dict.fromkeys(codes))
        merged.setdefault("audience_age_min", 18)
        merged.setdefault("audience_age_max", 65)
        merged.setdefault("audience_genders", [])
        merged.setdefault("target_cities", [])
        merged.setdefault("target_interests", [])
        merged.setdefault("target_behaviors", [])
        merged.setdefault("pending_city_tokens", [])
        merged.setdefault("pending_audience_tokens", [])

    return merged


def build_brief_payload(partial: Dict[str, Any], agent_mode: AgentMode) -> Dict[str, Any]:
    merged = _apply_mode_defaults(partial, agent_mode)
    payload = {
        "campaign_name": merged["campaign_name"],
        "pdp_url": merged.get("pdp_url"),
        "objective": merged["objective"].value
        if hasattr(merged["objective"], "value")
        else merged["objective"],
        "start_date": merged["start_date"].isoformat()
        if isinstance(merged["start_date"], date)
        else merged["start_date"],
        "end_date": merged["end_date"].isoformat()
        if isinstance(merged["end_date"], date)
        else merged["end_date"],
        "total_budget": merged["total_budget"],
        "locations": merged["locations"],
        "target_country_codes": merged.get("target_country_codes") or [],
        "target_cities": merged.get("target_cities") or [],
        "target_interests": merged.get("target_interests") or [],
        "target_behaviors": merged.get("target_behaviors") or [],
        "audience_description": merged["audience_description"],
        "audience_age_min": merged.get("audience_age_min", 18),
        "audience_age_max": merged.get("audience_age_max", 65),
        "audience_genders": merged.get("audience_genders") or [],
        "hero_creative_prompt": merged["hero_creative_prompt"],
    }
    brand = merged.get("brand_guidelines")
    if brand:
        payload["brand_guidelines"] = brand
    instructions = merged.get("creative_instructions")
    if instructions:
        payload["creative_instructions"] = instructions
    pending_cities = merged.get("pending_city_tokens") or []
    pending_audience = merged.get("pending_audience_tokens") or []
    if pending_cities:
        payload["pending_city_tokens"] = pending_cities
    if pending_audience:
        payload["pending_audience_tokens"] = pending_audience
    return payload


def is_approval(message: str) -> Optional[bool]:
    text = message.strip().lower()
    approve_tokens = {"yes", "y", "approve", "approved", "looks good", "lgtm", "ok", "okay"}
    reject_tokens = {"no", "n", "reject", "rejected", "not good", "decline"}

    if text in approve_tokens or text.startswith("approve"):
        return True
    if text in reject_tokens or text.startswith("reject"):
        return False
    if text.startswith("yes"):
        return True
    if text.startswith("no"):
        return False
    return None


def _looks_like_labeled_brief_field(text: str) -> bool:
    """True when text looks like a labeled multi-field answer, not a plain name."""
    lower = text.strip().lower()
    if re.search(r"\d{4}-\d{2}-\d{2}", text):
        return True
    if re.search(r"(?:budget|spend|audience|locations?|objective)\s*[:=]", lower):
        return True
    if lower in OBJECTIVE_ALIASES:
        return True
    return False


def _is_pdp_placeholder_text(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    placeholders = {
        "here is the pdp url",
        "here's the pdp url",
        "pdp url",
        "product url",
        "product link",
        "here is the url",
        "here's the url",
        "here is the link",
        "here's the link",
        "url",
        "link",
    }
    return normalized in placeholders or normalized.startswith(
        ("here is the pdp", "here's the pdp", "here is the product", "here's the product")
    )


def _is_valid_url(text: str) -> bool:
    value = text.strip()
    return value.startswith(("http://", "https://")) or "." in value


def split_feedback(message: str) -> Tuple[Optional[bool], Optional[str]]:
    decision = is_approval(message)
    if decision is None:
        return None, None

    feedback = None
    for separator in (",", ":", "-", "because"):
        if separator in message.lower():
            parts = re.split(separator, message, maxsplit=1, flags=re.IGNORECASE)
            if len(parts) == 2 and parts[1].strip():
                feedback = parts[1].strip()
            break
    return decision, feedback
