# SnapVault — 10-Minute Demo Video Script (Personalized Run Sheet)

Target duration: **<= 10 minutes** (follows the assignment's 1–4–4–1 outline).
Record in Chrome (AdBlocker disabled so GA4 Realtime receives events).

## Tabs to Open Before Starting Recording
1. GitHub Repo (`README.md`): `https://github.com/aliozcankarol/snapvault`
2. Live SnapVault App: `https://lively-sea-06126290f.4.azurestaticapps.net`
3. Google Analytics 4 **Realtime** (`SnapVault Web`, ID `G-K0XD7Z3595`): `https://analytics.google.com`
4. AWS Console (`eu-north-1`):
   - S3 bucket `snapvault-media-ak2601` (show **Permissions -> Block all public access: On** + uploaded object under `uploads/`)
   - CloudWatch Logs `/aws/lambda/snapvault-processor-ak2601`
   - Secrets Manager `snapvault/ak2601/webhook-secret`
5. Azure Portal (`rg-snapvault-ak2601`):
   - Key Vault `kv-snapvault-ak2601` -> **Objects -> Secrets**
   - Cosmos DB `cosmos-snapvault-ak2601` -> **Data Explorer** (`snapvault -> items`)
   - Cost Management (`Bütçeler` -> `snapvault-5usd-budget`)
6. GitHub Actions (`https://github.com/aliozcankarol/snapvault/actions`) & Pull Request #1

---

## 0:00 – 1:00 | Part 1: Idea & Multi-Cloud Architecture
- **Screen:** `README.md` Mermaid diagram + Component Placement table.
- **Say:**
  - Introduce **SnapVault**, a serverless photo & document vault running across **Microsoft Azure** and **AWS**.
  - Explain each cloud's role:
    - **Azure (`swedencentral` & `eastus2`):** Static Web Apps (React), Microsoft Entra ID (Auth), Container Apps (FastAPI API, scale-to-zero), Cosmos DB (Free Tier), Key Vault (Managed Identity).
    - **AWS (`eu-north-1` Stockholm):** Private S3 bucket (`snapvault-media-ak2601`, all 4 public access blocks ON), Event-Driven Lambda (`snapvault-processor-ak2601`), Secrets Manager (`snapvault/ak2601/webhook-secret`).
    - **Google:** Google Analytics 4 (`G-K0XD7Z3595`).
  - Explain cross-cloud communication: Azure generates SigV4 pre-signed URLs for private AWS S3; AWS Lambda triggers on `s3:ObjectCreated:*` and calls back into Azure with an HMAC-SHA256 webhook.

## 1:00 – 5:00 | Part 2: Live Running App (Entra ID, DB, S3 + Lambda, GA4)
- **Screen:** `https://lively-sea-06126290f.4.azurestaticapps.net` + GA4 Realtime + AWS/Azure consoles.
- **Demo Steps:**
  1. **Microsoft Entra ID Sign-In:** Click *Sign in with Microsoft Entra ID*, sign in (`aliozcankarol@hotmail.com`), point out user name in header (backend validates RS256 JWT against Entra JWKS).
  2. **Upload -> Cosmos DB -> Private S3 -> Lambda:** Enter title + pick a PNG/JPEG image, click *Upload Securely*. Show the 3 live stages (`PROCESSING` -> `READY`) and the resulting dimensions + SHA-256 hash.
  3. **Verify Database & Private Storage & Function:**
     - Switch to **Azure Cosmos DB Data Explorer** (`snapvault -> items`) to show the persisted `READY` document.
     - Switch to **AWS S3 (`snapvault-media-ak2601`)** to show the object under `uploads/` and **Block all public access = On**.
     - Switch to **AWS CloudWatch Logs (`/aws/lambda/snapvault-processor-ak2601`)** to show `"Notified Azure API (200)"`.
  4. **GA4 Realtime View:** Switch to **GA4 Gerçek zamanlı genel bakış** and point out `upload_photo` (and `user_sign_in`) custom events appearing live.
  5. **Delete (quick check):** Delete one test item in UI (`delete_photo` event) to show S3 + Cosmos DB stay synchronized.

## 5:00 – 9:00 | Part 3: Terraform, CI/CD (PR Plan + Merge Deploy), & Secrets
- **Screen:** GitHub Repo (`infra/aws`, `infra/azure`, `.github/workflows/`), Pull Request #1, Actions, Key Vault, Secrets Manager.
- **Demo Steps:**
  1. **Terraform + Remote State:** Show `infra/aws/versions.tf` & `infra/azure/main.tf` (`backend "azurerm"` on `stsnapvaultak2601/tfstate`, `data.terraform_remote_state.aws`, `azurerm_cosmosdb_account`, `aws_s3_bucket_notification`).
  2. **Secrets Management:**
     - Show `.env.example` / repo has zero secrets.
     - Show **Azure Key Vault (`kv-snapvault-ak2601`)** secrets (`cosmos-primary-key`, `aws-access-key-id`, `aws-secret-access-key`, `webhook-secret`) consumed via Managed Identity.
     - Show **AWS Secrets Manager (`snapvault/ak2601/webhook-secret`)**.
  3. **GitHub Actions CI/CD + OIDC:**
     - Open `.github/workflows/pr.yml` and `deploy.yml`: highlight `id-token: write`, `azure/login@v2`, `aws-actions/configure-aws-credentials@v4` (zero static cloud keys!).
     - Open **Pull Request #1** -> **Checks** tab -> show `Terraform Plan (AWS)` and `Terraform Plan (Azure)` passing via OIDC.
     - Open **Actions -> Deploy SnapVault (Multi-Cloud)** (merge run) -> show `Tests`, `GHCR Docker Build`, `Terraform Apply (AWS + Azure)`, and `Deploy Static Web App` all green.

## 9:00 – 10:00 | Part 4: Costs & What I Would Improve
- **Screen:** `docs/screenshots/azure-budget.jpg`, `azure-cost.jpg`, `aws-budget.jpg`, `aws-cost.jpg`.
- **Say:**
  - Show USD 5 budget alerts on both accounts and **USD 0.00 actual cost** (Free Tier Cosmos DB, Free Static Web Apps, scale-to-zero Container Apps, Lambda free tier, GHCR free registry).
  - Mention 2 production improvements:
    1. Replace the least-privilege IAM user key in Key Vault with **Azure-to-AWS OIDC Identity Federation** (`sts:AssumeRoleWithWebIdentity` from Azure Managed Identity) so S3 signing also uses zero long-lived keys.
    2. Add **Azure Application Insights / OpenTelemetry** tracing and an **AWS SQS Dead-Letter Queue** for resilient webhook retries.
  - Note that `.github/workflows/destroy.yml` (`terraform destroy`) will be run right after recording to leave zero idle resources.
