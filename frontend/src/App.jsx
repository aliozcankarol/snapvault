import { useCallback, useEffect, useMemo, useState } from "react";
import { InteractionRequiredAuthError } from "@azure/msal-browser";
import {
  API_BASE_URL,
  deleteItem,
  getItem,
  listItems,
  requestUploadUrl,
  uploadFileToS3
} from "./api";
import { initAnalytics, isAnalyticsEnabled, trackEvent } from "./analytics";
import { apiScopes, getMsalInstance, isAuthConfigured, loginRequest } from "./authConfig";

const ALLOWED_TYPES = new Set([
  "image/jpeg",
  "image/png",
  "image/gif",
  "image/webp",
  "application/pdf",
  "text/plain"
]);

const MAX_BYTES = 10 * 1024 * 1024;

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatTimestamp(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function App() {
  const msal = useMemo(() => getMsalInstance(), []);
  const [msalReady, setMsalReady] = useState(false);
  const [account, setAccount] = useState(null);
  const [items, setItems] = useState([]);
  const [loadingItems, setLoadingItems] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploadStage, setUploadStage] = useState("");
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    initAnalytics();
  }, []);

  useEffect(() => {
    let active = true;
    async function bootstrapMsal() {
      if (!msal) {
        setMsalReady(true);
        return;
      }
      await msal.initialize();
      const redirectResult = await msal.handleRedirectPromise();
      const accounts = msal.getAllAccounts();
      const current = redirectResult?.account || accounts[0] || null;
      if (current) {
        msal.setActiveAccount(current);
      }
      if (active) {
        setAccount(current);
        setMsalReady(true);
      }
    }
    bootstrapMsal().catch((err) => {
      if (active) {
        setErrorMsg(`Auth initialization error: ${err.message}`);
        setMsalReady(true);
      }
    });
    return () => {
      active = false;
    };
  }, [msal]);

  const acquireToken = useCallback(async () => {
    if (!msal || !account) {
      throw new Error("Not signed in");
    }
    const tokenRequest = {
      scopes: apiScopes,
      account
    };
    try {
      const response = await msal.acquireTokenSilent(tokenRequest);
      return response.accessToken;
    } catch (err) {
      if (err instanceof InteractionRequiredAuthError) {
        const response = await msal.acquireTokenPopup(tokenRequest);
        return response.accessToken;
      }
      throw err;
    }
  }, [msal, account]);

  const refreshItems = useCallback(async () => {
    if (!account) return;
    setLoadingItems(true);
    try {
      const token = await acquireToken();
      const data = await listItems(token);
      setItems(data);
      setErrorMsg("");
    } catch (err) {
      setErrorMsg(err.message || "Failed to load items");
    } finally {
      setLoadingItems(false);
    }
  }, [account, acquireToken]);

  useEffect(() => {
    if (msalReady && account) {
      refreshItems();
    } else {
      setItems([]);
    }
  }, [msalReady, account, refreshItems]);

  async function handleSignIn() {
    if (!msal) return;
    setErrorMsg("");
    try {
      const result = await msal.loginPopup(loginRequest);
      if (result?.account) {
        msal.setActiveAccount(result.account);
        setAccount(result.account);
        trackEvent("user_sign_in", { provider: "microsoft_entra_id" });
      }
    } catch (err) {
      setErrorMsg(err.message || "Entra ID sign-in failed");
    }
  }

  async function handleSignOut() {
    if (!msal) return;
    setErrorMsg("");
    try {
      await msal.logoutPopup({ account });
      setAccount(null);
      setItems([]);
    } catch (err) {
      setErrorMsg(err.message || "Sign-out failed");
    }
  }

  async function pollUntilReady(token, itemId) {
    for (let attempt = 0; attempt < 15; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      const updated = await getItem(token, itemId);
      setItems((prev) => prev.map((it) => (it.id === itemId ? updated : it)));
      if (updated.status === "READY") {
        return true;
      }
    }
    return false;
  }

  async function handleUpload(e) {
    e.preventDefault();
    setErrorMsg("");

    if (!selectedFile) {
      setErrorMsg("Please choose a file first.");
      return;
    }
    if (!ALLOWED_TYPES.has(selectedFile.type)) {
      setErrorMsg("Allowed types: PNG, JPEG, GIF, WebP, PDF, or TXT.");
      return;
    }
    if (selectedFile.size > MAX_BYTES) {
      setErrorMsg("File exceeds 10 MB limit.");
      return;
    }

    setUploading(true);
    try {
      setUploadStage("1/3 Requesting private S3 pre-signed URL from Azure API...");
      const token = await acquireToken();
      const uploadMeta = await requestUploadUrl(token, {
        title: title.trim() || selectedFile.name,
        description: description.trim(),
        filename: selectedFile.name,
        content_type: selectedFile.type,
        size_bytes: selectedFile.size
      });

      setItems((prev) => [uploadMeta.item, ...prev]);

      setUploadStage("2/3 Uploading directly to private AWS S3 bucket...");
      await uploadFileToS3(uploadMeta.upload_url, selectedFile, uploadMeta.required_headers);

      trackEvent("upload_photo", {
        content_type: selectedFile.type,
        size_bytes: selectedFile.size
      });

      setUploadStage("3/3 Waiting for AWS Lambda event processing & Azure callback...");
      const isReady = await pollUntilReady(token, uploadMeta.item.id);
      setUploadStage(
        isReady
          ? "Complete: AWS Lambda verified file and updated Azure Cosmos DB."
          : "Uploaded to S3; refresh in a few seconds if Lambda is still finishing."
      );

      setTitle("");
      setDescription("");
      setSelectedFile(null);
      e.target.reset();
    } catch (err) {
      setErrorMsg(err.message || "Upload failed");
      setUploadStage("");
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(item) {
    setErrorMsg("");
    try {
      const token = await acquireToken();
      await deleteItem(token, item.id);
      setItems((prev) => prev.filter((it) => it.id !== item.id));
      trackEvent("delete_photo", { content_type: item.content_type });
    } catch (err) {
      setErrorMsg(err.message || "Delete failed");
    }
  }

  const filteredItems = items.filter((item) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      item.title.toLowerCase().includes(q) ||
      item.filename.toLowerCase().includes(q) ||
      (item.description || "").toLowerCase().includes(q)
    );
  });

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">SV</div>
          <div>
            <h1>SnapVault</h1>
            <p className="subtitle">Azure + AWS Multi-Cloud Media Vault</p>
          </div>
        </div>

        <div className="topbar-actions">
          <span className={`pill ${isAnalyticsEnabled() ? "pill-ok" : "pill-muted"}`}>
            GA4 {isAnalyticsEnabled() ? "Active" : "Not Set"}
          </span>

          {account ? (
            <div className="user-chip">
              <div className="user-meta">
                <strong>{account.name || account.username}</strong>
                <span>{account.username}</span>
              </div>
              <button type="button" className="btn btn-secondary" onClick={handleSignOut}>
                Sign Out
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!msalReady || !isAuthConfigured}
              onClick={handleSignIn}
            >
              Sign in with Entra ID
            </button>
          )}
        </div>
      </header>

      <main className="main-content">
        {!isAuthConfigured && (
          <div className="banner banner-warn">
            Entra ID environment variables (<code>VITE_ENTRA_CLIENT_ID</code>,{" "}
            <code>VITE_ENTRA_TENANT_ID</code>) are not configured yet. Set them in{" "}
            <code>.env</code> or GitHub Actions variables.
          </div>
        )}

        {errorMsg && <div className="banner banner-error">{errorMsg}</div>}

        {!account ? (
          <section className="hero-card">
            <h2>Cross-Cloud Encrypted Media &amp; Document Vault</h2>
            <p>
              Sign in with your Microsoft Entra ID account to upload images or PDFs. Files go
              directly to a <strong>private AWS S3 bucket</strong> via short-lived pre-signed
              URLs, trigger an <strong>event-driven AWS Lambda</strong> function that verifies
              SHA-256 integrity and image dimensions, and call back into the{" "}
              <strong>Azure Container Apps API</strong> to update{" "}
              <strong>Azure Cosmos DB</strong>.
            </p>
            <div className="arch-badges">
              <span>Azure Static Web Apps</span>
              <span>Microsoft Entra ID</span>
              <span>Azure Container Apps</span>
              <span>Azure Cosmos DB</span>
              <span>Azure Key Vault</span>
              <span>AWS Private S3</span>
              <span>AWS Lambda</span>
              <span>AWS Secrets Manager</span>
              <span>Google Analytics 4</span>
            </div>
            <button
              type="button"
              className="btn btn-primary btn-lg"
              disabled={!msalReady || !isAuthConfigured}
              onClick={handleSignIn}
            >
              Sign in with Microsoft Entra ID
            </button>
          </section>
        ) : (
          <div className="workspace-grid">
            <section className="card upload-card">
              <h2>Upload to Vault</h2>
              <p className="card-desc">
                Creates metadata in Azure Cosmos DB, uploads to private AWS S3, and triggers AWS
                Lambda processing.
              </p>

              <form onSubmit={handleUpload} className="upload-form">
                <label>
                  Title
                  <input
                    type="text"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="e.g. Architecture Diagram or Lab Photo"
                    maxLength={120}
                    required
                  />
                </label>

                <label>
                  Description (optional)
                  <textarea
                    rows={2}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Short note stored in Azure Cosmos DB"
                    maxLength={500}
                  />
                </label>

                <label>
                  File (PNG, JPEG, GIF, WebP, PDF, TXT — max 10 MB)
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/gif,image/webp,application/pdf,text/plain"
                    onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
                    required
                  />
                </label>

                <button type="submit" className="btn btn-primary" disabled={uploading}>
                  {uploading ? "Processing Cross-Cloud..." : "Upload Securely"}
                </button>
              </form>

              {uploadStage && <div className="stage-box">{uploadStage}</div>}
            </section>

            <section className="card gallery-card">
              <div className="gallery-header">
                <div>
                  <h2>Your Vault Items ({filteredItems.length})</h2>
                  <p className="card-desc">API: {API_BASE_URL}</p>
                </div>

                <div className="gallery-controls">
                  <input
                    type="search"
                    placeholder="Search title or filename..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={refreshItems}
                    disabled={loadingItems}
                  >
                    {loadingItems ? "Refreshing..." : "Refresh"}
                  </button>
                </div>
              </div>

              {filteredItems.length === 0 ? (
                <div className="empty-state">
                  No items yet. Upload an image or PDF on the left to watch the Azure + AWS
                  pipeline run live.
                </div>
              ) : (
                <div className="items-grid">
                  {filteredItems.map((item) => {
                    const isImage = item.content_type?.startsWith("image/");
                    return (
                      <article key={item.id} className="item-card">
                        <div className="item-preview">
                          {item.status === "READY" && item.download_url && isImage ? (
                            <img src={item.download_url} alt={item.title} loading="lazy" />
                          ) : (
                            <div className="file-placeholder">
                              <span>{item.content_type}</span>
                            </div>
                          )}
                          <span
                            className={`status-badge ${
                              item.status === "READY" ? "status-ready" : "status-processing"
                            }`}
                          >
                            {item.status}
                          </span>
                        </div>

                        <div className="item-body">
                          <h3>{item.title}</h3>
                          {item.description && <p className="item-desc">{item.description}</p>}

                          <dl className="meta-list">
                            <div>
                              <dt>File</dt>
                              <dd>{item.filename}</dd>
                            </div>
                            <div>
                              <dt>Size</dt>
                              <dd>{formatBytes(item.size_bytes)}</dd>
                            </div>
                            {item.width && item.height && (
                              <div>
                                <dt>Dimensions</dt>
                                <dd>
                                  {item.width} × {item.height} px
                                </dd>
                              </div>
                            )}
                            {item.sha256 && (
                              <div>
                                <dt>SHA-256</dt>
                                <dd className="mono">{item.sha256.slice(0, 16)}…</dd>
                              </div>
                            )}
                            <div>
                              <dt>Created</dt>
                              <dd>{formatTimestamp(item.created_at)}</dd>
                            </div>
                          </dl>

                          <div className="item-actions">
                            {item.download_url && (
                              <a
                                href={item.download_url}
                                target="_blank"
                                rel="noreferrer"
                                className="btn btn-secondary btn-sm"
                              >
                                Open / Download
                              </a>
                            )}
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              onClick={() => handleDelete(item)}
                            >
                              Delete
                            </button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
