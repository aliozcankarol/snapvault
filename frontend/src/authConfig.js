import { PublicClientApplication } from "@azure/msal-browser";

export const entraClientId = import.meta.env.VITE_ENTRA_CLIENT_ID?.trim() || "";
export const entraTenantId = import.meta.env.VITE_ENTRA_TENANT_ID?.trim() || "";

export const isAuthConfigured = Boolean(
  entraClientId &&
    entraTenantId &&
    entraClientId !== "00000000-0000-0000-0000-000000000000"
);

export const apiScopes = entraClientId ? [`api://${entraClientId}/access_as_user`] : [];

export const loginRequest = {
  scopes: ["openid", "profile", "email", ...apiScopes]
};

let msalInstance = null;

export function getMsalInstance() {
  if (!isAuthConfigured) {
    return null;
  }
  if (!msalInstance) {
    msalInstance = new PublicClientApplication({
      auth: {
        clientId: entraClientId,
        authority: `https://login.microsoftonline.com/${entraTenantId}`,
        redirectUri: window.location.origin,
        postLogoutRedirectUri: window.location.origin
      },
      cache: {
        cacheLocation: "sessionStorage",
        storeAuthStateInCookie: false
      }
    });
  }
  return msalInstance;
}
