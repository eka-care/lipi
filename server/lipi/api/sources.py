from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, ValidationError

from lipi.api.discovery import to_discovery
from lipi.core import errors
from lipi.core.errors import LipiError
from lipi.store import sessions, sources
from lipi.store.sessions import Session
from lipi.store.sources import Source

router = APIRouter(prefix="/v1/sessions/{session_id}/sources")


class AudioSourceCreate(BaseModel):
    input: str = "chunked"
    format: str
    language_hints: list[str] = []
    stt_model: str | None = None
    transports: list[str] = Field(default=["put"], min_length=1)


def to_source(row: Source, base_url: str) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "status": row.status,
        "created_at": row.created_at,
        "input": row.input,
        "format": row.format,
        "language_hints": row.language_hints,
        "stt_model": row.stt_model,
        "recording_started_at": row.recording_started_at,
        "recording_ended_at": row.recording_ended_at,
        "completed_at": row.completed_at,
        "chunks": {"received": [], "expected": row.chunks_expected, "transcribed": 0},
        "warnings": row.warnings,
        "failure": row.failure,
        "cancel_reason": row.cancel_reason,
        "transport": _transport(row, base_url),
    }


def _transport(row: Source, base_url: str) -> dict | None:
    # protocol §6.7: present while created or recording; null after
    if row.status not in ("created", "recording"):
        return None
    source_url = f"{base_url}/v1/sessions/{row.session_id}/sources/{row.id}"
    if row.input == "file":
        return {"kind": "put", "url": f"{source_url}/file"}
    return {"kind": "put", "url_template": f"{source_url}/chunks/{{n}}"}


async def _session(session_id: str) -> Session:
    row = await sessions.get(session_id)
    if row is None:
        raise LipiError("session_not_found", 404, f"There is no session {session_id}.")
    return row


def _stt_model(body: AudioSourceCreate, discovery: dict) -> str:
    """Check the audio request against discovery (protocol §6.6) and return the model to use."""

    audio = discovery["capabilities"]["sources"]["kinds"]["audio"]

    if body.input not in audio["input"]:
        raise LipiError("invalid_source", 400, f"input must be one of {audio['input']}.")
    if body.format not in audio["formats"]:
        raise LipiError("invalid_source", 400, f"format must be one of {audio['formats']}.")
    unknown = [hint for hint in body.language_hints if hint not in discovery["languages"]["supported"]]
    if unknown:
        raise LipiError("invalid_source", 400, f"These language hints are not supported: {unknown}.")

    models = discovery["models"]["stt"]

    if body.stt_model is not None and body.stt_model not in [model["id"] for model in models]:
        raise LipiError(
            "invalid_source",
            400,
            f"stt_model {body.stt_model} is not offered by this service.",
        )
    if "put" not in body.transports:
        raise LipiError(
            "invalid_source",
            400,
            "transports must include put; this service offers no other.",
        )

    return body.stt_model or next(model["id"] for model in models if model.get("default"))


@router.post("", status_code=201)
async def add_source(session_id: str, payload: dict, request: Request) -> dict:
    session = await _session(session_id)
    if session.status == "archived":
        raise LipiError(
            "invalid_state",
            409,
            "The session is archived; no sources can be added to it.",
        )

    discovery = to_discovery(request.app.state.config)

    kind = payload.get("kind")
    if not isinstance(kind, str):
        raise LipiError("invalid_source", 400, "kind is required and must be a string.")
    if kind not in discovery["capabilities"]["sources"]["kinds"]:
        raise LipiError("kind_not_supported", 400, f"This service does not accept {kind} sources.")

    try:
        body = AudioSourceCreate.model_validate(payload)
    except ValidationError as exc:
        # protocol §6.10: a malformed source request is invalid_source (decision 26)
        raise LipiError("invalid_source", 400, errors.describe(exc.errors())) from None

    stt_model = _stt_model(body, discovery)
    audio_count, total = await sources.count_for_session(session_id)
    limits = discovery["capabilities"]["sources"]
    if audio_count >= limits["kinds"]["audio"]["max"] or total >= limits["max_per_session"]:
        raise LipiError(
            "source_limit_reached",
            400,
            "The session already holds as many sources as allowed.",
        )

    row = await sources.insert_audio(session_id, body.input, body.format, body.language_hints, stt_model)

    return to_source(row, request.app.state.config.base_url)


@router.get("")
async def list_sources(session_id: str, request: Request) -> dict:
    await _session(session_id)
    rows = await sources.list_for_session(session_id)
    return {"sources": [to_source(row, request.app.state.config.base_url) for row in rows]}


@router.get("/{source_id}")
async def get_source(session_id: str, source_id: str, request: Request) -> dict:
    await _session(session_id)
    row = await sources.get(session_id, source_id)
    if row is None:
        raise LipiError(
            "source_not_found",
            404,
            f"There is no source {source_id} in session {session_id}.",
        )
    return to_source(row, request.app.state.config.base_url)
