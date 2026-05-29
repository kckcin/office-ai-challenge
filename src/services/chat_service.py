import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException
from pydantic import ValidationError

logger = logging.getLogger(__name__)

from src.models import (
    ActivationResponse,
    AgentMode,
    ApprovalRequest,
    CampaignBrief,
    CampaignObjective,
    CampaignPlan,
    CampaignPlanStatus,
    ChatPhase,
    ChatResponse,
    ChatStateResponse,
    CreativeDraft,
    CreativeStatus,
    PdpPreview,
)
from src.repositories.chat_repository import ChatRepository
from src.orchestrator import CampaignOrchestrator
from src.services.pdp_creative_service import PdpCreativeService
from src.services.pdp_scraper import PdpScrapeError
from src.services.brief_collector import (
    AGENT_SELECTION_PROMPT,
    CREATIVE_INTRO,
    PLANNER_INTRO,
    build_brief_payload,
    extract_fields_from_message,
    FIELD_PROMPTS,
    missing_fields,
    next_field_prompt,
    parse_agent_selection,
    parse_explicit_agent_switch,
    split_feedback,
    _initial_target_field,
    field_acknowledgment,
)
from src.services.targeting_resolver import (
    TargetingResolver,
    format_disambiguation_prompt,
    has_pending_targeting,
    init_resolution_state,
)


