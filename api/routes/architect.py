"""Guided AI Voice Agent Architect: questions -> requirements summary -> build."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.billing.gate import require_billing_active
from api.db.models import UserModel
from api.routes import workflow as workflow_routes
from api.services.architect import blueprint as bp
from api.services.architect.catalog import CHIPS, LANGUAGES
from api.services.architect.questions import ArchitectError, build_questions
from api.services.architect.summary import build_summary
from api.services.auth.depends import get_user

router = APIRouter(prefix="/architect", tags=["architect"])


class AnswerBody(BaseModel):
    option_id: str | None = Field(default=None, max_length=40)
    custom: str | None = Field(default=None, max_length=300)


class ArchitectRequest(BaseModel):
    prompt: str = Field(max_length=600)
    language: str = Field(max_length=20)
    industry: str | None = Field(default=None, max_length=30)
    answers: dict[str, AnswerBody] = Field(default_factory=dict, max_length=8)
    agent_name: str | None = Field(default=None, max_length=30)
    revision_notes: str | None = Field(default=None, max_length=500)

    def raw_answers(self) -> dict:
        return {k: v.model_dump() for k, v in self.answers.items()}


def _bad(exc: ArchitectError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/options")
async def options(_: UserModel = Depends(get_user)):
    return {"languages": LANGUAGES, "chips": CHIPS}


@router.post("/questions")
async def questions(body: ArchitectRequest, _: UserModel = Depends(get_user)):
    try:
        return build_questions(body.prompt, body.language, body.industry)
    except ArchitectError as exc:
        raise _bad(exc) from exc


@router.post("/summary")
async def summary(body: ArchitectRequest, _: UserModel = Depends(get_user)):
    try:
        return build_summary(body.prompt, body.language, body.industry, body.raw_answers(), body.revision_notes)
    except ArchitectError as exc:
        raise _bad(exc) from exc


@router.post("/build", dependencies=[Depends(require_billing_active)])
async def build(body: ArchitectRequest, user: UserModel = Depends(get_user)):
    """Creates the workflow through the normal create route (same validation, triggers, tenancy)."""
    try:
        blueprint = bp.build_blueprint(
            prompt=body.prompt, language_id=body.language, industry=body.industry, answers=body.raw_answers(),
            agent_name=body.agent_name, revision_notes=body.revision_notes,
        )
    except ArchitectError as exc:
        raise _bad(exc) from exc
    created = await workflow_routes.create_workflow(
        workflow_routes.CreateWorkflowRequest(name=blueprint["name"], workflow_definition=blueprint["definition"]),
        user,
    )
    workflow_id = created["id"] if isinstance(created, dict) else created.id
    return {
        "workflow_id": workflow_id, "name": blueprint["name"], "breakdown": blueprint["breakdown"],
        "languages": blueprint["languages"], "direction": blueprint["direction"],
        "still_to_configure": bp.still_to_configure(workflow_id, blueprint["direction"]),
    }
