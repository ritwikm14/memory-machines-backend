# Memory Machines – Backend Task (GCP)

This repository contains a small, production-style backend that ingests
multi-tenant logs, routes them through a managed event broker, and asynchronously
processes them into a tenant-scoped NoSQL store.

The system is built entirely on **Google Cloud Platform (GCP)** using:

- **Cloud Run** for serverless containers  
- **Cloud Pub/Sub** as the message broker  
- **Cloud Firestore (Native)** as the multi-tenant document database  

---

## 1. Problem Overview

The goal is to design a **Unified Ingestion Gateway** that can accept logs from
different clients and formats, without coupling the API to the processing logic.

**Key requirements (rephrased):**

- Single public endpoint: `POST /ingest`
- Accept:
  - JSON logs with `tenant_id`, `log_id`, `text`
  - Raw text logs with `X-Tenant-ID` header
- Normalize both formats to a common internal schema
- Be **multi-tenant**, with strict data isolation
- Use a **broker (Pub/Sub)** between ingest and processing
- Use **serverless compute (Cloud Run)** and **NoSQL (Firestore)**
- Support heavy or slow processing without blocking `/ingest`

This implementation satisfies these requirements with a clean, event-driven,
cloud-native design.

---

## 2. High-Level Architecture

**Cloud Run services**

A. **`ingest-service`** :
Front-door API that validates & normalizes logs and publishes them to Pub/Sub.

B. **`worker-service`** :
 Asynchronous worker that receives messages from Pub/Sub and write processed results to Firestore under a tenant-scoped path.

**GCP components**

- **Cloud Pub/Sub**
  - Topic: `logs-ingestion`
  - Subscription: `logs-worker-sub` (push → `worker-service`)

- **Cloud Firestore (Native mode)**
  - Collection layout:

    `tenants/{tenant_id}/processed_logs/{log_id}`

  Each tenant’s data lives in its own subtree for isolation.

### Text Diagram

```text
Client (JSON / TXT)
        |
        v
+-------------------+
|  Cloud Run        |
|  ingest-service   |
|  POST /ingest     |
+-------------------+
        |
        |  normalized message
        v
+-------------------+
|  Pub/Sub topic    |
|  logs-ingestion   |
+-------------------+
        |
        |  push subscription
        v
+-------------------+
|  Cloud Run        |
|  worker-service   |
|  POST /pubsub/push|
+-------------------+
        |
        v
+----------------------------------------------+
| Firestore                                    |
| tenants/{tenant_id}/processed_logs/{log_id} |
+----------------------------------------------+
```

## 3. Tech Stack

- **Language:** Python 3.11  
- **Framework:** FastAPI + Uvicorn  
- **Cloud platform:** Google Cloud Platform (GCP)  
- **Compute:** Cloud Run (fully managed, serverless)  
- **Messaging:** Cloud Pub/Sub  
- **Database:** Cloud Firestore (Native mode)  
- **Other:** Standard JSON handling, basic logging  

---

## 4. Project Structure

```text
memory-machines-backend/
  ingest_service/
    Dockerfile
    main.py
    requirements.txt
  worker_service/
    Dockerfile
    main.py
    requirements.txt
````

* `ingest_service/` – public HTTP API, publishes normalized messages to Pub/Sub.
* `worker_service/` – Pub/Sub push target, performs “heavy” work and writes to Firestore.

---

## 5. Services in Detail

### 5.1 Ingest Service (`ingest-service`)

**Endpoint**

* `POST /ingest` (Cloud Run public URL, unauthenticated)

**Supported inputs**

1. **JSON logs**

   * Headers:

     * `Content-Type: application/json`
   * Body:

     ```json
     {
       "tenant_id": "acme",
       "log_id": "test-001",
       "text": "This is a full pipeline test"
     }
     ```

2. **Plain-text logs**

   * Headers:

     * `Content-Type: text/plain`
     * `X-Tenant-ID: acme`
   * Body:

     ```text
     raw log line from client
     ```
   * The service generates a UUID `log_id` for the text case.

**Internal normalization**

Both input types are converted into a common internal schema:

```json
{
  "tenant_id": "acme",
  "log_id": "test-001",
  "source": "json" | "text_upload",
  "text": "..."
}
```

This normalized payload is then published to the Pub/Sub topic
**`logs-ingestion`**.

**Response**

* Returns **HTTP 202 Accepted**
* JSON body:

  ```json
  {
    "status": "accepted",
    "tenant_id": "acme",
    "log_id": "test-001",
    "source": "json"
  }
  ```

The service does **not** perform heavy processing; it stays fast and
non-blocking so it can handle high request rates and bursty traffic.

---

### 5.2 Worker Service (`worker-service`)

**Endpoint**

* `POST /pubsub/push` (Cloud Run, configured as Pub/Sub push endpoint)

**Behavior**

1. Receives Pub/Sub push messages (standard `{"message": {"data": "..."}}`).

2. Decodes the base64-encoded `message.data` payload.

3. Parses the JSON into the normalized schema.

4. Simulates CPU-heavy work by sleeping `0.05 * len(text)` seconds
   (as requested in the assignment).

5. Writes the processed log to Firestore at:

   `tenants/{tenant_id}/processed_logs/{log_id}`

   with fields such as:

   * `original_text`
   * `modified_data` (currently same as original; ready for future transforms)
   * `source`
   * `processed_at` (server timestamp)
   * `processing_delay_seconds`

6. Returns **HTTP 200** to acknowledge the message to Pub/Sub.

---

## 6. Multi-Tenancy & Isolation

Tenant isolation is achieved entirely through the Firestore document layout:

```text
tenants/
  acme/
    processed_logs/
      test-001
  beta_inc/
    processed_logs/
      abc-789
