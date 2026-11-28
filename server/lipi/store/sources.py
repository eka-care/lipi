from dataclasses import dataclass
from datetime import datetime

from lipi.core import db
from lipi.core.ids import new_id


@dataclass
class Source:
    id: str
    session_id: str
    kind: str
    status: str
    created_at: datetime
    input: str | None
    format: str | None
    language_hints: list[str]
    stt_model: str | None
    recording_started_at: datetime | None
    recording_ended_at: datetime | None
    completed_at: datetime | None
    chunks_expected: int | None
    warnings: list[dict]
    failure: dict | None
    cancel_reason: str | None
    transcript_language: str | None
    transcript_duration_ms: int | None
    transcript_created_at: datetime | None


async def insert_audio(session_id: str, input: str, format: str, language_hints: list[str], stt_model: str) -> Source:
    row = await db.fetchrow(
        """
        INSERT INTO sources (id, session_id, kind, status, input, format, language_hints, stt_model)
        VALUES ($1, $2, 'audio', 'created', $3, $4, $5, $6)
        RETURNING *
        """,
        new_id(),
        session_id,
        input,
        format,
        language_hints,
        stt_model,
    )
    return Source(**row)


async def get(session_id: str, source_id: str) -> Source | None:
    row = await db.fetchrow("SELECT * FROM sources WHERE session_id = $1 AND id = $2", session_id, source_id)
    if row is None:
        return None
    return Source(**row)


async def list_for_session(session_id: str) -> list[Source]:
    rows = await db.fetch("SELECT * FROM sources WHERE session_id = $1 ORDER BY created_at, id", session_id)
    return [Source(**row) for row in rows]


async def count_for_session(session_id: str) -> tuple[int, int]:
    """How many audio sources, and how many sources of any kind, the session holds."""
    row = await db.fetchrow(
        "SELECT count(*) FILTER (WHERE kind = 'audio') AS audio, count(*) AS total FROM sources WHERE session_id = $1",
        session_id,
    )
    return row["audio"], row["total"]
