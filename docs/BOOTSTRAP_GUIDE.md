# SnapVault — Bootstrap Rehberi (Adım 2)

Bu rehber, Terraform'un kendi state dosyasını tutacak uzak depoyu, Microsoft Entra ID uygulamasını ve GitHub Actions'ın şifresiz (OIDC) bulut erişimini kurmak için kullanılır. **Buradaki hiçbir gizli anahtarı Git reposuna yazmıyoruz.**

Önce kısa bir tekil ek seç (4-8 küçük harf/rakam, ör. `ak2601`):

```bash
export SUFFIX="ak2601"          # Kendine özel 4-8 karakter yap
export GH_OWNER="KULLANICI_ADIN"
export GH_REPO="snapvault"
export AZ_REGION="swedencentral"
export AWS_REGION="eu-central-1"
```

---

## 1. CLI Girişleri (Kendi Terminalinde Çalıştır)

```bash
az login
aws configure   # İlk kurulum için geçici admin CLI profili; GitHub Actions tamamen OIDC kullanacak
gh auth login
```

Abonelik ve hesap bilgilerini al:

```bash
export AZ_SUB_ID=$(az account show --query id -o tsv)
export AZ_TENANT_ID=$(az account show --query tenantId -o tsv)
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "Azure Sub: $AZ_SUB_ID | Tenant: $AZ_TENANT_ID | AWS Account: $AWS_ACCOUNT_ID"
```

---

## 2. Terraform Remote State (Azure Storage)

```bash
export TFSTATE_RG="rg-snapvault-tfstate"
export TFSTATE_SA="stsnapvault${SUFFIX}"

az group create --name "$TFSTATE_RG" --location "$AZ_REGION"

az storage account create \
  --name "$TFSTATE_SA" \
  --resource-group "$TFSTATE_RG" \
  --location "$AZ_REGION" \
  --sku Standard_LRS \
  --min-tls-version TLS1_2 \
  --allow-blob-public-access false

az storage container create \
  --name tfstate \
  --account-name "$TFSTATE_SA" \
  --auth-mode login
```

Kendi kullanıcına `Storage Blob Data Contributor` rolü ver (lokal Terraform çalıştırabilmek için):

```bash
MY_OID=$(az ad signed-in-user show --query id -o tsv)
SA_ID=$(az storage account show -n "$TFSTATE_SA" -g "$TFSTATE_RG" --query id -o tsv)

az role assignment create \
  --assignee-object-id "$MY_OID" \
  --assignee-principal-type User \
  --role "Storage Blob Data Contributor" \
  --scope "$SA_ID"
```

---

## 3. GitHub Actions -> Azure OIDC Kurulumu

```bash
# Entra ID uygulaması + Service Principal oluştur
CI_APP_ID=$(az ad app create --display-name "snapvault-github-oidc" --query appId -o tsv)
az ad sp create --id "$CI_APP_ID"
CI_SP_OID=$(az ad sp show --id "$CI_APP_ID" --query id -o tsv)

# Subscription üzerinde Contributor + User Access Administrator (RBAC ataması için) ver
az role assignment create \
  --assignee-object-id "$CI_SP_OID" \
  --assignee-principal-type ServicePrincipal \
  --role "Contributor" \
  --scope "/subscriptions/$AZ_SUB_ID"

az role assignment create \
  --assignee-object-id "$CI_SP_OID" \
  --assignee-principal-type ServicePrincipal \
  --role "User Access Administrator" \
  --scope "/subscriptions/$AZ_SUB_ID"

# Remote state Storage Account üzerinde Blob Data Contributor ver
az role assignment create \
  --assignee-object-id "$CI_SP_OID" \
  --assignee-principal-type ServicePrincipal \
  --role "Storage Blob Data Contributor" \
  --scope "$SA_ID"

# Federated Credentials: main branch + pull_request
az ad app federated-credential create --id "$CI_APP_ID" --parameters "{
  \"name\": \"github-main\",
  \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:${GH_OWNER}/${GH_REPO}:ref:refs/heads/main\",
  \"audiences\": [\"api://AzureADTokenExchange\"]
}"

az ad app federated-credential create --id "$CI_APP_ID" --parameters "{
  \"name\": \"github-pr\",
  \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:${GH_OWNER}/${GH_REPO}:pull_request\",
  \"audiences\": [\"api://AzureADTokenExchange\"]
}"

echo "AZURE_CLIENT_ID=$CI_APP_ID"
```

---

## 4. GitHub Actions -> AWS OIDC Kurulumu