```

* Each tenant’s logs are stored under their own document (`tenants/{tenant_id}`).
* Logs are further namespaced by `log_id` inside `processed_logs`.
* This makes it straightforward to:

  * Enforce per-tenant access policies later.
  * Run analytics / exports scoped by tenant.
  * Scale to many tenants without schema changes.

---

## 7. Deployment on GCP (commands summary)

> These are the commands used during development; they can be adapted with a
> different project ID or region.

Assume:

* **Project ID:** `smart-caster-479923-p1`
* **Region:** `us-central1`

### 7.1 Enable required APIs (one-time)

```bash
gcloud services enable \
  run.googleapis.com \
  firestore.googleapis.com \
  pubsub.googleapis.com \
  cloudbuild.googleapis.com
```

### 7.2 Ingest Service (Cloud Run)

```bash
cd ingest_service

gcloud builds submit \
  --tag gcr.io/smart-caster-479923-p1/ingest-service .

gcloud run deploy ingest-service \
  --image gcr.io/smart-caster-479923-p1/ingest-service \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars PROJECT_ID=smart-caster-479923-p1,PUBSUB_TOPIC=logs-ingestion
```

Result: a public URL similar to:

```text
https://ingest-service-1028752125002.us-central1.run.app/ingest
```

### 7.3 Worker Service (Cloud Run)

```bash
cd worker_service

gcloud builds submit \
  --tag gcr.io/smart-caster-479923-p1/worker-service .

gcloud run deploy worker-service \
  --image gcr.io/smart-caster-479923-p1/worker-service \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars PROJECT_ID=smart-caster-479923-p1
```

### 7.4 Pub/Sub Topic & Subscription

* **Topic:** `logs-ingestion`
* **Subscription:** `logs-worker-sub` (push)
* **Push endpoint:**
  `https://worker-service-1028752125002.us-central1.run.app/pubsub/push`

The subscription can be created via the GCP Console UI or with `gcloud`:

```bash
gcloud pubsub topics create logs-ingestion

gcloud pubsub subscriptions create logs-worker-sub \
  --topic=logs-ingestion \
  --push-endpoint="https://worker-service-1028752125002.us-central1.run.app/pubsub/push"
```

---

## 8. How to Test End-to-End

### JSON ingest

```bash
curl -i -X POST "https://ingest-service-1028752125002.us-central1.run.app/ingest" \
  -H "Content-Type: application/json" \
  -d '{"tenant_id":"acme","log_id":"test-001","text":"This is a full pipeline test"}'
```

You should see `HTTP/2 202` and a JSON body with `"status": "accepted"`.

### Plain-text ingest

```bash
curl -i -X POST "https://ingest-service-1028752125002.us-central1.run.app/ingest" \
  -H "Content-Type: text/plain" \
  -H "X-Tenant-ID: acme" \
  --data "Hello from TXT in Cloud Run"
```

### Verify in Firestore

In the GCP Console → Firestore:

* **Collection:** `tenants`
* **Document:** `acme`
* **Subcollection:** `processed_logs`
* **Documents:**

  * `test-001` (for the JSON request)
  * a generated UUID (for the text request)

Each document contains the original text, metadata, and processing delay.

---

## 9. Crash Handling & Reliability

* The **worker-service** is invoked via Pub/Sub **push**.
* If the worker crashes, times out, or returns a non-2xx status, Pub/Sub will
  automatically **retry delivery** with exponential backoff.
* The worker uses a **stable `log_id` as the Firestore document ID**:

  `tenants/{tenant_id}/processed_logs/{log_id}`

  This makes the processing **idempotent**: the same message can be processed
  multiple times without creating duplicate records (later writes overwrite the
  same document).

This design allows the system to recover gracefully from mid-process failures
while keeping the client API (`/ingest`) fast and reliable.

---

## 10. Possible Extensions

If this were extended beyond a take-home exercise, the next steps would be:

#### A. Authentication / Authorization

- Add API keys or JWT-based auth on `/indgest`.
- Enforce tenant-scoped permissions in Firestore (e.g., each API key is bound to a single `tenant_id`).
- Optionally introduce rate limiting per tenant to protect the system from abuse.

#### B. Dead-Letter Queues

- Configure a separate Pub/Sub **dead-letter topic** for messages that repeatedly fail processing.
- Persist failed messages with error metadata for later inspection and replay.
- Add simple tooling or scripts to reprocess DLQ messages after fixes.

#### C. Structured Logging & Metrics

- Use **Cloud Logging** with structured JSON logs for ingest and worker services.
- Expose basic metrics (message throughput, failure counts, processing latency).
- Build Cloud Monitoring dashboards and alerts (e.g., high error rates, DLQ growth).

#### D. Transformations / Enrichment

- Populate `modified_data` with:
  - Redacted content (e.g., masking emails / IDs).
  - Enriched fields (e.g., log classification, tags, severity).
- Plug in lightweight NLP or rules engines for normalization and enrichment.

#### E. Additional Subscribers

- Add more Pub/Sub subscribers for:
  - Analytics pipelines (BigQuery, Dataflow).
  - Real-time alerting (Slack / email / webhook).
  - Search indexing (e.g., pushing to a search service).
- Keep the ingest API unchanged while evolving downstream consumers independently.






