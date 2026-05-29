from src.models import CampaignBrief, CampaignPlan
from src.services.llm_service import LLMService


class CampaignPlannerAgent:
    def __init__(self) -> None:
        self.llm = LLMService()

    def generate_plan(
        self,
        brief: CampaignBrief,
        plan_id: str,
        feedback: str | None = None,
    ) -> CampaignPlan:
        duration_days = (brief.end_date - brief.start_date).days + 1
        daily_budget = round(brief.total_budget / max(duration_days, 1), 2)
        llm_fields = self.llm.generate_plan_copy(brief, feedback=feedback)

        placements = llm_fields.get(
            "placements",
            [
                "Facebook Feed",
                "Instagram Feed",
                "Instagram Stories",
                "Facebook Reels",
            ],
        )
        strategy = llm_fields.get(
            "ad_set_strategy",
            "Single ad set first, then split by top-performing location/audience cohort",
        )
        if feedback and "User feedback" not in strategy:
            strategy = f"{strategy} User feedback: {feedback}"

        return CampaignPlan(
            plan_id=plan_id,
            campaign_name=brief.campaign_name,
            objective=brief.objective,
            ad_set_strategy=strategy,
            daily_budget=float(llm_fields.get("daily_budget", daily_budget)),
            schedule_summary=llm_fields.get(
                "schedule_summary",
                (
                    f"Run from {brief.start_date.isoformat()} to {brief.end_date.isoformat()} "
                    f"for {duration_days} day(s)."
                ),
            ),
            targeting_summary=llm_fields.get(
                "targeting_summary",
                self._default_targeting_summary(brief),
            ),
            placements=placements,
            optimization_goal=llm_fields.get(
                "optimization_goal",
                "Maximize results for objective while controlling CPA/CPC drift.",
            ),
        )

    @staticmethod
    def _default_targeting_summary(brief: CampaignBrief) -> str:
        geo_parts = []
        if brief.target_cities:
            geo_parts.append(
                "Cities: " + ", ".join(city.name for city in brief.target_cities)
            )
        if brief.target_country_codes:
            geo_parts.append("Countries: " + ", ".join(brief.target_country_codes))
        elif brief.locations and not brief.target_cities:
            geo_parts.append("Locations: " + ", ".join(brief.locations))

        detail_parts = [
            " ".join(geo_parts) if geo_parts else "Locations: " + ", ".join(brief.locations),
            f"Ages {brief.audience_age_min}-{brief.audience_age_max}",
        ]
        if brief.target_interests:
            detail_parts.append(
                "Interests: " + ", ".join(item.name for item in brief.target_interests)
            )
        if brief.target_behaviors:
            detail_parts.append(
                "Behaviors: " + ", ".join(item.name for item in brief.target_behaviors)
            )
        if not brief.target_interests and not brief.target_behaviors:
            detail_parts.append(brief.audience_description)
        return ". ".join(detail_parts) + "."
