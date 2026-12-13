const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

async function apiRequest(path, token, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(options.headers || {})
    }
  });

  if (!response.ok) {
    const errorText = await response.text();
    let detail = `Request failed (${response.status})`;
    try {
      const parsed = JSON.parse(errorText);
      if (parsed?.detail) {
        detail = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail);
      }
    } catch {
      if (errorText) {
        detail = errorText;
      }
    }
    throw new Error(detail);
  }

  return response.json();
}

export function fetchMe(token) {
  return apiRequest("/api/me", token);
}

export function listItems(token) {
  return apiRequest("/api/items", token);
}

export function getItem(token, itemId) {
  return apiRequest(`/api/items/${encodeURIComponent(itemId)}`, token);
}

export function requestUploadUrl(token, payload) {
  return apiRequest("/api/items/upload-url", token, {
    method: "POST",
    headers: {
      "Content-Type": "application/json"
    },
    body: JSON.stringify(payload)
  });
}

export async function uploadFileToS3(uploadUrl, file, requiredHeaders = {}) {
  const response = await fetch(uploadUrl, {
    method: "PUT",
    headers: requiredHeaders,
    body: file
  });

  if (!response.ok) {
    throw new Error(`Direct S3 upload failed (HTTP ${response.status})`);
  }
}

export function deleteItem(token, itemId) {
  return apiRequest(`/api/items/${encodeURIComponent(itemId)}`, token, {
    method: "DELETE"
  });
}

export { API_BASE_URL };
