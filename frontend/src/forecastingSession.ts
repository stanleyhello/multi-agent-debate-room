const storageKey = 'forecasting-session';

export function saveForecastingSession(token?: string, expiresAt?: number) {
  if (token && expiresAt) {
    sessionStorage.setItem(storageKey, JSON.stringify({ token, expiresAt }));
  } else {
    sessionStorage.removeItem(storageKey);
  }
}

export function forecastingToken() {
  const raw = sessionStorage.getItem(storageKey);
  if (raw) {
    try {
      const { token, expiresAt } = JSON.parse(raw);
      if (typeof token === 'string' && Date.now() < expiresAt * 1000) return token;
    } catch {
      // Treat invalid session storage like an expired sign-in.
    }
    sessionStorage.removeItem(storageKey);
  }
  return null;
}