class ChatService:
    def __init__(
        self,
        orchestrator: CampaignOrchestrator,
        repository: ChatRepository,
    ) -> None:
        self.orchestrator = orchestrator
        self.repository = repository
        self.pdp_creative = PdpCreativeService()
        self.targeting_resolver = TargetingResolver()

    def handle_message(
        self,
        message: str,
        session_id: Optional[str] = None,
        owner: str = "anonymous",
    ) -> ChatResponse:
        if session_id:
            session = self._get_session(session_id)
        else:
            session = self._create_session(owner)
            session_id = session["session_id"]

        phase = session["phase"]

        switch_mode = parse_explicit_agent_switch(message)
        if switch_mode and phase != ChatPhase.selecting_agent:
            response = self._switch_agent(session, switch_mode)
            self._snapshot_artifacts(session)
            response = self._finalize_response(session, response, owner)
            self.repository.save(session, owner=owner)
            return response

        if phase == ChatPhase.selecting_agent:
            response = self._handle_agent_selection(session, message)
        elif phase == ChatPhase.collecting_brief:
            response = self._handle_brief_collection(session, message, owner)
        elif phase == ChatPhase.awaiting_meta_selection:
            response = ChatResponse(
                session_id=session_id,
                phase=ChatPhase.awaiting_meta_selection,
                reply=(
                    "Select your Meta ad account and Facebook Page in the panel above, "
                    "then click **Continue to plan**."
                ),
                agent_mode=session.get("agent_mode"),
                requires_meta_selection=True,
            )
        elif phase == ChatPhase.resolving_targeting:
            response = self._handle_targeting_resolution(session, message, owner)
        elif phase == ChatPhase.awaiting_pdp_image_confirmation:
            response = self._handle_pdp_image_confirmation(session, message, owner)
        elif phase == ChatPhase.awaiting_hero_approval:
            response = self._handle_hero_approval(session, message, owner)
        elif phase == ChatPhase.awaiting_creative_approval:
            response = self._handle_creative_approval(session, message, owner)
        elif phase == ChatPhase.awaiting_plan_approval:
            response = self._handle_plan_approval(session, message, owner)
        elif phase == ChatPhase.ready_to_activate:
            response = self._handle_activation(session, message, owner)
        elif phase in {ChatPhase.activated, ChatPhase.completed}:
            response = ChatResponse(
                session_id=session_id,
                phase=phase,
                reply=self._completed_reply(session),
                agent_mode=session.get("agent_mode"),
                orchestrator_session_id=session.get("orchestrator_session_id"),
            )
        else:
            raise HTTPException(status_code=400, detail="Unknown chat phase.")

        self._snapshot_artifacts(session)
        response = self._finalize_response(session, response, owner)
        self.repository.save(session, owner=owner)
        return response

    def get_state(self, session_id: str, owner: str = "anonymous") -> ChatStateResponse:
        session = self._get_session(session_id)
        self._snapshot_artifacts(session)
        return self._build_state_response(session, owner)

    def confirm_plan_meta(
        self,
        session_id: str,
        ad_account_id: str,
        page_id: str,
        owner: str,
        ad_account_name: Optional[str] = None,
        page_name: Optional[str] = None,
    ) -> ChatResponse:
        session = self._get_session(session_id)
        if session.get("phase") != ChatPhase.awaiting_meta_selection:
            raise HTTPException(
                status_code=400,
                detail="This session is not waiting for Meta account selection.",
            )
        pending = session.get("pending_planner_brief")
        if not pending:
            raise HTTPException(status_code=400, detail="Planner brief missing.")

        self.orchestrator.meta_repository.select_account(
            owner=owner,
            ad_account_id=ad_account_id,
            ad_account_name=ad_account_name or ad_account_id,
            page_id=page_id,
            page_name=page_name or page_id,
        )

        if has_pending_targeting(pending):
            session["targeting_resolution"] = init_resolution_state(pending)
            session["phase"] = ChatPhase.resolving_targeting
            response = self._advance_targeting_resolution(
                session,
                owner,
                intro=(
                    "Meta ad account and Page saved. "
                    "Matching your cities and audience interests with Meta…"
                ),
            )
        else:
            brief = CampaignBrief(**pending)
            response = self._start_planner_with_brief(
                session,
                brief,
                owner,
                intro="Meta ad account and Page saved for this campaign.",
            )

        self._snapshot_artifacts(session)
        response = self._finalize_response(session, response, owner)
        self.repository.save(session, owner=owner)
        return response

    def _start_planner_with_brief(
        self,
        session: Dict[str, Any],
        brief: CampaignBrief,
        owner: str,
        intro: Optional[str] = None,
    ) -> ChatResponse:
        orch_id = session.get("orchestrator_session_id")
        if orch_id:
            start = self.orchestrator.attach_plan_to_session(orch_id, brief, owner=owner)
        else:
            start = self.orchestrator.start_plan_session(brief, owner=owner)
            session["orchestrator_session_id"] = start.session_id

        session.pop("pending_planner_brief", None)
        session.pop("targeting_resolution", None)
        session["phase"] = ChatPhase.awaiting_plan_approval
        prefix = intro or "Targeting confirmed with Meta."
        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.awaiting_plan_approval,
            agent_mode=AgentMode.planner,
            reply=f"{prefix}\n\n{self._format_plan_review_prompt(start.plan)}",
            plan=start.plan,
            creative=start.creative,
            orchestrator_session_id=session["orchestrator_session_id"],
        )

    def _handle_targeting_resolution(
        self,
        session: Dict[str, Any],
        message: str,
        owner: str,
    ) -> ChatResponse:
        state = session.get("targeting_resolution")
        if not state:
            raise HTTPException(
                status_code=400,
                detail="Targeting resolution state missing.",
            )

        if state.get("current"):
            prompt, err = self.targeting_resolver.apply_user_choice(state, message)
            if err:
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.resolving_targeting,
                    agent_mode=AgentMode.planner,
                    reply=err,
                )
            if prompt:
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.resolving_targeting,
                    agent_mode=AgentMode.planner,
                    reply=prompt,
                )

        return self._advance_targeting_resolution(session, owner)

    def _advance_targeting_resolution(
        self,
        session: Dict[str, Any],
        owner: str,
        intro: Optional[str] = None,
    ) -> ChatResponse:
        state = session.get("targeting_resolution")
        if not state:
            raise HTTPException(
                status_code=400,
                detail="Targeting resolution state missing.",
            )

        credentials = self.orchestrator.meta_repository.get_credentials(owner)
        if not credentials:
            raise HTTPException(
                status_code=400,
                detail="Connect Meta and select an ad account before resolving targeting.",
            )

        messages = [intro] if intro else []

        while True:
            if state.get("current"):
                session["targeting_resolution"] = state
                session["phase"] = ChatPhase.resolving_targeting
                messages.append(format_disambiguation_prompt(state))
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.resolving_targeting,
                    agent_mode=AgentMode.planner,
                    reply="\n\n".join(part for part in messages if part),
                )

            prompt, err = self.targeting_resolver.advance(state, credentials)
            if prompt:
                session["targeting_resolution"] = state
                session["phase"] = ChatPhase.resolving_targeting
                messages.append(prompt)
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.resolving_targeting,
                    agent_mode=AgentMode.planner,
                    reply="\n\n".join(part for part in messages if part),
                )
            if err:
                messages.append(f"⚠️ {err} Skipping and continuing.")
                continue
            break

        final_payload = self.targeting_resolver.finalize_brief_payload(state)
        brief = CampaignBrief(
            **{
                key: value
                for key, value in final_payload.items()
                if key not in {"pending_city_tokens", "pending_audience_tokens"}
            }
        )
        from src.services.meta_targeting import validate_brief_for_meta

        meta_err = validate_brief_for_meta(brief)
        if meta_err:
            session["phase"] = ChatPhase.collecting_brief
            session["partial_brief"] = final_payload
            session["target_field"] = (
                "locations" if "geo" in meta_err.lower() or "country" in meta_err.lower()
                else "audience_description"
            )
            session.pop("targeting_resolution", None)
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=AgentMode.planner,
                reply=(
                    f"Meta targeting still needs a fix: {meta_err}\n\n"
                    f"{next_field_prompt(final_payload, AgentMode.planner)}"
                ),
                collected_fields=self._public_partial(final_payload),
            )

        return self._start_planner_with_brief(session, brief, owner)

    def publish_to_meta(self, session_id: str, owner: str = "anonymous") -> ChatResponse:
        session = self._get_session(session_id)
        if not self._can_publish(session, owner):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Cannot publish yet. Connect Meta, select ad account and Page, "
                    "and approve both creative and campaign plan."
                ),
            )
        orch_id = session["orchestrator_session_id"]
        activation = self.orchestrator.activate(orch_id, owner=owner)
        session["phase"] = ChatPhase.activated
        session.pop("persisted_creative", None)
        session.pop("persisted_plan", None)
        session.pop("persisted_pdp_preview", None)
        response = ChatResponse(
            session_id=session_id,
            phase=ChatPhase.activated,
            agent_mode=session.get("agent_mode"),
            reply=activation.message,
            activation=activation,
            orchestrator_session_id=orch_id,
        )
        response = self._finalize_response(session, response, owner)
        self.repository.save(session, owner=owner)
        return response

    def _create_session(self, owner: str) -> Dict[str, Any]:
        session_id = str(uuid.uuid4())
        session = {
            "session_id": session_id,
            "phase": ChatPhase.selecting_agent,
            "agent_mode": None,
            "partial_brief": {},
            "target_field": None,
            "orchestrator_session_id": None,
            "created_at": datetime.now(timezone.utc),
        }
        self.repository.save(session, owner=owner)
        return session

    def _handle_agent_selection(
        self, session: Dict[str, Any], message: str
    ) -> ChatResponse:
        agent_mode = parse_agent_selection(message)
        if not agent_mode:
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.selecting_agent,
                reply=AGENT_SELECTION_PROMPT,
            )

        session["agent_mode"] = agent_mode
        session["phase"] = ChatPhase.collecting_brief
        session["partial_brief"] = {}
        session["target_field"] = _initial_target_field({}, agent_mode)

        intro = CREATIVE_INTRO if agent_mode == AgentMode.creative else PLANNER_INTRO
        first_prompt = next_field_prompt({}, agent_mode)

        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.collecting_brief,
            agent_mode=agent_mode,
            reply=f"{intro}{first_prompt}",
        )

    def _switch_agent(
        self, session: Dict[str, Any], agent_mode: AgentMode
    ) -> ChatResponse:
        current = session.get("agent_mode")
        if current == agent_mode:
            label = (
                "Creative Agent"
                if agent_mode == AgentMode.creative
                else "Campaign Planner"
            )
            prompt = next_field_prompt(session.get("partial_brief", {}), agent_mode)
            if session.get("phase") == ChatPhase.collecting_brief and prompt:
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.collecting_brief,
                    agent_mode=agent_mode,
                    reply=f"You're already with **{label}**. Continue below.\n\n{prompt}",
                    collected_fields=self._public_partial(session.get("partial_brief", {})),
                )
            return ChatResponse(
                session_id=session["session_id"],
                phase=session["phase"],
                agent_mode=agent_mode,
                reply=(
                    f"You're already with **{label}**. "
                    "Continue this conversation or pick the other agent to switch context."
                ),
                creative=self._current_creative(session),
                plan=self._current_plan(session),
                pdp_preview=self._pdp_preview_from_session(session),
                orchestrator_session_id=session.get("orchestrator_session_id"),
            )

        prior = (
            "Creative Agent"
            if current == AgentMode.creative
            else "Campaign Planner"
            if current == AgentMode.planner
            else "your previous agent"
        )
        target = (
            "Creative Agent"
            if agent_mode == AgentMode.creative
            else "Campaign Planner"
        )

        session["agent_mode"] = agent_mode
        session["phase"] = ChatPhase.collecting_brief
        session["partial_brief"] = {}
        session["target_field"] = _initial_target_field({}, agent_mode)

        intro = CREATIVE_INTRO if agent_mode == AgentMode.creative else PLANNER_INTRO
        first_prompt = next_field_prompt({}, agent_mode)

        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.collecting_brief,
            agent_mode=agent_mode,
            reply=(
                f"Switched from **{prior}** to **{target}**. "
                "Your completed creative and plan stay in the preview until you publish or start a new chat.\n\n"
                f"{intro}{first_prompt}"
            ),
        )

    def _handle_brief_collection(
        self, session: Dict[str, Any], message: str, owner: str
    ) -> ChatResponse:
        agent_mode = session.get("agent_mode")
        if not agent_mode:
            session["phase"] = ChatPhase.selecting_agent
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.selecting_agent,
                reply=AGENT_SELECTION_PROMPT,
            )

        partial = session["partial_brief"]
        target_field = session.get("target_field")
        if not target_field:
            still_missing_now = missing_fields(partial, agent_mode)
            if still_missing_now:
                target_field = still_missing_now[0]
                session["target_field"] = target_field

        extracted = extract_fields_from_message(
            message, target_field, agent_mode, partial=partial
        )
        field_error = extracted.pop("__field_error__", None)
        if field_error:
            prompt = next_field_prompt(partial, agent_mode) or FIELD_PROMPTS.get(
                target_field or "", "Please try again."
            )
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=agent_mode,
                reply=f"{field_error}\n\n{prompt}",
                collected_fields=self._public_partial(partial),
            )

        for key, value in extracted.items():
            if key in {"brand_guidelines", "creative_instructions"}:
                if value is not None:
                    partial[key] = value
            elif value is not None and value != "" and value != []:
                partial[key] = value

        still_missing = missing_fields(partial, agent_mode)
        if still_missing:
            session["target_field"] = still_missing[0]
            prompt = next_field_prompt(partial, agent_mode)
            invalid_note = ""
            if target_field and target_field in still_missing and not extracted:
                invalid_note = (
                    f"I couldn't parse that as a valid {target_field.replace('_', ' ')}. "
                )
            ack = field_acknowledgment(target_field, partial) if extracted else ""
            reply = f"{ack}{invalid_note}{prompt}".strip()
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=agent_mode,
                reply=reply,
                collected_fields=self._public_partial(partial),
            )

        try:
            brief = CampaignBrief(**build_brief_payload(partial, agent_mode))
        except ValidationError as exc:
            invalid_missing = missing_fields(partial, agent_mode)
            fallback_field = "pdp_url" if agent_mode == AgentMode.creative else "campaign_name"
            session["target_field"] = (
                invalid_missing[0] if invalid_missing else fallback_field
            )
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=agent_mode,
                reply=(
                    "That input needs a small fix. "
                    f"{exc.errors()[0]['msg']}"
                ),
                collected_fields=self._public_partial(partial),
            )

        if agent_mode == AgentMode.planner:
            from src.services.meta_targeting import validate_brief_for_meta

            has_pending = bool(
                partial.get("pending_city_tokens") or partial.get("pending_audience_tokens")
            )
            meta_err = validate_brief_for_meta(brief)
            if meta_err and not has_pending:
                session["target_field"] = (
                    "locations"
                    if "country" in meta_err.lower()
                    else "audience_description"
                )
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.collecting_brief,
                    agent_mode=agent_mode,
                    reply=f"{meta_err}\n\n{next_field_prompt(partial, agent_mode)}",
                    collected_fields=self._public_partial(partial),
                )

        if agent_mode == AgentMode.creative:
            return self._start_pdp_creative_flow(session, brief, partial, owner)

        session["pending_planner_brief"] = build_brief_payload(partial, agent_mode)
        session["phase"] = ChatPhase.awaiting_meta_selection
        pending_note = ""
        if has_pending_targeting(session["pending_planner_brief"]):
            pending_note = (
                " After you connect Meta, I'll match your cities and audience interests "
                "to Meta's targeting catalog.\n\n"
            )
        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.awaiting_meta_selection,
            agent_mode=agent_mode,
            reply=(
                "Campaign details collected. Before I generate your plan, connect Meta (header icon) "
                "if needed, then select the **ad account** and **Facebook Page** for this campaign "
                f"and click **Continue to plan**.{pending_note}"
            ),
            collected_fields=self._public_partial(partial),
            requires_meta_selection=True,
        )

    def _start_pdp_creative_flow(
        self,
        session: Dict[str, Any],
        brief: CampaignBrief,
        partial: Dict[str, Any],
        owner: str,
    ) -> ChatResponse:
        agent_mode = AgentMode.creative
        if not brief.pdp_url:
            session["target_field"] = "pdp_url"
            session["phase"] = ChatPhase.collecting_brief
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=agent_mode,
                reply="A product detail page (PDP) URL is required. Please share the PDP link.",
                collected_fields=self._public_partial(partial),
            )

        try:
            scrape_result, extracted_url = self.pdp_creative.scrape_and_store(
                brief.pdp_url,
                session["session_id"],
            )
        except PdpScrapeError as exc:
            session["target_field"] = "pdp_url"
            session["phase"] = ChatPhase.collecting_brief
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=agent_mode,
                reply=(
                    f"I couldn't extract the product image from that page: {exc}\n\n"
                    "Please send a different PDP URL."
                ),
                collected_fields=self._public_partial(partial),
            )

        title = (scrape_result.product_title or "PDP Product").strip()[:100]
        instructions = (partial.get("creative_instructions") or "").strip()
        brief = brief.model_copy(
            update={
                "campaign_name": title,
                "audience_description": f"Online shoppers interested in {title}.",
                "hero_creative_prompt": (
                    f"Hero image for {title} with transparent background and price overlay."
                ),
                "objective": CampaignObjective.sales,
                "creative_instructions": instructions or None,
            }
        )

        orch_id = self.orchestrator.ensure_orchestrator_session(
            brief,
            session.get("orchestrator_session_id"),
            owner=owner,
        )
        session["orchestrator_session_id"] = orch_id
        session["partial_brief"] = {
            "pdp_url": brief.pdp_url,
            "creative_instructions": instructions,
        }
        session["pdp_scrape"] = {
            "pdp_url": scrape_result.pdp_url,
            "product_title": scrape_result.product_title,
            "product_price": scrape_result.product_price,
            "extracted_image_url": extracted_url,
        }
        session["pdp_image_bytes_path"] = str(
            self.pdp_creative.settings.media_dir
            / f"pdp_{session['session_id'][:8]}_extracted.png"
        )
        session["phase"] = ChatPhase.awaiting_pdp_image_confirmation

        preview = PdpPreview(
            pdp_url=scrape_result.pdp_url,
            product_title=scrape_result.product_title,
            product_price=scrape_result.product_price,
            extracted_image_url=extracted_url,
        )
        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.awaiting_pdp_image_confirmation,
            agent_mode=agent_mode,
            reply=self._format_pdp_confirmation_prompt(preview, brief.creative_instructions),
            collected_fields=self._public_partial(partial),
            pdp_preview=preview,
            orchestrator_session_id=orch_id,
        )

    def _handle_pdp_image_confirmation(
        self, session: Dict[str, Any], message: str, owner: str
    ) -> ChatResponse:
        agent_mode = session.get("agent_mode")
        decision, feedback = split_feedback(message)

        if decision is None:
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_pdp_image_confirmation,
                agent_mode=agent_mode,
                reply=(
                    "Use this product image from the PDP? "
                    "Reply 'yes' to enhance it, or 'no' to provide a different PDP URL."
                ),
                pdp_preview=self._pdp_preview_from_session(session),
                orchestrator_session_id=session.get("orchestrator_session_id"),
            )

        if not decision:
            session["phase"] = ChatPhase.collecting_brief
            session["target_field"] = "pdp_url"
            partial = session.get("partial_brief", {})
            partial.pop("pdp_url", None)
            session["partial_brief"] = partial
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.collecting_brief,
                agent_mode=agent_mode,
                reply="No problem. Share another PDP URL to try again.",
                collected_fields=self._public_partial(partial),
            )

        from pathlib import Path

        pdp_meta = session.get("pdp_scrape", {})
        image_path = Path(session.get("pdp_image_bytes_path", ""))
        if not image_path.exists():
            raise HTTPException(status_code=500, detail="Extracted image file missing.")

        image_bytes = image_path.read_bytes()
        price = pdp_meta.get("product_price", "—")
        brief = self.orchestrator.get_session(session["orchestrator_session_id"]).brief
        try:
            hero_url = self.pdp_creative.enhance_and_store(
                image_bytes,
                price,
                session["session_id"],
                creative_instructions=brief.creative_instructions,
            )
        except Exception as exc:
            logger.exception("PDP image enhancement failed")
            raise HTTPException(
                status_code=500,
                detail=(
                    "Could not enhance the product image. "
                    f"Try again or install image dependencies: pip install 'rembg[cpu]' pillow. "
                    f"({exc})"
                ),
            ) from exc
        from src.services.pdp_scraper import PdpScrapeResult

        scrape = PdpScrapeResult(
            pdp_url=pdp_meta["pdp_url"],
            product_title=pdp_meta["product_title"],
            product_price=price,
            image_url=pdp_meta.get("extracted_image_url", ""),
            image_bytes=image_bytes,
        )
        creative = self.pdp_creative.build_creative_draft(
            brief,
            scrape,
            pdp_meta["extracted_image_url"],
            hero_url,
        )
        self.orchestrator.save_hero_creative(
            session["orchestrator_session_id"],
            creative,
            owner=owner,
        )
        session["phase"] = ChatPhase.awaiting_hero_approval

        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.awaiting_hero_approval,
            agent_mode=agent_mode,
            reply=self._format_hero_review_prompt(creative),
            creative=creative,
            orchestrator_session_id=session["orchestrator_session_id"],
        )

    def _handle_hero_approval(
        self, session: Dict[str, Any], message: str, owner: str
    ) -> ChatResponse:
        agent_mode = session.get("agent_mode")
        decision, feedback = split_feedback(message)
        if decision is None:
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_hero_approval,
                agent_mode=agent_mode,
                reply=(
                    "Please approve or reject the enhanced hero creative. "
                    "Examples: 'approve' or 'reject, make the price larger'."
                ),
                creative=self._current_creative(session),
                orchestrator_session_id=session["orchestrator_session_id"],
            )

        orch_id = session["orchestrator_session_id"]
        state = self.orchestrator.approve_hero_creative(
            orch_id,
            ApprovalRequest(approved=decision, feedback=feedback),
            owner=owner,
        )

        if not decision:
            from pathlib import Path

            from src.services.pdp_scraper import PdpScrapeResult

            pdp_meta = session.get("pdp_scrape", {})
            image_path = Path(session.get("pdp_image_bytes_path", ""))
            if image_path.exists():
                image_bytes = image_path.read_bytes()
                brief = self.orchestrator.get_session(orch_id).brief
                if feedback:
                    prior = (brief.creative_instructions or "").strip()
                    brief = brief.model_copy(
                        update={
                            "creative_instructions": (
                                f"{prior}; {feedback}".strip("; ")
                                if prior
                                else feedback
                            )
                        }
                    )
                    self.orchestrator.update_brief(orch_id, brief, owner=owner)
                hero_url = self.pdp_creative.enhance_and_store(
                    image_bytes,
                    pdp_meta.get("product_price", "—"),
                    session["session_id"],
                    creative_instructions=brief.creative_instructions,
                )
                scrape = PdpScrapeResult(
                    pdp_url=pdp_meta["pdp_url"],
                    product_title=pdp_meta["product_title"],
                    product_price=pdp_meta["product_price"],
                    image_url=pdp_meta["extracted_image_url"],
                    image_bytes=image_bytes,
                )
                revised = self.pdp_creative.build_creative_draft(
                    brief,
                    scrape,
                    pdp_meta["extracted_image_url"],
                    hero_url,
                )
                self.orchestrator.save_hero_creative(orch_id, revised, owner=owner)
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.awaiting_hero_approval,
                    agent_mode=agent_mode,
                    reply=(
                        "Hero creative regenerated.\n\n"
                        f"{self._format_hero_review_prompt(revised)}"
                    ),
                    creative=revised,
                    orchestrator_session_id=orch_id,
                )
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_hero_approval,
                agent_mode=agent_mode,
                reply="Hero rejected. Share feedback to revise, or reply 'approve'.",
                creative=state.creative,
                orchestrator_session_id=orch_id,
            )

        session["phase"] = ChatPhase.completed
        self._maybe_set_ready_to_activate(session, state)
        reply = (
            "Hero creative approved. Campaign is ready to publish to Meta."
            if session["phase"] == ChatPhase.ready_to_activate
            else (
                "Hero creative approved and saved. "
                "Use **Campaign Planner** to build your plan, then publish to Meta."
            )
        )
        return ChatResponse(
            session_id=session["session_id"],
            phase=session["phase"],
            agent_mode=agent_mode,
            reply=reply,
            creative=state.creative,
            plan=state.plan,
            orchestrator_session_id=orch_id,
        )

    def _handle_creative_approval(
        self, session: Dict[str, Any], message: str, owner: str
    ) -> ChatResponse:
        agent_mode = session.get("agent_mode")
        decision, feedback = split_feedback(message)
        if decision is None:
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_creative_approval,
                agent_mode=agent_mode,
                reply=(
                    "Please approve or reject the creative. "
                    "Examples: 'approve' or 'reject, make headline shorter'."
                ),
                creative=self._current_creative(session),
                orchestrator_session_id=session["orchestrator_session_id"],
            )

        orch_id = session["orchestrator_session_id"]
        generate_plan = agent_mode != AgentMode.creative
        state = self.orchestrator.approve_creative(
            orch_id,
            ApprovalRequest(approved=decision, feedback=feedback),
            owner=owner,
            generate_plan=generate_plan,
        )

        if not decision:
            if feedback:
                revised = self.orchestrator.regenerate_creative(
                    orch_id, feedback, owner=owner
                )
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.awaiting_creative_approval,
                    agent_mode=agent_mode,
                    reply=(
                        "Creative rejected. I regenerated a new draft based on your feedback.\n\n"
                        f"{self._format_creative_review_prompt(revised)}"
                    ),
                    creative=revised,
                    orchestrator_session_id=orch_id,
                )
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_creative_approval,
                agent_mode=agent_mode,
                reply="Creative rejected. Share feedback and I'll regenerate, or reply 'approve'.",
                creative=state.creative,
                orchestrator_session_id=orch_id,
            )

        if agent_mode == AgentMode.creative:
            session["phase"] = ChatPhase.completed
            self._maybe_set_ready_to_activate(session, state)
            reply = (
                "Creative approved. You can **Publish to Meta** now."
                if session["phase"] == ChatPhase.ready_to_activate
                else (
                    "Creative approved and saved. "
                    "Use **Campaign Planner** to finish your plan, then publish."
                )
            )
            return ChatResponse(
                session_id=session["session_id"],
                phase=session["phase"],
                agent_mode=agent_mode,
                reply=reply,
                creative=state.creative,
                plan=state.plan,
                orchestrator_session_id=orch_id,
            )

        session["phase"] = ChatPhase.awaiting_plan_approval
        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.awaiting_plan_approval,
            agent_mode=agent_mode,
            reply=self._format_plan_review_prompt(state.plan),
            creative=state.creative,
            plan=state.plan,
            orchestrator_session_id=orch_id,
        )

    def _handle_plan_approval(
        self, session: Dict[str, Any], message: str, owner: str
    ) -> ChatResponse:
        agent_mode = session.get("agent_mode")
        decision, feedback = split_feedback(message)
        if decision is None:
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_plan_approval,
                agent_mode=agent_mode,
                reply="Please approve or reject the campaign plan (reply 'approve' or 'reject').",
                creative=self._current_creative(session),
                plan=self._current_plan(session),
                orchestrator_session_id=session["orchestrator_session_id"],
            )

        orch_id = session["orchestrator_session_id"]
        require_creative = agent_mode != AgentMode.planner
        state = self.orchestrator.approve_plan(
            orch_id,
            ApprovalRequest(approved=decision, feedback=feedback),
            owner=owner,
            require_creative=require_creative,
        )

        if not decision:
            if feedback:
                revised_plan = self.orchestrator.regenerate_plan(
                    orch_id,
                    feedback,
                    owner=owner,
                    require_creative=require_creative,
                )
                return ChatResponse(
                    session_id=session["session_id"],
                    phase=ChatPhase.awaiting_plan_approval,
                    agent_mode=agent_mode,
                    reply=(
                        "Plan rejected. I updated the plan using your feedback.\n\n"
                        f"{self._format_plan_review_prompt(revised_plan)}"
                    ),
                    creative=state.creative,
                    plan=revised_plan,
                    orchestrator_session_id=orch_id,
                )
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.awaiting_plan_approval,
                agent_mode=agent_mode,
                reply="Plan rejected. Share feedback to revise, or reply 'approve'.",
                creative=state.creative,
                plan=state.plan,
                orchestrator_session_id=orch_id,
            )

        if agent_mode == AgentMode.planner:
            session["phase"] = ChatPhase.completed
            self._maybe_set_ready_to_activate(session, state)
            return ChatResponse(
                session_id=session["session_id"],
                phase=session["phase"],
                agent_mode=agent_mode,
                reply=(
                    "Campaign plan approved and saved. "
                    "Add an approved hero creative, then use **Publish to Meta** when ready."
                ),
                plan=state.plan,
                creative=state.creative,
                orchestrator_session_id=orch_id,
            )

        session["phase"] = ChatPhase.ready_to_activate
        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.ready_to_activate,
            agent_mode=agent_mode,
            reply=(
                "Campaign plan approved. Reply 'activate' to publish this campaign to Meta."
            ),
            creative=state.creative,
            plan=state.plan,
            orchestrator_session_id=orch_id,
        )

    def _handle_activation(
        self, session: Dict[str, Any], message: str, owner: str
    ) -> ChatResponse:
        agent_mode = session.get("agent_mode")
        text = message.strip().lower()
        if text not in {"activate", "yes", "go", "launch", "publish"}:
            return ChatResponse(
                session_id=session["session_id"],
                phase=ChatPhase.ready_to_activate,
                agent_mode=agent_mode,
                reply="Reply 'activate' when you're ready to publish to Meta.",
                creative=self._current_creative(session),
                plan=self._current_plan(session),
                orchestrator_session_id=session["orchestrator_session_id"],
            )

        orch_id = session["orchestrator_session_id"]
        activation = self.orchestrator.activate(orch_id, owner=owner)
        session["phase"] = ChatPhase.activated
        session.pop("persisted_creative", None)
        session.pop("persisted_plan", None)
        session.pop("persisted_pdp_preview", None)

        return ChatResponse(
            session_id=session["session_id"],
            phase=ChatPhase.activated,
            agent_mode=agent_mode,
            reply=activation.message,
            creative=self._current_creative(session),
            plan=self._current_plan(session),
            activation=activation,
            orchestrator_session_id=orch_id,
        )

    def _completed_reply(self, session: Dict[str, Any]) -> str:
        if session["phase"] == ChatPhase.activated:
            return "This campaign session is already activated in Meta."
        mode = session.get("agent_mode")
        if mode == AgentMode.creative:
            return (
                "Creative session complete. Switch to **Campaign Planner** in the sidebar "
                "or type `Campaign Planner` to plan your campaign."
            )
        if mode == AgentMode.planner:
            return (
                "Planning session complete. Switch to **Creative Agent** in the sidebar "
                "or type `Creative Agent` to build hero creatives."
            )
        return (
            "Session complete. Use the sidebar to pick **Creative Agent** or "
            "**Campaign Planner**, or type their names in chat."
        )

    def _maybe_set_ready_to_activate(
        self, session: Dict[str, Any], state: Any
    ) -> None:
        if (
            state.creative
            and state.creative.status == CreativeStatus.approved
            and state.plan
            and state.plan.status == CampaignPlanStatus.approved
        ):
            session["phase"] = ChatPhase.ready_to_activate

    def _snapshot_artifacts(self, session: Dict[str, Any]) -> None:
        creative = self._current_creative(session)
        plan = self._current_plan(session)
        preview = self._pdp_preview_from_session(session)
        if creative:
            session["persisted_creative"] = creative.model_dump(mode="json")
        if plan:
            session["persisted_plan"] = plan.model_dump(mode="json")
        if preview:
            session["persisted_pdp_preview"] = preview.model_dump(mode="json")

    def _resolve_creative(self, session: Dict[str, Any]) -> Optional[CreativeDraft]:
        creative = self._current_creative(session)
        if creative:
            return creative
        data = session.get("persisted_creative")
        if data:
            return CreativeDraft.model_validate(data)
        return None

    def _resolve_plan(self, session: Dict[str, Any]) -> Optional[CampaignPlan]:
        plan = self._current_plan(session)
        if plan:
            return plan
        data = session.get("persisted_plan")
        if data:
            return CampaignPlan.model_validate(data)
        return None

    def _resolve_pdp_preview(self, session: Dict[str, Any]) -> Optional[PdpPreview]:
        preview = self._pdp_preview_from_session(session)
        if preview:
            return preview
        data = session.get("persisted_pdp_preview")
        if data:
            return PdpPreview.model_validate(data)
        return None

    def _meta_ready(self, owner: str) -> bool:
        creds = self.orchestrator.meta_repository.get_credentials(owner)
        return creds is not None

    def _can_publish(self, session: Dict[str, Any], owner: str) -> bool:
        if session.get("phase") == ChatPhase.activated:
            return False
        if not self._meta_ready(owner):
            return False
        orch_id = session.get("orchestrator_session_id")
        if not orch_id:
            return False
        try:
            state = self.orchestrator.get_session(orch_id)
        except HTTPException:
            return False
        if state.is_activated:
            return False
        return (
            state.creative is not None
            and state.creative.status == CreativeStatus.approved
            and state.plan is not None
            and state.plan.status == CampaignPlanStatus.approved
        )

    def _finalize_response(
        self, session: Dict[str, Any], response: ChatResponse, owner: str
    ) -> ChatResponse:
        creative = response.creative or self._resolve_creative(session)
        plan = response.plan or self._resolve_plan(session)
        preview = response.pdp_preview or self._resolve_pdp_preview(session)
        meta_ready = self._meta_ready(owner)
        can_publish = self._can_publish(session, owner)
        requires_meta = session.get("phase") == ChatPhase.awaiting_meta_selection
        return response.model_copy(
            update={
                "creative": creative,
                "plan": plan,
                "pdp_preview": preview,
                "meta_ready": meta_ready,
                "can_publish": can_publish,
                "requires_meta_selection": requires_meta,
                "orchestrator_session_id": session.get("orchestrator_session_id"),
            }
        )

    def _build_state_response(
        self, session: Dict[str, Any], owner: str
    ) -> ChatStateResponse:
        creative = self._resolve_creative(session)
        plan = self._resolve_plan(session)
        preview = self._resolve_pdp_preview(session)
        is_activated = session.get("phase") == ChatPhase.activated
        return ChatStateResponse(
            session_id=session["session_id"],
            phase=session["phase"],
            agent_mode=session.get("agent_mode"),
            pdp_preview=preview,
            creative=creative,
            plan=plan,
            orchestrator_session_id=session.get("orchestrator_session_id"),
            can_publish=self._can_publish(session, owner),
            meta_ready=self._meta_ready(owner),
            requires_meta_selection=session.get("phase")
            == ChatPhase.awaiting_meta_selection,
            is_activated=is_activated,
        )

    def _current_creative(self, session: Dict[str, Any]) -> Optional[CreativeDraft]:
        orch_id = session.get("orchestrator_session_id")
        if not orch_id:
            return None
        return self.orchestrator.get_session(orch_id).creative

    def _current_plan(self, session: Dict[str, Any]) -> Optional[CampaignPlan]:
        orch_id = session.get("orchestrator_session_id")
        if not orch_id:
            return None
        return self.orchestrator.get_session(orch_id).plan

    def _get_session(self, session_id: str) -> Dict[str, Any]:
        session = self.repository.get(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Chat session not found.")
        return session

    @staticmethod
    def _public_partial(partial: Dict[str, Any]) -> dict:
        public: dict = {}
        for key, value in partial.items():
            if hasattr(value, "value"):
                public[key] = value.value
            elif hasattr(value, "isoformat"):
                public[key] = value.isoformat()
            else:
                public[key] = value
        return public

    @staticmethod
    def _pdp_preview_from_session(session: Dict[str, Any]) -> Optional[PdpPreview]:
        meta = session.get("pdp_scrape")
        if not meta:
            return None
        return PdpPreview(
            pdp_url=meta["pdp_url"],
            product_title=meta["product_title"],
            product_price=meta["product_price"],
            extracted_image_url=meta["extracted_image_url"],
        )

    @staticmethod
    def _format_pdp_confirmation_prompt(
        preview: PdpPreview, creative_instructions: Optional[str] = None
    ) -> str:
        brief_note = ""
        if creative_instructions and creative_instructions.strip():
            brief_note = (
                f"\n\n**Your creative brief** (applied on enhance):\n"
                f"{creative_instructions.strip()}"
            )
        return (
            "I extracted this product from the PDP:\n"
            f"- Title: {preview.product_title}\n"
            f"- Price: {preview.product_price}\n"
            f"- PDP: {preview.pdp_url}\n"
            f"- Preview image: {preview.extracted_image_url}"
            f"{brief_note}\n\n"
            "Do you want to use this image? I'll remove the background and apply your "
            "formatting brief (e.g. price badge, banners).\n\n"
            "Reply **yes** to proceed, or **no** to try a different PDP URL."
        )

    @staticmethod
    def _format_hero_review_prompt(creative: Optional[CreativeDraft]) -> str:
        if not creative:
            return "Hero creative is not available yet."
        brief_line = ""
        if creative.creative_instructions and creative.creative_instructions.strip():
            brief_line = f"- Applied brief: {creative.creative_instructions.strip()}\n"
        formatted = (
            "Enhanced hero creative is ready for your review:\n"
            f"- Product: {creative.product_title}\n"
            f"- Price on image: {creative.product_price}\n"
            f"{brief_line}"
            f"- Headline: {creative.headline}\n"
            f"- Primary text: {creative.copy_primary_text}\n"
            f"- Visual style: {creative.visual_style}\n"
            f"- Hero image: {creative.enhanced_image_url or creative.image_url}\n\n"
            "Reply 'approve' to lock this as your campaign hero creative, "
            "or 'reject' with updated formatting notes."
        )
        return formatted

    @staticmethod
    def _format_creative_review_prompt(creative: Optional[CreativeDraft]) -> str:
        if not creative:
            return "Creative is not available yet."
        formatted = (
            "Creative Agent draft is ready for your review:\n"
            f"- Concept: {creative.image_concept}\n"
            f"- Visual style: {creative.visual_style}\n"
            f"- Primary text: {creative.copy_primary_text}\n"
            f"- Headline: {creative.headline}\n"
            f"- CTA: {creative.call_to_action}\n"
            f"- Image prompt: {creative.generation_prompt}\n"
        )
        if creative.image_url:
            formatted += f"- Image preview path: {creative.image_url}\n"
        formatted += "\nReply 'approve' or 'reject' with feedback."
        return formatted

    @staticmethod
    def _format_plan_review_prompt(plan: Optional[CampaignPlan]) -> str:
        if not plan:
            return "Campaign plan is not available yet."
        placements = ", ".join(plan.placements)
        return (
            "Campaign Planner Agent draft is ready for your review:\n"
            f"- Strategy: {plan.ad_set_strategy}\n"
            f"- Daily budget: {plan.daily_budget}\n"
            f"- Schedule: {plan.schedule_summary}\n"
            f"- Targeting: {plan.targeting_summary}\n"
            f"- Placements: {placements}\n"
            f"- Optimization: {plan.optimization_goal}\n\n"
            "Reply 'approve' or 'reject' with feedback."
        )
