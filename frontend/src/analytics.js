const measurementId = import.meta.env.VITE_GA4_MEASUREMENT_ID?.trim() || "";

let initialized = false;

export function isAnalyticsEnabled() {
  return Boolean(measurementId && measurementId !== "G-XXXXXXXXXX");
}

export function initAnalytics() {
  if (initialized || !isAnalyticsEnabled()) {
    return;
  }
  initialized = true;

  window.dataLayer = window.dataLayer || [];
  window.gtag = function gtag() {
    window.dataLayer.push(arguments);
  };

  window.gtag("js", new Date());
  window.gtag("config", measurementId, {
    send_page_view: true
  });

  const script = document.createElement("script");
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(measurementId)}`;
  document.head.appendChild(script);
}

export function trackEvent(eventName, params = {}) {
  if (!isAnalyticsEnabled() || typeof window.gtag !== "function") {
    return;
  }
  window.gtag("event", eventName, params);
}
