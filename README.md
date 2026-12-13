# SnapVault — Multi-Cloud Media & Document Vault

SnapVault is a serverless, multi-cloud web application built across **Microsoft Azure** and **Amazon Web Services (AWS)** to demonstrate cross-cloud communication, zero-secret CI/CD via OIDC, Infrastructure as Code (Terraform with remote state), Microsoft Entra ID authentication, event-driven processing, and Google Analytics 4 telemetry while staying strictly within free/near-zero tiers.

## Architecture Diagram

```mermaid
flowchart LR
    User["Browser User"] -->|"1. Sign in (OIDC/PKCE)"| Entra["Microsoft Entra ID"]
    User -->|"2. Static UI + GA4 Events"| SWA["Azure Static Web Apps (React + Vite)"]
    SWA -->|"gtag custom events"| GA4["Google Analytics 4"]
    SWA -->|"3. Bearer JWT + Metadata"| API["Azure Container Apps (FastAPI)"]
    API -->|"Verify JWKS"| Entra
    API -->|"Read Secrets (Managed Identity)"| KV["Azure Key Vault"]
    API -->|"Store Item (PROCESSING -> READY)"| Cosmos["Azure Cosmos DB (Free Tier)"]
    SWA -->|"4. Direct Pre-Signed PUT / GET"| S3["AWS S3 Private Bucket"]
    S3 -->|"5. s3:ObjectCreated:* Event"| Lambda["AWS Lambda (Python 3.12)"]
    Lambda -->|"Read Webhook Secret"| SM["AWS Secrets Manager"]
    Lambda -->|"6. HMAC-Signed Callback"| API
```

### Cross-Cloud Request Flow

1. **Authentication:** The user signs in on the React SPA via **Microsoft Entra ID** (`@azure/msal-browser`) and receives a scoped v2.0 JWT (`api://<client_id>/access_as_user`).
2. **Pre-Signed Upload Initiation (Azure -> AWS):** The frontend sends item metadata to **Azure Container Apps (FastAPI)**. The API validates the Entra ID JWT via live JWKS, inserts a `PROCESSING` record in **Azure Cosmos DB**, reads least-privilege AWS signer credentials from **Azure Key Vault** (via User-Assigned Managed Identity), and returns a 5-minute SigV4 Pre-Signed `PUT` URL for the private **AWS S3** bucket.
3. **Direct Private Upload:** The browser uploads the file directly to AWS S3 (`Block Public Access` enabled on all 4 settings) and fires the GA4 custom event `upload_photo`.
4. **Event-Driven Processing (AWS -> Azure):** The S3 `ObjectCreated:*` event triggers **AWS Lambda** (`lambda/processor/handler.py`). The Lambda reads the object, calculates SHA-256 checksum, byte size, and image dimensions (PNG/JPEG/GIF/WebP), retrieves the shared HMAC secret from **AWS Secrets Manager**, and sends an `X-SnapVault-Signature`-signed `POST` to the Azure API (`/api/webhooks/processed`).
5. **Completion & Private Viewing:** The Azure API verifies the HMAC-SHA256 signature using the secret from Azure Key Vault and updates the Cosmos DB record to `READY`. Gallery reads return 15-minute Pre-Signed `GET` URLs so S3 remains completely private.

---

## Multi-Cloud Component Placement & Rationale

| Mandatory Component | Cloud Provider | Service / Implementation | Why This Cloud & Service |
| :--- | :--- | :--- | :--- |
| **Web Interface** | **Azure** | Azure Static Web Apps (Free SKU, `eastus2` + Global CDN, React + Vite) | Zero-cost static hosting with global CDN and native SPA routing (`staticwebapp.config.json`). |
| **Authentication** | **Azure** | Microsoft Entra ID (SPA + API App Registration) | Native Microsoft identity provider; backend validates RS256 JWTs against Entra JWKS. |
| **Backend API** | **Azure** | Azure Container Apps (Consumption, `swedencentral`, `min_replicas = 0`) | Scales to zero when idle (no always-on VM cost) and pulls public images from GHCR without needing paid ACR. |
| **Database** | **Azure** | Azure Cosmos DB NoSQL (`free_tier_enabled = true`, 400 RU/s) | First 1,000 RU/s and 25 GB are free per subscription; partitioned by `/owner_id`. |
| **Secrets (Azure)** | **Azure** | Azure Key Vault (RBAC + User-Assigned Managed Identity) | Stores Cosmos key, AWS S3 signer keys, and webhook secret; injected via Key Vault references—zero plaintext secrets. |
| **Object Storage** | **AWS** | Amazon S3 (`eu-north-1` Stockholm, all public access blocked) | Durable private object storage co-located in Sweden near Azure `swedencentral` for low cross-cloud latency, with bucket-level S3 event notifications and CORS. |
| **Serverless Function** | **AWS** | AWS Lambda (Python 3.12, `s3:ObjectCreated:*` trigger) | Pure event-driven compute triggered asynchronously on upload; scales to zero with 1M free requests/month. |
| **Secrets (AWS)** | **AWS** | AWS Secrets Manager | Holds the HMAC webhook secret read by Lambda at runtime (`recovery_window_in_days = 0`). |
| **Analytics** | **Google** | Google Analytics 4 (`gtag.js`) | Tracks page views plus custom events (`user_sign_in`, `upload_photo`, `delete_photo`). |
| **Infrastructure as Code** | **Azure & AWS** | Terraform (`infra/aws`, `infra/azure`) + Azure Blob Remote State | All application cloud resources provisioned declaratively across both clouds with shared remote state. |
| **CI/CD** | **GitHub** | GitHub Actions (`pr.yml`, `deploy.yml`, `destroy.yml`) via OIDC | PRs run tests, build, and `terraform plan`; merges to `main` apply Terraform and deploy app with zero stored cloud keys. |

