# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace

import httpx
from openai import AsyncOpenAI
import pytest

from noa_trip_planner import api


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "body", "expected_status", "code"), [
    (403, "blocked by enforcement\n", 403, "enforcement_denied"),
    (403, "blocked: enforcement unavailable\n", 503, "enforcement_unavailable"),
    (503, "enforcement unavailable\n", 503, "enforcement_unavailable"),
    (403, '{"error":{"message":"Invalid provider key"}}', 500, None),
    (403, "provider says: blocked by enforcement", 500, None),
    (401, "blocked by enforcement", 500, None),
    (503, "Provider unavailable", 500, None),
])
async def test_ask_translates_only_known_proxy_model_failures(
    monkeypatch, status, body, expected_status, code,
):
    calls = []

    async def upstream(request):
        calls.append(request.url.path)
        return httpx.Response(status, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        async with AsyncOpenAI(api_key="fixture-key", base_url="https://model.test/v1",
                               http_client=http, max_retries=0) as llm:
            async def ask(*args, **kwargs):
                return await llm.chat.completions.create(
                    model="fixture", messages=[{"role": "user", "content": "Trip?"}],
                )

            monkeypatch.setattr(api, "ask_question", ask)
            app = api.create_app()
            app.state.runtime = SimpleNamespace(ready=True, require_messenger=lambda: None)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://noa.test",
            ) as client:
                response = await client.post("/ask", json={"question": "Trip?"})

    assert calls == ["/v1/chat/completions"]
    assert response.status_code == expected_status
    if code:
        assert response.json()["detail"]["code"] == code
        assert set(response.json()["detail"]) == {"code", "message"}
    else:
        assert response.text == "Internal Server Error"
    assert "fixture-key" not in response.text
    assert "Invalid provider key" not in response.text


@pytest.mark.asyncio
async def test_ask_success_is_unchanged(monkeypatch):
    result = {"final_answer": "Train at 09:00", "communication_chain": []}

    async def ask(*args, **kwargs):
        return result

    monkeypatch.setattr(api, "ask_question", ask)
    app = api.create_app()
    app.state.runtime = SimpleNamespace(ready=True, require_messenger=lambda: None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://noa.test") as client:
        response = await client.post("/ask", json={"question": "Trip?"})
    assert response.status_code == 200
    assert response.json() == result
