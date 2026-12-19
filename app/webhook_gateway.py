
"""Exposes only the webhook endpoint for external testing."""

import httpx

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response


app = FastAPI(
    title="Webhook Gateway",
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)

BACKEND_URL = (
    "http://127.0.0.1:8000/api/v1/webhooks/razorpay"
)

MAX_BODY_SIZE = 1024 * 1024


@app.post("/api/v1/webhooks/razorpay")
async def forward_webhook(request: Request):

    # Limit the incoming payload size.
    body = bytearray()

    async for chunk in request.stream():

        if len(body) + len(chunk) > MAX_BODY_SIZE:
            return JSONResponse(
                status_code=413,
                content={"message": "Payload too large."}
            )

        body.extend(chunk)

    # Forward only the required webhook headers.
    headers = {
        "Content-Type": "application/json"
    }

    for name in (
        "X-Razorpay-Signature",
        "X-Razorpay-Event-Id"
    ):
        value = request.headers.get(name)

        if value is not None:
            headers[name] = value

    try:

        async with httpx.AsyncClient(
            timeout=3.0,
            trust_env=False
        ) as client:

            response = await client.post(
                BACKEND_URL,
                content=bytes(body),
                headers=headers
            )

        return Response(
            content=response.content,
            status_code=response.status_code,
            media_type="application/json"
        )

    except httpx.TimeoutException:

        return JSONResponse(
            status_code=504,
            content={"message": "Backend timeout."}
        )

    except httpx.RequestError:

        return JSONResponse(
            status_code=502,
            content={"message": "Backend unavailable."}
        )