---

## Manually Created Resources (Bootstrap)

Because Terraform cannot create its own remote state backend or the OIDC trust credentials used to run CI/CD before Terraform executes, the following bootstrap resources were created manually via CLI/Portal and are documented here:

| Resource | Cloud / Platform | Justification |
| :--- | :--- | :--- |
| **Terraform Remote State Storage** (`rg-snapvault-tfstate`, Storage Account, `tfstate` container) | Azure | Required prior to `terraform init` to store `aws.tfstate` and `azure.tfstate` remotely with Azure AD auth. |
| **GitHub Actions Azure OIDC App + Federated Credentials** | Azure (Entra ID) | Allows GitHub Actions (`pull_request` and `main`) to authenticate via short-lived OIDC tokens without storing Azure secrets. |
| **GitHub Actions AWS OIDC Provider + IAM Role** | AWS (IAM) | Allows GitHub Actions to assume an AWS IAM role via `token.actions.githubusercontent.com` OIDC without IAM access keys. |
| **Microsoft Entra ID App Registration** (`SnapVault`) | Azure (Entra ID) | Defines the SPA redirect URIs and `access_as_user` API scope used by MSAL.js and validated by FastAPI. |
| **Google Analytics 4 Property & Web Stream** | Google Analytics | Provides the `G-XXXXXXXXXX` Measurement ID for frontend telemetry. |
| **USD 5 Monthly Budget Alerts** | Azure & AWS | Safety guardrails configured on both cloud accounts before provisioning any infrastructure. |

---

## Repository Structure

```text
snapvault/
├── .github/workflows/
│   ├── pr.yml              # PR checks: ruff, pytest, unittest, vite build, terraform plan (OIDC)
│   ├── deploy.yml          # Merge to main: build/push GHCR image, terraform apply, deploy SWA
│   └── destroy.yml         # Manual workflow_dispatch teardown (type DESTROY)
├── backend/
│   ├── app/                # FastAPI app (Entra JWT auth, Cosmos DB, S3 Pre-Signed URLs, HMAC webhook)
│   ├── tests/              # Pytest unit tests with mocked dependencies
│   ├── Dockerfile          # Non-root Python 3.12 slim container
│   └── requirements*.txt
├── lambda/
│   └── processor/
│       ├── handler.py      # Event-driven S3 Lambda (SHA-256, PNG/JPEG/GIF/WebP dimensions, callback)
│       └── test_handler.py # Stdlib unittest suite
├── frontend/
│   ├── public/staticwebapp.config.json
│   └── src/                # React + Vite + @azure/msal-browser + GA4 custom events
├── infra/
│   ├── aws/                # S3 private bucket, Lambda, Secrets Manager, least-privilege IAM
│   └── azure/              # Resource Group, Key Vault, Cosmos DB, Container Apps, Static Web Apps
└── docs/
    ├── BOOTSTRAP_GUIDE.md  # Step-by-step OIDC, remote state, and Entra ID setup guide
    ├── DEMO_VIDEO_SCRIPT.md# 10-minute demo walkthrough outline
    └── screenshots/        # Cost & budget alert screenshots
```

---

## How to Deploy

