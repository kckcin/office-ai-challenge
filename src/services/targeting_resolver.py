"""Chat-hybrid Meta targeting resolution with disambiguation."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from src.meta_credentials import MetaCredentials
from src.services.meta_targeting_search import MetaTargetingSearchService


def has_pending_targeting(brief_payload: Dict[str, Any]) -> bool:
    return bool(
        brief_payload.get("pending_city_tokens")
        or brief_payload.get("pending_audience_tokens")
    )


def build_resolution_queue(brief_payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    queue: List[Dict[str, Any]] = []
    country_codes = brief_payload.get("target_country_codes") or []
    default_country = country_codes[0] if len(country_codes) == 1 else None

    for token in brief_payload.get("pending_city_tokens") or []:
        queue.append(
            {
                "kind": "city",
                "query": token,
                "country_code": default_country,
            }
        )

    for token in brief_payload.get("pending_audience_tokens") or []:
        queue.append({"kind": "audience", "query": token})

    return queue


def init_resolution_state(brief_payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "brief_payload": dict(brief_payload),
        "queue": build_resolution_queue(brief_payload),
        "resolved_cities": list(brief_payload.get("target_cities") or []),
        "resolved_interests": list(brief_payload.get("target_interests") or []),
        "resolved_behaviors": list(brief_payload.get("target_behaviors") or []),
        "current": None,
    }


def format_option_label(kind: str, option: Dict[str, Any]) -> str:
    if kind == "city":
        region = option.get("region") or ""
        country = option.get("country_name") or option.get("country_code") or ""
        suffix = ", ".join(part for part in (region, country) if part)
        return f"{option.get('name', 'Unknown')} ({suffix})" if suffix else str(option.get("name"))
    return str(option.get("name", "Unknown"))


def format_disambiguation_prompt(state: Dict[str, Any]) -> str:
    current = state.get("current") or {}
    kind = current.get("kind", "target")
    query = current.get("query", "")
    options = current.get("options") or []

    if kind == "city":
        header = f'Multiple Meta cities match **"{query}"**. Reply with the number of your choice:'
    elif kind == "interest":
        header = f'Multiple Meta interests match **"{query}"**. Reply with the number of your choice:'
    elif kind == "behavior":
        header = f'Multiple Meta behaviors match **"{query}"**. Reply with the number of your choice:'
    else:
        header = f'Multiple Meta options match **"{query}"**. Reply with the number of your choice:'

    lines = [header, ""]
    for index, option in enumerate(options, start=1):
        label = format_option_label(kind, option)
        lines.append(f"{index}. {label}")
    lines.append("")
    lines.append("You can also reply `skip` to omit this target.")
    return "\n".join(lines)


def parse_disambiguation_choice(message: str, option_count: int) -> Optional[int]:
    text = message.strip().lower()
    if text in {"skip", "none", "omit", "pass"}:
        return -1
    if text.isdigit():
        value = int(text)
        if 1 <= value <= option_count:
            return value
    return None


def _city_record(option: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "key": str(option["key"]),
        "name": option.get("name", ""),
        "country_code": option.get("country_code", ""),
        "region": option.get("region"),
    }


def _targeting_item(option: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(option["id"]),
        "name": option.get("name", ""),
    }


def _dedupe_records(records: List[Dict[str, Any]], key_field: str) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    unique: List[Dict[str, Any]] = []
    for record in records:
        key = str(record.get(key_field, ""))
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique


class TargetingResolver:
    def __init__(self, search: Optional[MetaTargetingSearchService] = None) -> None:
        self.search = search or MetaTargetingSearchService()

    def advance(
        self,
        state: Dict[str, Any],
        credentials: MetaCredentials,
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Process the resolution queue until disambiguation is needed or complete.
        Returns (prompt, error).
        """
        while state.get("queue"):
            item = state["queue"].pop(0)
            kind = item["kind"]
            query = item["query"]

            if kind == "city":
                options = self.search.search_cities(
                    credentials.access_token,
                    query,
                    country_code=item.get("country_code"),
                )
                resolved_kind = "city"
            else:
                options = self.search.search_interests(credentials.access_token, query)
                resolved_kind = "interest"
                if not options:
                    options = self.search.search_behaviors(
                        credentials.access_token,
                        query,
                        credentials.ad_account_id,
                    )
                    resolved_kind = "behavior"

            if not options:
                return None, (
                    f'No Meta {kind} match found for "{query}". '
                    "Try a different spelling or reply `skip` on the next prompt."
                )

            if len(options) == 1:
                self._apply_selection(state, resolved_kind, options[0])
                continue

            state["current"] = {
                "kind": resolved_kind,
                "query": query,
                "options": options,
            }
            return format_disambiguation_prompt(state), None

        state["current"] = None
        return None, None

    def apply_user_choice(
        self,
        state: Dict[str, Any],
        message: str,
    ) -> Tuple[Optional[str], Optional[str]]:
        current = state.get("current")
        if not current:
            return None, "Nothing to resolve right now."

        options = current.get("options") or []
        choice = parse_disambiguation_choice(message, len(options))
        if choice is None:
            return (
                format_disambiguation_prompt(state)
                + "\n\nPlease reply with a number from the list, or `skip`.",
                None,
            )

        if choice != -1:
            selected = options[choice - 1]
            self._apply_selection(state, current["kind"], selected)

        state["current"] = None
        return None, None

    def _apply_selection(
        self,
        state: Dict[str, Any],
        kind: str,
        option: Dict[str, Any],
    ) -> None:
        if kind == "city":
            state["resolved_cities"].append(_city_record(option))
            state["resolved_cities"] = _dedupe_records(state["resolved_cities"], "key")
        elif kind == "interest":
            state["resolved_interests"].append(_targeting_item(option))
            state["resolved_interests"] = _dedupe_records(state["resolved_interests"], "id")
        elif kind == "behavior":
            state["resolved_behaviors"].append(_targeting_item(option))
            state["resolved_behaviors"] = _dedupe_records(state["resolved_behaviors"], "id")

    def finalize_brief_payload(self, state: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(state["brief_payload"])
        payload["target_cities"] = state.get("resolved_cities") or []
        payload["target_interests"] = state.get("resolved_interests") or []
        payload["target_behaviors"] = state.get("resolved_behaviors") or []
        payload.pop("pending_city_tokens", None)
        payload.pop("pending_audience_tokens", None)

        city_names = [city["name"] for city in payload["target_cities"]]
        country_labels = payload.get("locations") or []
        if city_names:
            payload["locations"] = list(dict.fromkeys([*country_labels, *city_names]))

        interest_names = [item["name"] for item in payload["target_interests"]]
        behavior_names = [item["name"] for item in payload["target_behaviors"]]
        extras = interest_names + behavior_names
        if extras:
            base = payload.get("audience_description", "")
            extra_text = ", ".join(extras)
            if extra_text.lower() not in base.lower():
                payload["audience_description"] = f"{base}; interests/behaviors: {extra_text}"

        return payload


def extract_audience_tokens(text: str) -> List[str]:
    """Pull interest/behavior keywords from audience text after age/gender segments."""
    parts = re.split(r"[,;]|\band\b", text, flags=re.IGNORECASE)
    tokens: List[str] = []
    skip_patterns = (
        r"^\s*\d{2}\s*(?:-|to|–)\s*\d{2}\s*$",
        r"^\s*(all genders|both genders|everyone|all|male|men|man|female|women|woman)\s*$",
        r"^\s*ages?\s+\d",
    )
    for part in parts:
        token = part.strip()
        if len(token) < 2:
            continue
        lower = token.lower()
        if any(re.match(pattern, lower, flags=re.IGNORECASE) for pattern in skip_patterns):
            continue
        if re.search(r"\b(male|female|men|women|genders?)\b", lower) and len(token) < 20:
            continue
        tokens.append(token)
    return tokens