```bash
# GitHub OIDC Provider ekle (hesapta zaten varsa hata vermesi normaldir)
aws iam create-open-id-connect-provider \
  --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com || true

# Trust Policy dosyası oluştur (geçici olarak /tmp içinde)
cat > /tmp/aws-oidc-trust.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::${AWS_ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
        },
        "StringLike": {
          "token.actions.githubusercontent.com:sub": "repo:${GH_OWNER}/${GH_REPO}:*"
        }
      }
    }
  ]
}
EOF

aws iam create-role \
  --role-name "snapvault-github-oidc-${SUFFIX}" \
  --assume-role-policy-document file:///tmp/aws-oidc-trust.json

# Demo için kapsamlı IAM/S3/Lambda/SecretsManager/Logs yetkisi
aws iam attach-role-policy \
  --role-name "snapvault-github-oidc-${SUFFIX}" \
  --policy-arn arn:aws:iam::aws:policy/PowerUserAccess

aws iam attach-role-policy \
  --role-name "snapvault-github-oidc-${SUFFIX}" \
  --policy-arn arn:aws:iam::aws:policy/IAMFullAccess

export AWS_ROLE_ARN="arn:aws:iam::${AWS_ACCOUNT_ID}:role/snapvault-github-oidc-${SUFFIX}"
rm -f /tmp/aws-oidc-trust.json
echo "AWS_ROLE_ARN=$AWS_ROLE_ARN"
```

---

## 5. Microsoft Entra ID Uygulama Kaydı (Kullanıcı Girişi İçin)

Azure Portal -> **Microsoft Entra ID** -> **App registrations** -> **New registration**:
1. **Name:** `SnapVault`
2. **Supported account types:** *Accounts in this organizational directory only (Single tenant)* (veya kişisel hesaplar da girecekse *Multitenant and personal Microsoft accounts* seçip `ENTRA_TENANT_ID=common` yerine tek tenant kullanmak istersen Single tenant bırak).
3. **Redirect URI (Single-page application - SPA):**
   - `http://localhost:5173`
   - Deploy sonrası oluşan `https://swa-snapvault-<suffix>.azurestaticapps.net` adresini de buraya ekle!
4. **Expose an API** menüsüne gir -> **Application ID URI**'yi `api://<ENTRA_CLIENT_ID>` olarak ayarla -> **Add a scope**:
   - Scope name: `access_as_user`
   - Who can consent: `Admins and users`
5. **Manifest** (veya Token configuration) altında `"accessTokenAcceptedVersion": 2` (v2.0 JWT) olduğundan emin ol!

---

## 6. GitHub Repository Variables (Secrets DEĞİL, OIDC ID'leri)

Repoda **Settings -> Secrets and variables -> Actions -> Variables** altında şu değişkenleri ekle (veya `gh variable set` ile tek seferde yükle):

```bash
gh variable set PROJECT_SUFFIX --body "$SUFFIX" -R "${GH_OWNER}/${GH_REPO}"
gh variable set AWS_REGION --body "$AWS_REGION" -R "${GH_OWNER}/${GH_REPO}"
gh variable set AWS_ROLE_ARN --body "$AWS_ROLE_ARN" -R "${GH_OWNER}/${GH_REPO}"
gh variable set AZURE_CLIENT_ID --body "$CI_APP_ID" -R "${GH_OWNER}/${GH_REPO}"
gh variable set AZURE_TENANT_ID --body "$AZ_TENANT_ID" -R "${GH_OWNER}/${GH_REPO}"
gh variable set AZURE_SUBSCRIPTION_ID --body "$AZ_SUB_ID" -R "${GH_OWNER}/${GH_REPO}"
gh variable set TFSTATE_RG --body "$TFSTATE_RG" -R "${GH_OWNER}/${GH_REPO}"
gh variable set TFSTATE_SA --body "$TFSTATE_SA" -R "${GH_OWNER}/${GH_REPO}"
gh variable set ENTRA_CLIENT_ID --body "<ENTRA_CLIENT_ID>" -R "${GH_OWNER}/${GH_REPO}"
gh variable set ENTRA_TENANT_ID --body "$AZ_TENANT_ID" -R "${GH_OWNER}/${GH_REPO}"
gh variable set GA4_MEASUREMENT_ID --body "<G-XXXXXXXXXX>" -R "${GH_OWNER}/${GH_REPO}"
```

> **Önemli GHCR Notu:** İlk `deploy.yml` çalışıp `ghcr.io/<owner>/snapvault-api` imajını push ettikten sonra, GitHub profilinde **Packages -> snapvault-api -> Package settings -> Change visibility -> Public** yap ki Azure Container Apps imajı ekstra secret olmadan çekebilsin!