1. **Complete Bootstrap Setup:** Follow [docs/BOOTSTRAP_GUIDE.md](docs/BOOTSTRAP_GUIDE.md) to set up USD 5 budget alerts, remote state storage, Entra ID App Registration, OIDC trusts on Azure & AWS, and GitHub Repository Variables (`PROJECT_SUFFIX`, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AWS_ROLE_ARN`, `AWS_REGION`, `TFSTATE_RG`, `TFSTATE_SA`, `ENTRA_CLIENT_ID`, `ENTRA_TENANT_ID`, `GA4_MEASUREMENT_ID`).
2. **Pull Request Validation:** Open a PR against `main`. `.github/workflows/pr.yml` automatically runs Python/React checks and `terraform plan` on both `infra/aws` and `infra/azure` via OIDC.
3. **Production Deploy:** Merge to `main`. `.github/workflows/deploy.yml` builds the backend container to GHCR, applies `infra/aws` and `infra/azure`, wires the live Azure URLs back into AWS Lambda & S3 CORS, and deploys the frontend to Azure Static Web Apps.
4. **Teardown:** After verification and recording, run `.github/workflows/destroy.yml` (or `terraform destroy` in `infra/azure` followed by `infra/aws`) so idle resources do not linger.

### Local Development & Testing

```bash
# Lambda unit tests (zero external dependencies)
python3 -m unittest discover -s lambda/processor -v

# Backend API unit tests (Python 3.12)
cd backend && pip install -r requirements-dev.txt && PYTHONPATH=. pytest tests -v

# Frontend dev server & build
cd frontend && npm ci && npm run build
```

---

## Cost Estimate & Actual Cost

| Service | Pricing Tier / Assumption | Estimated Monthly Cost (Short Demo Lifecycle) |
| :--- | :--- | :--- |
| Azure Static Web Apps | Free Tier (100 GB bandwidth) | USD 0.00 |
| Azure Container Apps | Consumption, `min_replicas = 0` (180k vCPU-s free/mo) | USD 0.00 |
| Azure Cosmos DB | Free Tier (`400` RU/s, < 25 GB) | USD 0.00 |
| Azure Key Vault | Standard (< 10k secret operations) | ~USD 0.03 |
| Azure Storage (tfstate) | LRS Hot (< 1 MB) | ~USD 0.01 |
| Amazon S3 | Private bucket (< 50 MB, < 100 requests) | ~USD 0.01 |
| AWS Lambda | 128 MB, < 100 invocations (1M free/mo) | USD 0.00 |
| AWS Secrets Manager | 1 secret (30-day free trial, or ~USD 0.40/mo prorated) | USD 0.00 – USD 0.40 |
| Microsoft Entra ID & GA4 | Free tiers | USD 0.00 |
| **Total Estimated Cost** | **Well below USD 30 limit** | **< USD 0.50 / month** |

### Actual Cost & Budget Alert Screenshots

**USD 5 Monthly Budget Alerts (Configured Before Provisioning):**

- Azure USD 5 Budget Alert (`snapvault-5usd-budget`):
  ![Azure Budget Alert](docs/screenshots/azure-budget.jpg)
- AWS USD 5 Budget Alert (`snapvault-5usd-budget`):
  ![AWS Budget Alert](docs/screenshots/aws-budget.jpg)

**Post-Deploy Actual Costs (USD 0.00 across both clouds):**

- Azure Cost Management (`$0.00` spent):
  ![Azure Actual Cost](docs/screenshots/azure-cost.jpg)
- AWS Cost Explorer (`$0.00` spent):
  ![AWS Actual Cost](docs/screenshots/aws-cost.jpg)

---

## Verified Live Deployment

- **Live Web App (Azure Static Web Apps):** `https://lively-sea-06126290f.4.azurestaticapps.net`
- **Live Backend Health (Azure Container Apps):** `https://ca-snapvault-api-ak2601.icyrock-965462eb.swedencentral.azurecontainerapps.io/health`
- **Live Cross-Cloud End-to-End Evidence:**
  - Microsoft Entra ID Sign-In + Private AWS S3 Upload + AWS Lambda Metadata (`2940 × 1912 px`, SHA-256) + Azure Cosmos DB (`READY`):
    ![SnapVault Live App](docs/screenshots/live-app.jpg)
  - Google Analytics 4 Realtime Custom Event (`upload_photo` recorded live):
    ![GA4 Realtime](docs/screenshots/ga4-realtime.jpg)

---

## Demo Video

- **Video Link:** [SnapVault Multi-Cloud Demo (YouTube — Unlisted, 9m 35s)](https://youtu.be/QM90A87OucI)
- **Outline:** Follows the 1–4–4–1 minute guide in [docs/DEMO_VIDEO_SCRIPT.md](docs/DEMO_VIDEO_SCRIPT.md).

---

## Contributors

- **Ali Özcan Karol** (Solo Project): Architecture design, FastAPI backend, AWS Lambda processor, React + Entra ID + GA4 frontend, AWS & Azure Terraform stacks, GitHub Actions OIDC CI/CD pipelines, testing, and documentation.
