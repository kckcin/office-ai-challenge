import uuid
from datetime import datetime, timezone

from fastapi import HTTPException

from src.agents.creative_agent import CreativeAgent
from src.agents.planner_agent import CampaignPlannerAgent
from src.config import get_settings
from src.models import (
    ActivationResponse,
    ApprovalRequest,
    CampaignBrief,
    CampaignPlan,
    CampaignPlanStatus,
    CreativeDraft,
    CreativeStatus,
    SessionState,
    StartSessionResponse,
)
from src.repositories.meta_repository import MetaRepository
from src.repositories.session_repository import SessionRepository
from src.services.meta_client import MetaApiError, MetaClient, MetaPartialActivationError
from src.services.meta_error_help import format_meta_activation_error
from src.services.meta_targeting import validate_brief_for_meta


class CampaignOrchestrator:
    def __init__(
        self,
        repository: SessionRepository,
        meta_repository: MetaRepository,
    ) -> None:
        self.repository = repository
        self.meta_repository = meta_repository
        self.creative_agent = CreativeAgent()
        self.planner_agent = CampaignPlannerAgent()
        self.meta_client = MetaClient()
        self.settings = get_settings()

    def init_brief_session(self, brief: CampaignBrief, owner: str = "anonymous") -> str:
        session_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        state = SessionState(
            session_id=session_id,
            brief=brief,
            creative=None,
            plan=None,
            created_at=now,
            updated_at=now,
        )
        self.repository.save(state, owner=owner)
        return session_id

    def save_hero_creative(
        self,
        session_id: str,
        creative: CreativeDraft,
        owner: str = "anonymous",
    ) -> CreativeDraft:
        session = self._get_session(session_id)
        session.creative = creative
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return creative

    def approve_hero_creative(
        self,
        session_id: str,
        request: ApprovalRequest,
        owner: str = "anonymous",
    ) -> SessionState:
        session = self._get_session(session_id)
        if not session.creative:
            raise HTTPException(status_code=400, detail="No hero creative found.")

        if request.approved:
            session.creative.status = CreativeStatus.approved
            session.creative.hero_ready = True
        else:
            session.creative.status = CreativeStatus.rejected

        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session

    def regenerate_hero_from_pdp(
        self,
        session_id: str,
        image_bytes: bytes,
        price_text: str,
        enhanced_url: str,
        owner: str = "anonymous",
    ) -> CreativeDraft:
        session = self._get_session(session_id)
        if not session.creative:
            raise HTTPException(status_code=400, detail="No hero creative to revise.")
        session.creative.image_url = enhanced_url
        session.creative.enhanced_image_url = enhanced_url
        session.creative.status = CreativeStatus.draft
        session.creative.hero_ready = False
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session.creative

    def start_creative_session(
        self, brief: CampaignBrief, owner: str = "anonymous"
    ) -> StartSessionResponse:
        session_id = str(uuid.uuid4())
        creative_id = f"cr_{uuid.uuid4().hex[:8]}"
        now = datetime.now(timezone.utc)

        creative = self.creative_agent.generate_creative(brief, creative_id)
        state = SessionState(
            session_id=session_id,
            brief=brief,
            creative=creative,
            created_at=now,
            updated_at=now,
        )
        self.repository.save(state, owner=owner)
        return StartSessionResponse(session_id=session_id, creative=creative)

    def start_plan_session(
        self, brief: CampaignBrief, owner: str = "anonymous"
    ) -> StartSessionResponse:
        session_id = str(uuid.uuid4())
        plan_id = f"pl_{uuid.uuid4().hex[:8]}"
        now = datetime.now(timezone.utc)

        plan = self.planner_agent.generate_plan(brief, plan_id)
        state = SessionState(
            session_id=session_id,
            brief=brief,
            plan=plan,
            created_at=now,
            updated_at=now,
        )
        self.repository.save(state, owner=owner)
        return StartSessionResponse(session_id=session_id, plan=plan)

    def attach_plan_to_session(
        self,
        session_id: str,
        brief: CampaignBrief,
        owner: str = "anonymous",
    ) -> StartSessionResponse:
        session = self._get_session(session_id)
        session.brief = brief
        plan_id = f"pl_{uuid.uuid4().hex[:8]}"
        session.plan = self.planner_agent.generate_plan(brief, plan_id)
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return StartSessionResponse(
            session_id=session_id,
            plan=session.plan,
            creative=session.creative,
        )

    def ensure_orchestrator_session(
        self,
        brief: CampaignBrief,
        existing_session_id: Optional[str],
        owner: str = "anonymous",
    ) -> str:
        if existing_session_id:
            try:
                self.update_brief(existing_session_id, brief, owner=owner)
                return existing_session_id
            except HTTPException:
                pass
        return self.init_brief_session(brief, owner=owner)

    def start_session(self, brief: CampaignBrief, owner: str = "anonymous") -> StartSessionResponse:
        """Full flow: creative first (legacy / REST)."""
        return self.start_creative_session(brief, owner=owner)

    def approve_creative(
        self,
        session_id: str,
        request: ApprovalRequest,
        owner: str = "anonymous",
        *,
        generate_plan: bool = True,
    ) -> SessionState:
        session = self._get_session(session_id)
        if not session.creative:
            raise HTTPException(status_code=400, detail="No creative found for session.")

        if request.approved:
            session.creative.status = CreativeStatus.approved
            if generate_plan:
                plan_id = f"pl_{uuid.uuid4().hex[:8]}"
                session.plan = self.planner_agent.generate_plan(session.brief, plan_id)
        else:
            session.creative.status = CreativeStatus.rejected
            if request.feedback:
                session.creative.image_concept += f" | Feedback: {request.feedback}"

        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session

    def regenerate_creative(
        self, session_id: str, feedback: str, owner: str = "anonymous"
    ) -> CreativeDraft:
        session = self._get_session(session_id)
        creative_id = f"cr_{uuid.uuid4().hex[:8]}"
        session.creative = self.creative_agent.generate_creative(
            session.brief, creative_id, feedback=feedback
        )
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session.creative

    def approve_plan(
        self,
        session_id: str,
        request: ApprovalRequest,
        owner: str = "anonymous",
        *,
        require_creative: bool = True,
    ) -> SessionState:
        session = self._get_session(session_id)
        if not session.plan:
            raise HTTPException(status_code=400, detail="No campaign plan found for session.")
        if require_creative and (
            not session.creative or session.creative.status != CreativeStatus.approved
        ):
            raise HTTPException(
                status_code=400,
                detail="Creative must be approved before plan approval.",
            )

        session.plan.status = (
            CampaignPlanStatus.approved if request.approved else CampaignPlanStatus.rejected
        )
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session

    def regenerate_plan(
        self,
        session_id: str,
        feedback: str,
        owner: str = "anonymous",
        *,
        require_creative: bool = True,
    ) -> CampaignPlan:
        session = self._get_session(session_id)
        if require_creative and (
            not session.creative or session.creative.status != CreativeStatus.approved
        ):
            raise HTTPException(
                status_code=400,
                detail="Creative must be approved before revising the plan.",
            )
        plan_id = f"pl_{uuid.uuid4().hex[:8]}"
        session.plan = self.planner_agent.generate_plan(
            session.brief, plan_id, feedback=feedback
        )
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session.plan

    def activate(self, session_id: str, owner: str = "anonymous") -> ActivationResponse:
        session = self._get_session(session_id)
        meta_err = validate_brief_for_meta(session.brief)
        if meta_err:
            raise HTTPException(status_code=400, detail=f"Meta targeting invalid: {meta_err}")

        if not session.creative or session.creative.status != CreativeStatus.approved:
            raise HTTPException(status_code=400, detail="Creative not approved.")
        if not session.plan or session.plan.status != CampaignPlanStatus.approved:
            raise HTTPException(status_code=400, detail="Campaign plan not approved.")
        if session.is_activated:
            return ActivationResponse(
                success=True,
                external_campaign_id=None,
                integration_mode="stub",
                message="Campaign already activated for this session.",
            )

        credentials = self.meta_repository.get_credentials(owner)
        env_credentials = self.meta_client.credentials_from_env()
        active_credentials = credentials or env_credentials

        try:
            result = self.meta_client.activate_campaign(
                session.brief,
                session.creative,
                session.plan,
                credentials=active_credentials,
                resume=session.meta_publish_progress,
            )
        except MetaPartialActivationError as exc:
            session.meta_publish_progress = exc.progress
            session.updated_at = datetime.now(timezone.utc)
            self.repository.save(session, owner=owner)
            detail = format_meta_activation_error(
                str(exc),
                exc.details or {},
                progress=exc.progress,
                failed_step=exc.failed_step,
            )
            raise HTTPException(
                status_code=502,
                detail=f"Meta activation failed: {detail}",
            ) from exc
        except MetaApiError as exc:
            detail = format_meta_activation_error(str(exc), exc.details or {})
            raise HTTPException(
                status_code=502,
                detail=f"Meta activation failed: {detail}",
            ) from exc

        session.is_activated = True
        session.meta_publish_progress = None
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)

        if result.integration_mode == "live":
            message = (
                "Campaign published to Meta successfully. "
                f"Campaign ID: {result.campaign_id} (status: {self.settings.meta_campaign_status})."
            )
        else:
            message = (
                "Campaign activation simulated. Connect Meta via the UI "
                "(Meta login + ad account selection) or set META_* env vars for live mode."
            )

        return ActivationResponse(
            success=True,
            external_campaign_id=result.campaign_id,
            ad_set_id=result.ad_set_id,
            ad_id=result.ad_id,
            ad_creative_id=result.ad_creative_id,
            integration_mode=result.integration_mode,
            message=message,
        )

    def update_brief(
        self, session_id: str, brief: CampaignBrief, owner: str = "anonymous"
    ) -> SessionState:
        session = self._get_session(session_id)
        session.brief = brief
        session.updated_at = datetime.now(timezone.utc)
        self.repository.save(session, owner=owner)
        return session

    def get_session(self, session_id: str) -> SessionState:
        return self._get_session(session_id)

    def _get_session(self, session_id: str) -> SessionState:
        session = self.repository.get(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found.")
        return session
