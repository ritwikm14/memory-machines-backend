import os
import json
import uuid

from fastapi import FastAPI, Request, Header, HTTPException
from fastapi.responses import JSONResponse
from google.cloud import pubsub_v1

# Read config from env (we'll set these in Cloud Run)
PROJECT_ID = os.getenv("PROJECT_ID")
TOPIC_ID = os.getenv("PUBSUB_TOPIC", "logs-ingestion")

if not PROJECT_ID:
    # This is fine locally; in Cloud Run we'll always set it
    print("WARNING: PROJECT_ID env var is not set. Pub/Sub may not work locally.")

publisher = pubsub_v1.PublisherClient()
topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID) if PROJECT_ID else None

app = FastAPI()

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.post("/ingest", status_code=202)
async def ingest(
    request: Request,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    x_log_id: str | None = Header(default=None, alias="X-Log-ID"),
):
    """
    Unified ingestion endpoint:

    - JSON:
      Content-Type: application/json
      body: { "tenant_id": "...", "log_id": "...", "text": "..." }

    - Text:
      Content-Type: text/plain
      headers: X-Tenant-ID: <tenant>
               X-Log-ID: <optional>
      body: raw text
    """

    # Normalize content-type (ignore charset, etc.)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()

    if content_type == "application/json":
        body = await request.json()
        tenant_id = body.get("tenant_id")
        log_id = body.get("log_id")
        text = body.get("text")
        source = "json"

        if not tenant_id or not log_id or not text:
            raise HTTPException(
                status_code=400,
                detail="JSON body must include 'tenant_id', 'log_id', and 'text'.",
            )

    elif content_type == "text/plain":
        if not x_tenant_id:
            raise HTTPException(
                status_code=400,
                detail="Header 'X-Tenant-ID' is required for text/plain requests.",
            )

        tenant_id = x_tenant_id
        log_id = x_log_id or str(uuid.uuid4())
        raw_body = await request.body()
        try:
            text = raw_body.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail="Request body must be valid UTF-8 text.",
            )
        source = "text_upload"

    else:
        # Unsupported media type
        raise HTTPException(
            status_code=415,
            detail="Unsupported Content-Type. Use application/json or text/plain.",
        )

    # Build normalized message
    message = {
        "tenant_id": tenant_id,
        "log_id": log_id,
        "source": source,
        "text": text,
    }

    # Publish to Pub/Sub (fire-and-forget to keep /ingest fast)
    if topic_path:
        data = json.dumps(message).encode("utf-8")
        try:
            future = publisher.publish(topic_path, data)
            # We don't wait on future.result() to keep endpoint responsive
        except Exception as e:
            # For robustness, you can log this, but don't block
            raise HTTPException(status_code=500, detail=f"Failed to publish message: {e}")

    return JSONResponse(
        status_code=202,
        content={
            "status": "accepted",
            "tenant_id": tenant_id,
            "log_id": log_id,
            "source": source,
        },
    )
