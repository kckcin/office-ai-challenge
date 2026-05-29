"""Meta Marketing API targeting normalization and validation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# ISO 3166-1 alpha-2 codes commonly accepted by Meta ads geo targeting.
META_COUNTRY_CODES = frozenset(
    {
        "AD", "AE", "AF", "AG", "AI", "AL", "AM", "AO", "AQ", "AR", "AS", "AT", "AU", "AW", "AX", "AZ",
        "BA", "BB", "BD", "BE", "BF", "BG", "BH", "BI", "BJ", "BL", "BM", "BN", "BO", "BQ", "BR", "BS",
        "BT", "BV", "BW", "BY", "BZ", "CA", "CC", "CD", "CF", "CG", "CH", "CI", "CK", "CL", "CM", "CN",
        "CO", "CR", "CU", "CV", "CW", "CX", "CY", "CZ", "DE", "DJ", "DK", "DM", "DO", "DZ", "EC", "EE",
        "EG", "EH", "ER", "ES", "ET", "FI", "FJ", "FK", "FM", "FO", "FR", "GA", "GB", "GD", "GE", "GF",
        "GG", "GH", "GI", "GL", "GM", "GN", "GP", "GQ", "GR", "GS", "GT", "GU", "GW", "GY", "HK", "HM",
        "HN", "HR", "HT", "HU", "ID", "IE", "IL", "IM", "IN", "IO", "IQ", "IR", "IS", "IT", "JE", "JM",
        "JO", "JP", "KE", "KG", "KH", "KI", "KM", "KN", "KP", "KR", "KW", "KY", "KZ", "LA", "LB", "LC",
        "LI", "LK", "LR", "LS", "LT", "LU", "LV", "LY", "MA", "MC", "MD", "ME", "MF", "MG", "MH", "MK",
        "ML", "MM", "MN", "MO", "MP", "MQ", "MR", "MS", "MT", "MU", "MV", "MW", "MX", "MY", "MZ", "NA",
        "NC", "NE", "NF", "NG", "NI", "NL", "NO", "NP", "NR", "NU", "NZ", "OM", "PA", "PE", "PF", "PG",
        "PH", "PK", "PL", "PM", "PN", "PR", "PS", "PT", "PW", "PY", "QA", "RE", "RO", "RS", "RU", "RW",
        "SA", "SB", "SC", "SD", "SE", "SG", "SH", "SI", "SJ", "SK", "SL", "SM", "SN", "SO", "SR", "SS",
        "ST", "SV", "SX", "SY", "SZ", "TC", "TD", "TF", "TG", "TH", "TJ", "TK", "TL", "TM", "TN", "TO",
        "TR", "TT", "TV", "TW", "TZ", "UA", "UG", "UM", "US", "UY", "UZ", "VA", "VC", "VE", "VG", "VI",
        "VN", "VU", "WF", "WS", "YE", "YT", "ZA", "ZM", "ZW",
    }
)

COUNTRY_ALIASES: Dict[str, str] = {
    "india": "IN",
    "in": "IN",
    "bharat": "IN",
    "uae": "AE",
    "united arab emirates": "AE",
    "dubai": "AE",
    "usa": "US",
    "us": "US",
    "united states": "US",
    "united states of america": "US",
    "america": "US",
    "uk": "GB",
    "united kingdom": "GB",
    "great britain": "GB",
    "england": "GB",
    "scotland": "GB",
    "wales": "GB",
    "canada": "CA",
    "australia": "AU",
    "singapore": "SG",
    "germany": "DE",
    "france": "FR",
    "italy": "IT",
    "spain": "ES",
    "netherlands": "NL",
    "holland": "NL",
    "belgium": "BE",
    "switzerland": "CH",
    "sweden": "SE",
    "norway": "NO",
    "denmark": "DK",
    "finland": "FI",
    "ireland": "IE",
    "portugal": "PT",
    "poland": "PL",
    "austria": "AT",
    "new zealand": "NZ",
    "south africa": "ZA",
    "brazil": "BR",
    "mexico": "MX",
    "argentina": "AR",
    "chile": "CL",
    "colombia": "CO",
    "indonesia": "ID",
    "malaysia": "MY",
    "thailand": "TH",
    "vietnam": "VN",
    "philippines": "PH",
    "japan": "JP",
    "south korea": "KR",
    "korea": "KR",
    "china": "CN",
    "hong kong": "HK",
    "taiwan": "TW",
    "saudi arabia": "SA",
    "qatar": "QA",
    "kuwait": "KW",
    "bahrain": "BH",
    "oman": "OM",
    "egypt": "EG",
    "nigeria": "NG",
    "kenya": "KE",
    "israel": "IL",
    "turkey": "TR",
    "russia": "RU",
    "ukraine": "UA",
    "pakistan": "PK",
    "bangladesh": "BD",
    "sri lanka": "LK",
    "nepal": "NP",
}


@dataclass
class AudienceTargeting:
    age_min: int = 18
    age_max: int = 65
    genders: List[int] | None = None
    description: str = ""


def normalize_country_token(token: str) -> Tuple[Optional[str], Optional[str]]:
    """Return (ISO code, error) for a single location token."""
    raw = token.strip()
    if not raw:
        return None, None

    key = raw.lower()
    if key in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[key], None

    if len(raw) == 2 and raw.isalpha():
        code = raw.upper()
        if code in META_COUNTRY_CODES:
            return code, None
        return None, f"'{raw}' is not a supported Meta country code"

    if key in META_COUNTRY_CODES:
        return key.upper(), None

    return None, (
        f"'{raw}' is not a Meta-supported country. "
        "Use country names (India, United States) or 2-letter ISO codes (IN, US, GB). "
        "City and state names are not supported."
    )


def normalize_locations_for_meta(tokens: List[str]) -> Tuple[List[str], List[str], List[str]]:
    """
    Return (country_codes, display_labels, errors).
    """
    codes: List[str] = []
    labels: List[str] = []
    errors: List[str] = []

    for token in tokens:
        code, err = normalize_country_token(token)
        if err:
            errors.append(err)
        elif code:
            codes.append(code)
            labels.append(token.strip())

    codes = list(dict.fromkeys(codes))
    labels = list(dict.fromkeys(labels))
    return codes, labels, errors


def parse_location_input(text: str) -> Tuple[Optional[dict], Optional[str]]:
    parts = re.split(r"[,;]|\band\b", text, flags=re.IGNORECASE)
    tokens = [part.strip() for part in parts if part.strip()]
    if not tokens:
        return None, (
            "Enter at least one country or city "
            "(e.g. India, Mumbai, United States, New York)."
        )

    country_codes: List[str] = []
    country_labels: List[str] = []
    city_tokens: List[str] = []

    for token in tokens:
        code, err = normalize_country_token(token)
        if code:
            country_codes.append(code)
            country_labels.append(token.strip())
        else:
            city_tokens.append(token.strip())

    country_codes = list(dict.fromkeys(country_codes))
    country_labels = list(dict.fromkeys(country_labels))
    city_tokens = list(dict.fromkeys(city_tokens))

    if not country_codes and not city_tokens:
        return None, "No valid locations found. Use country names, ISO codes, or city names."

    display = list(dict.fromkeys(country_labels + city_tokens))
    result: dict = {
        "locations": display,
        "target_country_codes": country_codes,
    }
    if city_tokens:
        result["pending_city_tokens"] = city_tokens
    return result, None


def parse_audience_for_meta(text: str) -> Tuple[Optional[dict], Optional[str]]:
    """
    Parse Meta-compatible audience: age range 18-65, optional gender,
    and optional interest/behavior keywords for Meta search resolution.
    Examples: '25-54, all genders, skincare, frequent travelers'
    """
    from src.services.targeting_resolver import extract_audience_tokens

    raw = text.strip()
    if len(raw) < 5:
        return None, "Describe age range and gender (e.g. 25-54, all genders)."

    age_min = 18
    age_max = 65
    genders: List[int] = []
    lower = raw.lower()

    age_match = re.search(
        r"(\d{2})\s*(?:-|to|–)\s*(\d{2})",
        raw,
        flags=re.IGNORECASE,
    )
    if age_match:
        age_min = int(age_match.group(1))
        age_max = int(age_match.group(2))
    else:
        return None, (
            "Include a Meta-valid age range using format 18-65 (minimum age 18, maximum 65). "
            "Example: 25-54, all genders, skincare"
        )

    if age_min < 18 or age_max > 65:
        return None, "Meta requires audience age between 18 and 65."
    if age_min > age_max:
        return None, "Minimum age cannot be greater than maximum age."

    if re.search(r"\b(male|men|man)\b", lower) and re.search(r"\b(female|women|woman)\b", lower):
        genders = []
    elif re.search(r"\b(male|men|man)\b", lower):
        genders = [1]
    elif re.search(r"\b(female|women|woman)\b", lower):
        genders = [2]
    elif re.search(r"\b(all genders|both genders|everyone|all)\b", lower):
        genders = []
    else:
        genders = []

    audience_tokens = extract_audience_tokens(raw)

    description = f"Ages {age_min}-{age_max}"
    if genders == [1]:
        description += ", men"
    elif genders == [2]:
        description += ", women"
    else:
        description += ", all genders"
    if audience_tokens:
        description += "; " + ", ".join(audience_tokens)

    result = {
        "audience_age_min": age_min,
        "audience_age_max": age_max,
        "audience_genders": genders,
        "audience_description": description if len(raw) < 120 else raw,
    }
    if audience_tokens:
        result["pending_audience_tokens"] = audience_tokens
    return result, None


def build_meta_targeting_spec(brief) -> dict:
    """Build ad set targeting JSON for Meta Marketing API."""
    codes = list(brief.target_country_codes or [])
    if not codes:
        from src.services.meta_targeting import locations_to_country_codes

        codes = locations_to_country_codes(list(brief.locations))

    cities = getattr(brief, "target_cities", None) or []
    interests = getattr(brief, "target_interests", None) or []
    behaviors = getattr(brief, "target_behaviors", None) or []

    geo_locations: dict = {}
    if cities:
        geo_locations["cities"] = [{"key": int(city.key)} for city in cities]
    elif codes:
        geo_locations["countries"] = codes
    else:
        raise ValueError(
            "No valid Meta geo targeting on brief. Add countries or cities."
        )

    targeting: dict = {
        "geo_locations": geo_locations,
        "age_min": int(getattr(brief, "audience_age_min", 18) or 18),
        "age_max": int(getattr(brief, "audience_age_max", 65) or 65),
    }

    genders = getattr(brief, "audience_genders", None) or []
    if genders:
        targeting["genders"] = [int(g) for g in genders if g in (1, 2)]

    if interests or behaviors:
        spec_entry: dict = {}
        if interests:
            spec_entry["interests"] = [
                {"id": str(item.id), "name": item.name} for item in interests
            ]
        if behaviors:
            spec_entry["behaviors"] = [
                {"id": str(item.id), "name": item.name} for item in behaviors
            ]
        targeting["flexible_spec"] = [spec_entry]

    # Meta requires explicit Advantage audience opt-in/out on ad set creation.
    targeting["targeting_automation"] = {"advantage_audience": 0}

    return targeting


def validate_brief_for_meta(brief) -> Optional[str]:
    """Return error message if brief targeting is not Meta-ready."""
    try:
        spec = build_meta_targeting_spec(brief)
    except ValueError as exc:
        return str(exc)

    geo = spec.get("geo_locations", {})
    countries = geo.get("countries", [])
    cities = geo.get("cities", [])
    if not countries and not cities:
        return "At least one Meta-supported country or city is required."

    age_min = spec.get("age_min", 18)
    age_max = spec.get("age_max", 65)
    if age_min < 18 or age_max > 65 or age_min > age_max:
        return "Audience age must be within Meta limits (18-65)."

    invalid = [c for c in countries if c not in META_COUNTRY_CODES]
    if invalid:
        return f"Unsupported country codes for Meta: {', '.join(invalid)}"

    return None


def locations_to_country_codes(locations: List[str]) -> List[str]:
    """Backward-compatible helper used by legacy imports."""
    codes, _, errors = normalize_locations_for_meta(locations)
    if errors:
        return []
    return codes
