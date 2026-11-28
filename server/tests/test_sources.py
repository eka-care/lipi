import httpx
from helpers import assert_matches, matches

WEBM = "audio/webm;codecs=opus"
UNKNOWN_ID = "01J9ZM1A2B3C4D5E6F7G8H9J0K"


def sources_path(session: dict) -> str:
    return f"/v1/sessions/{session['id']}/sources"


def assert_refused(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert_matches(response, "11-error")
    assert response.json()["error"]["code"] == code


async def test_add_audio_source_answers_201_created_with_put_transport(
    client: httpx.AsyncClient, session: dict
) -> None:
    """protocol §6.5: 201, source in created with a transport; no audio bytes in this request"""
    body = {
        "kind": "audio",
        "input": "chunked",
        "format": WEBM,
        "language_hints": ["hi", "en"],
    }
    response = await client.post(sources_path(session), json=body)
    assert response.status_code == 201
    assert_matches(response, "06-source")
    source = response.json()
    assert source["status"] == "created"
    assert source["chunks"] == {"received": [], "expected": None, "transcribed": 0}
    assert source["transport"] == {
        "kind": "put",
        "url_template": f"http://test/v1/sessions/{session['id']}/sources/{source['id']}/chunks/{{n}}",
    }


async def test_add_audio_source_with_input_file_gets_a_put_url(client: httpx.AsyncClient, session: dict) -> None:
    """protocol §6.9: put carries url_template (chunked) or url (file)"""
    response = await client.post(sources_path(session), json={"kind": "audio", "input": "file", "format": WEBM})
    assert_matches(response, "06-source")
    source = response.json()
    assert source["transport"] == {
        "kind": "put",
        "url": f"http://test/v1/sessions/{session['id']}/sources/{source['id']}/file",
    }


async def test_add_audio_source_without_stt_model_uses_the_default(client: httpx.AsyncClient, session: dict) -> None:
    """protocol §6.7 stt_model: default is the one marked default"""
    response = await client.post(sources_path(session), json={"kind": "audio", "format": WEBM})
    assert_matches(response, "06-source")
    assert response.json()["stt_model"] == "stt-a"


async def test_add_source_of_unlisted_kind_answers_kind_not_supported(client: httpx.AsyncClient, session: dict) -> None:
    """protocol §6.5: 400 kind_not_supported for a kind not in discovery"""
    response = await client.post(sources_path(session), json={"kind": "text", "text": "a note"})
    assert_refused(response, 400, "kind_not_supported")


async def test_add_audio_source_without_format_answers_invalid_source(client: httpx.AsyncClient, session: dict) -> None:
    """protocol §6.10 invalid_source: malformed source request (format is required for audio)"""
    response = await client.post(sources_path(session), json={"kind": "audio"})
    assert_refused(response, 400, "invalid_source")


async def test_add_audio_source_with_format_not_in_discovery_answers_invalid_source(
    client: httpx.AsyncClient, session: dict
) -> None:
    """protocol §6.10 invalid_source: format not in discovery"""
    response = await client.post(sources_path(session), json={"kind": "audio", "format": "audio/flac"})
    assert_refused(response, 400, "invalid_source")


async def test_add_audio_source_with_language_hint_not_in_discovery_answers_invalid_source(
    client: httpx.AsyncClient, session: dict
) -> None:
    """protocol §6.10 invalid_source: language_hint not in discovery"""
    body = {"kind": "audio", "format": WEBM, "language_hints": ["ta"]}
    response = await client.post(sources_path(session), json=body)
    assert_refused(response, 400, "invalid_source")


async def test_add_audio_source_with_stt_model_not_in_discovery_answers_invalid_source(
    client: httpx.AsyncClient, session: dict
) -> None:
    """protocol §6.10 invalid_source: stt_model not in discovery"""
    body = {"kind": "audio", "format": WEBM, "stt_model": "no-such-model"}
    response = await client.post(sources_path(session), json=body)
    assert_refused(response, 400, "invalid_source")


async def test_add_audio_source_without_put_transport_answers_invalid_source(
    client: httpx.AsyncClient, session: dict
) -> None:
    """protocol §6.10 invalid_source: transports without a kind the service offers"""
    body = {"kind": "audio", "format": WEBM, "transports": ["post-form"]}
    response = await client.post(sources_path(session), json=body)
    assert_refused(response, 400, "invalid_source")


async def test_add_audio_source_over_the_audio_limit_answers_source_limit_reached(
    client: httpx.AsyncClient, session: dict
) -> None:
    """protocol §6.5: 400 source_limit_reached when the session holds the maximum for that kind"""
    body = {"kind": "audio", "format": WEBM}
    for _ in range(3):
        assert (await client.post(sources_path(session), json=body)).status_code == 201
    response = await client.post(sources_path(session), json=body)
    assert_refused(response, 400, "source_limit_reached")


async def test_add_source_to_unknown_session_answers_session_not_found(
    client: httpx.AsyncClient,
) -> None:
    """protocol §6.10 session_not_found: unknown id"""
    response = await client.post(f"/v1/sessions/{UNKNOWN_ID}/sources", json={"kind": "audio", "format": WEBM})
    assert_refused(response, 404, "session_not_found")


async def test_list_sources_returns_them_in_creation_order(client: httpx.AsyncClient, session: dict) -> None:
    """protocol §6.2 sources: every source in the session, in creation order"""
    created = [
        (await client.post(sources_path(session), json={"kind": "audio", "format": WEBM})).json() for _ in range(3)
    ]
    response = await client.get(sources_path(session))
    assert response.status_code == 200
    listed = response.json()["sources"]
    for source in listed:
        matches(source, "06-source")
    assert [source["id"] for source in listed] == [source["id"] for source in created]


async def test_get_source_returns_the_source(client: httpx.AsyncClient, session: dict, audio_source: dict) -> None:
    """protocol §6.5: GET /v1/sessions/{id}/sources/{sid}"""
    response = await client.get(f"{sources_path(session)}/{audio_source['id']}")
    assert response.status_code == 200
    assert_matches(response, "06-source")
    assert response.json() == audio_source


async def test_get_unknown_source_answers_source_not_found(client: httpx.AsyncClient, session: dict) -> None:
    """protocol §6.10 source_not_found: unknown id"""
    response = await client.get(f"{sources_path(session)}/{UNKNOWN_ID}")
    assert_refused(response, 404, "source_not_found")


async def test_session_lists_its_sources(client: httpx.AsyncClient, session: dict, audio_source: dict) -> None:
    """protocol §6.2: the session carries every source in the session"""
    response = await client.get(f"/v1/sessions/{session['id']}")
    assert_matches(response, "06-session")
    assert response.json()["sources"] == [audio_source]
