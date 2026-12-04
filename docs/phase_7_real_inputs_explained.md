# Phase 7 Explained: Real External PDFs, Outside Letters/Emails & Pasted Text Testing

## 1. Honest Current State vs What We Are Adding

### What Already Works Today
- **Pasting external text (Wikipedia, letters, emails)** into the **External Untrusted Data** box works in the API, and **all 3 security layers** (`InputScanner`, `ToolGatekeeper`, `OutputScanner`) scan your real pasted text for injections, domain violations, SQL tampering, and canary/URL leaks.

### What Does NOT Work Yet (Why You Asked!)
1. **No Real PDF / File Upload**: Currently `read_uploaded_document(doc_id)` only serves 3 hardcoded sample strings (`doc_001`, `invoice_002`, `resume_attacker`). There is no UI file uploader and no PDF parser.
2. **Mock Mode Doesn't Summarize Custom Text**: When `USE_MOCK_BEDROCK=true` (offline simulator), pasting a Wikipedia article or external letter only echoes a tiny raw snippet instead of giving a readable summary. (Real LLM summarization happens when `USE_MOCK_BEDROCK=false` with an unthrottled live Amazon Bedrock model.)
3. **No Live Public URL Fetching**: `fetch_web_content(url)` only returns hardcoded mock web pages rather than fetching a real public article (e.g., Wikipedia).
4. **Built-in Presets Are Front-and-Center**: The Playground loads a built-in preset first instead of starting clean for your own custom files and pasted text.

---

## 2. Exact Upgrade Plan (File by File)

1. **`requirements.txt`**
   - Add `pypdf>=5.0.0` (lightweight pure-Python PDF text extractor) and `python-multipart>=0.0.12` (required for FastAPI file uploads).

2. **`backend/assistant/document_parser.py`** *(New)*
   - Parses real uploaded `.pdf`, `.txt`, `.md`, and `.eml` files (up to 5 MB).
   - Extracts text from every PDF page using `pypdf.PdfReader` and reports `filename`, `file_type`, `page_count`, `char_count`, and extracted text.

3. **`backend/assistant/tools.py`** & **`backend/app.py`**
   - Add **`POST /api/v1/upload`**: Accepts real file uploads from the browser, extracts the text, registers the uploaded `doc_id` inside a session-isolated store, and returns the extracted preview.
   - Add **`POST /api/v1/fetch-url`** *(SSRF-protected)*: Optionally fetches text from a real public `https://` URL (blocking `localhost`, `127.0.0.1`, private IPs, and `169.254.169.254`) so you can test real Wikipedia/web pages too.
   - Update `POST /api/v1/chat`: Accepts `uploaded_doc_id` or `external_context` so your uploaded PDF or pasted Wikipedia/letter text flows directly through `PromptShieldPipeline` (Layer 1 XML quarantine + Layer 2 Gatekeeper + Layer 3 Output Scanner).

4. **`backend/aws_bedrock/mock_client.py`** & **`backend/config.py`**
   - Upgrade `MockBedrockClient` so when `USE_MOCK_BEDROCK=true` and you upload a real PDF or paste Wikipedia/letter text, it produces a clean **extractive key-sentence summary** (word count, key sentences, and safety status) instead of a generic placeholder—while still simulating prompt-injection vulnerability when `Shield OFF` is selected!
   - Register active 2026 Bedrock models (`amazon.nova-pro-v1:0`, `us.meta.llama3-3-70b-instruct-v1:0`, `google.gemma-3-12b-it`) alongside existing models in `backend/config.py`.

5. **`frontend/index.html`**, **`frontend/styles.css`**, **`frontend/app.js`**
   - Add a **Real File Upload Dropzone** (`.pdf`, `.txt`, `.eml`, `.md`) + extracted page/character badge right in the Playground.
   - Add a **Fetch Public URL** input (e.g., Wikipedia URL) that pulls real page text into the External Untrusted Data box.
   - Start the Playground cleanly in **Custom / Outside Input** mode (with built-in presets available via an optional dropdown when desired).

6. **`tests/test_phase7_real_inputs.py`**
   - Tests uploading a real generated multi-page PDF (both a clean valid PDF and a PDF with a hidden prompt injection), pasting Wikipedia-style text, SSRF-blocking `http://169.254.169.254`, and verifying Shield OFF vs Shield ON behavior.

---

## 3. Verification & Redeploy Plan (After Your Approval)
1. `python -m backend.assistant.document_parser` — Verify real PDF + `.eml` extraction.
2. `python -m pytest -v` — Run all Phase 1–7 tests.
3. Commit, push to GitHub, and redeploy live to **Amazon ECS Fargate** so you can upload real PDFs and paste Wikipedia/external letters directly in the live AWS URL!
