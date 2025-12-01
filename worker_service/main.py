import os
import json
import base64
import time
from datetime import datetime, timezone

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from google.cloud import firestore

PROJECT_ID = os.getenv("PROJECT_ID")

if not PROJECT_ID:
    print("WARNING: PROJECT_ID not set. Firestore will use default project if available.")

db = firestore.Client(project=PROJECT_ID)

app = FastAPI()


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/pubsub/push")
async def pubsub_push(request: Request):
    """
    Pub/Sub push endpoint.
    Expects JSON body with { "message": { "data": "<base64-json>" } }.
    """
    envelope = await request.json()

    if "message" not in envelope:
        raise HTTPException(status_code=400, detail="Invalid Pub/Sub message format: no 'message' field.")

    message = envelope["message"]
    data_b64 = message.get("data")

    if not data_b64:
        raise HTTPException(status_code=400, detail="Invalid Pub/Sub message format: no 'data' field.")

    try:
        payload_bytes = base64.b64decode(data_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to decode Pub/Sub data: {e}")

    tenant_id = payload.get("tenant_id")
    log_id = payload.get("log_id")
    source = payload.get("source")
    text = payload.get("text")

    if not tenant_id or not log_id or text is None:
        raise HTTPException(
            status_code=400,
            detail="Payload must include 'tenant_id', 'log_id', and 'text'.",
        )

    # Simulate heavy processing: 0.05 seconds per character of text
    delay = 0.05 * len(text)
    time.sleep(delay)

    # Prepare Firestore document
    doc_data = {
        "source": source,
        "original_text": text,
        "modified_data": text,  # you could redact/transform later if you want
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "processing_delay_seconds": delay,
    }

    # Multi-tenant path: tenants/{tenant_id}/processed_logs/{log_id}
    doc_ref = (
        db.collection("tenants")
        .document(tenant_id)
        .collection("processed_logs")
        .document(log_id)
    )
    doc_ref.set(doc_data)

    # Returning 200 acknowledges the Pub/Sub message
    return JSONResponse(status_code=200, content={"status": "processed"})
