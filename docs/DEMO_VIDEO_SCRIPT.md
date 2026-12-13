# SnapVault — 10-Minute Demo Video Script

Target duration: **<= 10 minutes** (follows the assignment's 1–4–4–1 outline).
Record with a clean browser profile (disable AdBlockers so GA4 Real-Time receives events).

---

## 0:00 – 1:00 | Part 1: Idea & Multi-Cloud Architecture
- **Screen:** `README.md` Mermaid diagram + component table.
- **Say:**
  - Introduce **SnapVault**, a multi-cloud media & document vault across **Microsoft Azure** and **AWS**.
  - Point out each cloud's role:
    - **Azure:** Static Web Apps (React), Entra ID (Auth), Container Apps (FastAPI API, scale-to-zero), Cosmos DB (Free Tier), Key Vault (Managed Identity).
    - **AWS:** Private S3 bucket (`Block Public Access` ON), Event-Driven Lambda (`s3:ObjectCreated:*`), Secrets Manager.
    - **Google:** GA4 telemetry.
  - Explain why two clouds talk to each other: Azure generates SigV4 pre-signed URLs for private AWS S3; AWS Lambda processes uploads asynchronously and calls back into Azure with an HMAC-signed webhook.

## 1:00 – 5:00 | Part 2: Live Running App (Entra ID, DB, S3 + Lambda, GA4)
- **Screen:** Live Azure Static Web Apps URL + second tab on GA4 **Reports -> Realtime** + third tab ready on AWS S3 & CloudWatch Logs.
- **Demo Steps:**
  1. **Microsoft Entra ID Sign-In:** Click *Sign in with Microsoft Entra ID*, complete login, point out the authenticated user badge in the top bar. (Briefly show JWT / `/api/me` or Network tab `Authorization: Bearer ...` header).
  2. **Upload & Database + Cross-Cloud Event:** Fill title/description, pick a PNG/JPEG photo, click *Upload Securely*. Narrate the 3 live stages:
     - `PROCESSING` record written to **Azure Cosmos DB**.
     - File uploaded directly to **private AWS S3** via pre-signed PUT URL.
     - **AWS Lambda** triggers automatically, computes SHA-256 + image dimensions, signs callback with **AWS Secrets Manager** key, and updates Cosmos DB to `READY`.
  3. **Verify Private S3 + Lambda:** Show the object in AWS S3 Console (all public access blocked) and the CloudWatch Log line from Lambda.
  4. **GA4 Real-Time View:** Switch to Google Analytics 4 **Realtime** dashboard and point out the `upload_photo` (and `user_sign_in`) custom event appearing live.
  5. **Delete (optional quick check):** Click Delete on a test item (or refresh) to show Cosmos DB + S3 stay in sync (`delete_photo` event).

## 5:00 – 9:00 | Part 3: Terraform, CI/CD (PR Plan + Merge Deploy), & Secrets
- **Screen:** VS Code / GitHub Repo (`infra/aws`, `infra/azure`, `.github/workflows/`), Azure Key Vault, AWS Secrets Manager.
- **Demo Steps:**
  1. **Terraform + Remote State:** Open `infra/aws/versions.tf` and `infra/azure/main.tf`. Show `backend "azurerm"`, `data.terraform_remote_state.aws`, and `azurerm_cosmosdb_account` / `aws_s3_bucket_notification`.
  2. **Secrets Management:**
     - Open `.env.example` / repo to show zero hardcoded secrets.
     - Show **Azure Key Vault** Secrets (`cosmos-primary-key`, `aws-access-key-id`, `aws-secret-access-key`, `webhook-secret`) and **Azure Container Apps** secret references via Managed Identity.
     - Show **AWS Secrets Manager** (`snapvault/<suffix>/webhook-secret`).
  3. **GitHub Actions CI/CD + OIDC:**
     - Open `.github/workflows/pr.yml` and `deploy.yml` — highlight `id-token: write`, `azure/login@v2`, `aws-actions/configure-aws-credentials@v4` (no static keys!).
     - Show an actual closed **Pull Request** with the passing `Terraform Plan (AWS)` and `Terraform Plan (Azure)` logs.
     - Show the **Merge to `main` Deploy** workflow run that updated the live environment.

## 9:00 – 10:00 | Part 4: Costs & What I Would Improve
- **Screen:** Azure Cost Management + AWS Billing/Budgets screenshots (USD 5 budget alerts + actual < USD 1 cost).
- **Say:**
  - Show both **USD 5 budget alerts** and actual near-zero spend (Cosmos Free Tier, Static Web Apps Free, scale-to-zero Container Apps, Lambda free tier).
  - Mention 2 realistic improvements for production:
    1. Replace the least-privilege IAM user key with **Azure-to-AWS OIDC Identity Federation** (STS `AssumeRoleWithWebIdentity` using Azure Managed Identity) so even S3 signing uses zero long-lived keys.
    2. Add **Azure Application Insights / OpenTelemetry** distributed tracing and a **Dead-Letter Queue (SQS)** on the Lambda callback for resilient retries.
  - Remind that `terraform destroy` will be executed right after recording.
