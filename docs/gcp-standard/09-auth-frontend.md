# 09 — Frontend authentication

This document holds the browser half of the standard authentication system (`05-auth-spec.md` defines the
behaviour, `07-auth-api.md` the HTTP contract). Copy it as-is into every application; change copy text and styling,
not the mechanics.

## Behaviour contract

Keep these behaviours when restyling. They are what the end-to-end tests in `10-testing.md` pin down.

| Situation | Required UI behaviour |
|-----------|-----------------------|
| API `401 invalid_credentials` | One generic message on the sign-in form. Never reveal whether the e-mail exists. |
| API `403 email_not_verified` | Show the server message plus a "Send a new confirmation e-mail" button. |
| API `422 weak_password` / `breached_password` | Show the server's message beneath the form. The reset/registration token is **not** consumed, so the user can retry. |
| API `400 incorrect_password` (change password) | Show the message and **keep the session** (the API deliberately avoids 401 here). |
| API `429 rate_limited` | "Too many attempts. Try again in N seconds." using `Retry-After`. |
| API `400 invalid_token` | Say the link is invalid or expired and link to the page that starts the flow again. |
| Any `401` on a request that carried a token | Drop the stored session and show the signed-out UI (`AuthProvider`). A `401` without a token (a failed login) never signs anyone out. |
| `403 forbidden` | "You do not have access to this page." No retry loop. |
| Network error or `5xx` while restoring the session | Do **not** sign the user out. Show "could not reach the server" with a Try again button (`status: 'unavailable'`). |
| Sign out | Call `POST /auth/logout`, delete the token, call Google's `disableAutoSelect()`, **even if the request fails**. |
| Another tab signs in or out | This tab follows (the `storage` event). |
| Register / forgot password / resend | Always show the same neutral confirmation. The UI must not distinguish "taken" from "new". |
| E-mail links | Token read from the URL **fragment**, then removed from the address bar. The verify page needs a click on a button (mail scanners that run JavaScript must not consume the single-use token). |
| Post-login redirect | Only same-site absolute paths (`safeRedirect`). |

## Files

**File: `frontend/src/api/client.ts`**

```ts
import { getToken } from '../auth/tokenStore';

/** The only place that knows where the API lives. Set VITE_API_URL at build time (empty = same origin). */
export const API_URL: string = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '');

// A Cloud Run instance that scales from zero can take several seconds to answer the first request.
const REQUEST_TIMEOUT_MS = 30_000;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter: number | null;

  constructor(status: number, code: string, message: string, retryAfter: number | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

export function isApiError(error: unknown, code?: string): error is ApiError {
  return error instanceof ApiError && (code === undefined || error.code === code);
}

let unauthorizedHandler: (() => void) | null = null;

/** Called when the API rejects a bearer token that was actually sent (expired, revoked, user disabled). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  /** Attach the bearer token when one exists (default true). Public endpoints pass false. */
  auth?: boolean;
  signal?: AbortSignal;
}

interface ErrorEnvelope {
  error?: { code?: unknown; message?: unknown };
}

function retryAfterSeconds(response: Response): number | null {
  const seconds = Number.parseInt(response.headers.get('Retry-After') ?? '', 10);
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : null;
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

function toApiError(response: Response, payload: unknown): ApiError {
  const error = (payload as ErrorEnvelope | null)?.error;
  const code = typeof error?.code === 'string' ? error.code : `http_${response.status}`;
  const message = typeof error?.message === 'string' ? error.message : 'The request failed.';
  return new ApiError(response.status, code, message, retryAfterSeconds(response));
}

/** Typed JSON request. Resolves with the parsed body (undefined for 204) or throws ApiError. */
export async function api<T = void>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, auth = true, signal } = options;
  const token = auth ? getToken() : null;
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  const timeout = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      throw new ApiError(0, 'timeout', 'The server took too long to respond. Please try again.');
    }
    // fetch rejects with a TypeError for DNS, TLS, connection and CORS failures alike.
    throw new ApiError(0, 'network_error', 'Could not reach the server. Check your connection and try again.');
  }

  const payload = response.status === 204 ? null : await readJson(response);
  if (!response.ok) {
    if (response.status === 401 && token) unauthorizedHandler?.();
    throw toApiError(response, payload);
  }
  return payload as T;
}

/** A message that is safe to show to the user for any thrown value. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'rate_limited') {
      return error.retryAfter
        ? `Too many attempts. Try again in ${error.retryAfter} seconds.`
        : 'Too many attempts. Try again later.';
    }
    return error.message;
  }
  return 'Something went wrong. Please try again.';
}
```

**File: `frontend/src/auth/tokenStore.ts`**

```ts
const KEY = 'myapp.session';

interface StoredSession {
  token: string;
  expiresAt: string;
}

// Used only when localStorage is blocked or full, so sign-in still works for this tab.
let memory: StoredSession | null = null;

function read(): StoredSession | null {
  let raw: string | null = null;
  try {
    raw = window.localStorage.getItem(KEY);
  } catch {
    return memory;
  }
  if (raw === null) return memory;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (
      parsed !== null &&
      typeof parsed === 'object' &&
      'token' in parsed &&
      'expiresAt' in parsed &&
      typeof parsed.token === 'string' &&
      typeof parsed.expiresAt === 'string'
    ) {
      return { token: parsed.token, expiresAt: parsed.expiresAt };
    }
  } catch {
    // a corrupt entry counts as signed out
  }
  return null;
}

export function getToken(): string | null {
  const session = read();
  if (!session) return null;
  if (Date.parse(session.expiresAt) <= Date.now()) {
    clearSession();
    return null;
  }
  return session.token;
}

export function setSession(token: string, expiresAt: string): void {
  const session: StoredSession = { token, expiresAt };
  try {
    window.localStorage.setItem(KEY, JSON.stringify(session));
    memory = null;
  } catch {
    memory = session;
  }
}

export function clearSession(): void {
  memory = null;
  try {
    window.localStorage.removeItem(KEY);
  } catch {
    // nothing stored, nothing to remove
  }
}

/** Calls the listener when ANOTHER tab signs in or out (the storage event never fires in the tab that wrote). */
export function onSessionChangedElsewhere(listener: () => void): () => void {
  const handler = (event: StorageEvent) => {
    if (event.key === KEY || event.key === null) listener();
  };
  window.addEventListener('storage', handler);
  return () => window.removeEventListener('storage', handler);
}
```

**File: `frontend/src/auth/types.ts`**

```ts
export interface User {
  id: string;
  email: string;
  display_name: string;
  email_verified: boolean;
  has_password: boolean;
  roles: string[];
  permissions: string[];
  providers: string[];
}

export interface TokenResponse {
  access_token: string;
  token_type: 'bearer';
  absolute_expires_at: string;
}

/** loading: restoring the session. unavailable: the API could not be reached (the session is kept). */
export type AuthStatus = 'loading' | 'authenticated' | 'anonymous' | 'unavailable';

export interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  login: (email: string, password: string) => Promise<void>;
  loginWithGoogle: (credential: string) => Promise<void>;
  logout: () => Promise<void>;
  logoutEverywhere: () => Promise<void>;
  refresh: () => Promise<void>;
  setUser: (user: User) => void;
  /** UI convenience only: the API enforces every permission. */
  can: (permission: string) => boolean;
}
```

**File: `frontend/src/auth/AuthContext.ts`**

```ts
import { createContext } from 'react';
import type { AuthContextValue } from './types';

export const AuthContext = createContext<AuthContextValue | null>(null);
```

**File: `frontend/src/auth/useAuth.ts`**

```ts
import { useContext } from 'react';
import { AuthContext } from './AuthContext';
import type { AuthContextValue } from './types';

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>');
  return value;
}
```

**File: `frontend/src/auth/AuthProvider.tsx`**

```tsx
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, isApiError, setUnauthorizedHandler } from '../api/client';
import { AuthContext } from './AuthContext';
import { clearSession, getToken, onSessionChangedElsewhere, setSession } from './tokenStore';
import type { AuthContextValue, AuthStatus, TokenResponse, User } from './types';

interface State {
  status: AuthStatus;
  user: User | null;
}

const ANONYMOUS: State = { status: 'anonymous', user: null };

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>({ status: 'loading', user: null });

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setState(ANONYMOUS);
      return;
    }
    setState((current) => (current.status === 'unavailable' ? { ...current, status: 'loading' } : current));
    try {
      setState({ status: 'authenticated', user: await api<User>('/auth/me') });
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        clearSession();
        setState(ANONYMOUS);
      } else {
        // The API is unreachable or failing: keep the stored session and let the user retry.
        setState((current) => ({ status: 'unavailable', user: current.user }));
      }
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearSession();
      setState(ANONYMOUS);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    void refresh();
    return onSessionChangedElsewhere(() => void refresh());
  }, [refresh]);

  const adopt = useCallback(async (token: TokenResponse) => {
    setSession(token.access_token, token.absolute_expires_at);
    try {
      setState({ status: 'authenticated', user: await api<User>('/auth/me') });
    } catch (error) {
      clearSession();
      throw error;
    }
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      await adopt(
        await api<TokenResponse>('/auth/login', { method: 'POST', body: { email, password }, auth: false }),
      );
    },
    [adopt],
  );

  const loginWithGoogle = useCallback(
    async (credential: string) => {
      await adopt(
        await api<TokenResponse>('/auth/google', { method: 'POST', body: { credential }, auth: false }),
      );
    },
    [adopt],
  );

  const endSession = useCallback(() => {
    clearSession();
    if (typeof google !== 'undefined') google.accounts.id.disableAutoSelect();
    setState(ANONYMOUS);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api('/auth/logout', { method: 'POST' });
    } catch {
      // the token is dropped locally either way; the server expires it on its own
    }
    endSession();
  }, [endSession]);

  const logoutEverywhere = useCallback(async () => {
    await api('/auth/logout-all', { method: 'POST' });
    endSession();
  }, [endSession]);

  const setUser = useCallback((user: User) => {
    setState((current) => ({ ...current, user }));
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      ...state,
      login,
      loginWithGoogle,
      logout,
      logoutEverywhere,
      refresh,
      setUser,
      can: (permission: string) => state.user?.permissions.includes(permission) ?? false,
    }),
    [state, login, loginWithGoogle, logout, logoutEverywhere, refresh, setUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
```

**File: `frontend/src/auth/RequireAuth.tsx`**

```tsx
import { Alert, Button } from 'react-bootstrap';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { Loading } from '../components/Loading';
import { useAuth } from './useAuth';

/** Layout route: renders its children only for a signed-in user. */
export function RequireAuth() {
  const { status, refresh } = useAuth();
  const location = useLocation();

  if (status === 'loading') return <Loading />;
  if (status === 'unavailable') {
    return (
      <Alert variant="warning" className="mt-4">
        <p className="mb-2">We could not reach the server.</p>
        <Button variant="outline-dark" size="sm" onClick={() => void refresh()}>
          Try again
        </Button>
      </Alert>
    );
  }
  if (status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }
  return <Outlet />;
}
```

**File: `frontend/src/auth/RequirePermission.tsx`**

```tsx
import { Alert } from 'react-bootstrap';
import { Outlet } from 'react-router-dom';
import { useAuth } from './useAuth';

/** Layout route (inside RequireAuth): hides a page from users who lack the permission the API needs. */
export function RequirePermission({ permission }: { permission: string }) {
  const { can } = useAuth();
  if (!can(permission)) {
    return (
      <Alert variant="warning" className="mt-4">
        You do not have access to this page.
      </Alert>
    );
  }
  return <Outlet />;
}
```

**File: `frontend/src/auth/urls.ts`**

```ts
const AUTH_PATHS = ['/login', '/register', '/forgot-password', '/reset-password', '/verify-email'];

/** Accepts only same-site absolute paths, so a crafted value can never send the user elsewhere. */
export function safeRedirect(value: unknown, fallback = '/'): string {
  if (typeof value !== 'string') return fallback;
  if (!value.startsWith('/') || value.startsWith('//') || value.startsWith('/\\')) return fallback;
  const onAuthPage = AUTH_PATHS.some(
    (path) => value === path || value.startsWith(`${path}?`) || value.startsWith(`${path}/`),
  );
  return onAuthPage ? fallback : value;
}

export function readFragmentToken(): string {
  return new URLSearchParams(window.location.hash.replace(/^#/, '')).get('token') ?? '';
}

/** Removes `#token=...` from the address bar and history entry once it has been read. */
export function scrubFragment(): void {
  if (window.location.hash) {
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${window.location.search}`);
  }
}
```

**File: `frontend/src/auth/GoogleSignInButton.tsx`**

```tsx
import { useEffect, useRef, useState } from 'react';

const SCRIPT_SRC = 'https://accounts.google.com/gsi/client';
const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID ?? '';

let scriptPromise: Promise<void> | null = null;
let initialised = false;
let credentialHandler: ((credential: string) => void) | null = null;

function loadScript(): Promise<void> {
  scriptPromise ??= new Promise<void>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => {
      scriptPromise = null;
      reject(new Error('Google sign-in could not be loaded.'));
    };
    document.head.appendChild(script);
  });
  return scriptPromise;
}

/** Renders Google's button. Renders nothing unless VITE_GOOGLE_CLIENT_ID was set at build time. */
export function GoogleSignInButton({ onCredential }: { onCredential: (credential: string) => void }) {
  const container = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    credentialHandler = onCredential;
    return () => {
      if (credentialHandler === onCredential) credentialHandler = null;
    };
  }, [onCredential]);

  useEffect(() => {
    const element = container.current;
    if (!CLIENT_ID || !element) return;
    let cancelled = false;
    loadScript()
      .then(() => {
        if (cancelled) return;
        if (!initialised) {
          google.accounts.id.initialize({
            client_id: CLIENT_ID,
            callback: (response) => credentialHandler?.(response.credential),
          });
          initialised = true;
        }
        google.accounts.id.renderButton(element, {
          type: 'standard',
          theme: 'outline',
          size: 'large',
          text: 'continue_with',
          shape: 'rectangular',
        });
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!CLIENT_ID) return null;
  return (
    <>
      <div ref={container} data-testid="google-signin" className="d-flex justify-content-center" />
      {failed && <p className="text-secondary small text-center mb-0">Google sign-in is unavailable right now.</p>}
    </>
  );
}
```

The Google script is the only third-party code the page loads. The credential it returns is an ID token (a signed
assertion) that the API verifies server-side; the client never decides who the user is.

**File: `frontend/src/components/Loading.tsx`**

```tsx
import { Spinner } from 'react-bootstrap';

export function Loading() {
  return (
    <div className="d-flex justify-content-center py-5">
      <Spinner animation="border" role="status">
        <span className="visually-hidden">Loading…</span>
      </Spinner>
    </div>
  );
}
```

**File: `frontend/src/components/Notice.tsx`**

```tsx
import { Alert } from 'react-bootstrap';

export interface Notice {
  ok: boolean;
  text: string;
}

export function NoticeAlert({ notice }: { notice: Notice | null }) {
  if (!notice) return null;
  return <Alert variant={notice.ok ? 'success' : 'danger'}>{notice.text}</Alert>;
}
```

**File: `frontend/src/pages/Login.tsx`**

```tsx
import { useState, type FormEvent } from 'react';
import { Alert, Button, Card, Form } from 'react-bootstrap';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { api, describeError, isApiError } from '../api/client';
import { GoogleSignInButton } from '../auth/GoogleSignInButton';
import { safeRedirect } from '../auth/urls';
import { useAuth } from '../auth/useAuth';

export function Login() {
  const { status, login, loginWithGoogle } = useAuth();
  const location = useLocation();
  const from = safeRedirect((location.state as { from?: unknown } | null)?.from);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [resent, setResent] = useState(false);

  if (status === 'authenticated') return <Navigate to={from} replace />;

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setResent(false);
    try {
      await action();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(() => login(email.trim(), password));
  }

  async function resend() {
    try {
      await api('/auth/resend-verification', { method: 'POST', body: { email: email.trim() }, auth: false });
      setError(null);
      setResent(true);
    } catch (e) {
      setError(e);
    }
  }

  return (
    <Card className="auth-card mx-auto">
      <Card.Body>
        <h1 className="h4 mb-3">Sign in</h1>
        {error != null && (
          <Alert variant="danger">
            {describeError(error)}
            {isApiError(error, 'email_not_verified') && (
              <div className="mt-2">
                <Button variant="outline-danger" size="sm" onClick={() => void resend()}>
                  Send a new confirmation e-mail
                </Button>
              </div>
            )}
          </Alert>
        )}
        {resent && (
          <Alert variant="success">
            If that address has an account waiting for confirmation, a new e-mail is on its way.
          </Alert>
        )}
        <Form onSubmit={submit}>
          <Form.Group className="mb-3" controlId="login-email">
            <Form.Label>E-mail address</Form.Label>
            <Form.Control
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </Form.Group>
          <Form.Group className="mb-3" controlId="login-password">
            <Form.Label>Password</Form.Label>
            <Form.Control
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Form.Group>
          <Button type="submit" className="w-100" disabled={busy}>
            Sign in
          </Button>
        </Form>
        <div className="mt-3">
          <GoogleSignInButton onCredential={(credential) => void run(() => loginWithGoogle(credential))} />
        </div>
        <div className="d-flex justify-content-between mt-3 small">
          <Link to="/forgot-password">Forgot your password?</Link>
          <Link to="/register">Create an account</Link>
        </div>
      </Card.Body>
    </Card>
  );
}
```

**File: `frontend/src/pages/Register.tsx`**

```tsx
import { useState, type FormEvent } from 'react';
import { Alert, Button, Card, Form } from 'react-bootstrap';
import { Link } from 'react-router-dom';
import { api, describeError } from '../api/client';
import { NoticeAlert, type Notice } from '../components/Notice';

export function Register() {
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [done, setDone] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (password !== confirm) {
      setNotice({ ok: false, text: 'The passwords do not match.' });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      await api('/auth/register', {
        method: 'POST',
        body: { email: email.trim(), password, display_name: displayName.trim() },
        auth: false,
      });
      setDone(true);
    } catch (e) {
      setNotice({ ok: false, text: describeError(e) });
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Card className="auth-card mx-auto">
        <Card.Body>
          <h1 className="h4 mb-3">Check your e-mail</h1>
          <Alert variant="success">
            If that address can be registered, we have sent a message with a confirmation link. Open it, then sign in.
          </Alert>
          <Link to="/login">Back to sign in</Link>
        </Card.Body>
      </Card>
    );
  }

  return (
    <Card className="auth-card mx-auto">
      <Card.Body>
        <h1 className="h4 mb-3">Create an account</h1>
        <NoticeAlert notice={notice} />
        <Form onSubmit={(event) => void submit(event)}>
          <Form.Group className="mb-3" controlId="register-name">
            <Form.Label>Display name (optional)</Form.Label>
            <Form.Control
              autoComplete="name"
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Form.Group>
          <Form.Group className="mb-3" controlId="register-email">
            <Form.Label>E-mail address</Form.Label>
            <Form.Control
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </Form.Group>
          <Form.Group className="mb-3" controlId="register-password">
            <Form.Label>Password</Form.Label>
            <Form.Control
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <Form.Text muted>Use a long passphrase: length matters more than symbols.</Form.Text>
          </Form.Group>
          <Form.Group className="mb-3" controlId="register-confirm">
            <Form.Label>Confirm password</Form.Label>
            <Form.Control
              type="password"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
            />
          </Form.Group>
          <Button type="submit" className="w-100" disabled={busy}>
            Create account
          </Button>
        </Form>
        <div className="mt-3 small">
          Already registered? <Link to="/login">Sign in</Link>
        </div>
      </Card.Body>
    </Card>
  );
}
```

**File: `frontend/src/pages/ForgotPassword.tsx`**

```tsx
import { useState, type FormEvent } from 'react';
import { Alert, Button, Card, Form } from 'react-bootstrap';
import { Link } from 'react-router-dom';
import { api, describeError } from '../api/client';
import { NoticeAlert, type Notice } from '../components/Notice';

export function ForgotPassword() {
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [sent, setSent] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await api('/auth/forgot-password', { method: 'POST', body: { email: email.trim() }, auth: false });
      setSent(true);
    } catch (e) {
      setNotice({ ok: false, text: describeError(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="auth-card mx-auto">
      <Card.Body>
        <h1 className="h4 mb-3">Reset your password</h1>
        {sent ? (
          <Alert variant="success">
            If that address has an account, a link to choose a new password is on its way. It expires in one hour.
          </Alert>
        ) : (
          <>
            <NoticeAlert notice={notice} />
            <Form onSubmit={(event) => void submit(event)}>
              <Form.Group className="mb-3" controlId="forgot-email">
                <Form.Label>E-mail address</Form.Label>
                <Form.Control
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              </Form.Group>
              <Button type="submit" className="w-100" disabled={busy}>
                Send reset link
              </Button>
            </Form>
          </>
        )}
        <div className="mt-3 small">
          <Link to="/login">Back to sign in</Link>
        </div>
      </Card.Body>
    </Card>
  );
}
```

**File: `frontend/src/pages/ResetPassword.tsx`**

```tsx
import { useEffect, useState, type FormEvent } from 'react';
import { Alert, Button, Card, Form } from 'react-bootstrap';
import { Link } from 'react-router-dom';
import { api, describeError, isApiError } from '../api/client';
import { NoticeAlert, type Notice } from '../components/Notice';
import { readFragmentToken, scrubFragment } from '../auth/urls';

export function ResetPassword() {
  const [token] = useState(readFragmentToken);
  useEffect(scrubFragment, []);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [done, setDone] = useState(false);
  const [expired, setExpired] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (password !== confirm) {
      setNotice({ ok: false, text: 'The passwords do not match.' });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      await api('/auth/reset-password', {
        method: 'POST',
        body: { token, new_password: password },
        auth: false,
      });
      setDone(true);
    } catch (e) {
      if (isApiError(e, 'invalid_token')) setExpired(true);
      else setNotice({ ok: false, text: describeError(e) });
    } finally {
      setBusy(false);
    }
  }

  let content;
  if (done) {
    content = (
      <>
        <Alert variant="success">Your password was changed and every device was signed out.</Alert>
        <Link to="/login">Sign in with your new password</Link>
      </>
    );
  } else if (!token || expired) {
    content = (
      <>
        <Alert variant="warning">This link is invalid or has expired.</Alert>
        <Link to="/forgot-password">Request a new link</Link>
      </>
    );
  } else {
    content = (
      <>
        <NoticeAlert notice={notice} />
        <Form onSubmit={(event) => void submit(event)}>
          <Form.Group className="mb-3" controlId="reset-password">
            <Form.Label>New password</Form.Label>
            <Form.Control
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Form.Group>
          <Form.Group className="mb-3" controlId="reset-confirm">
            <Form.Label>Confirm new password</Form.Label>
            <Form.Control
              type="password"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
            />
          </Form.Group>
          <Button type="submit" className="w-100" disabled={busy}>
            Change password
          </Button>
        </Form>
      </>
    );
  }

  return (
    <Card className="auth-card mx-auto">
      <Card.Body>
        <h1 className="h4 mb-3">Choose a new password</h1>
        {content}
      </Card.Body>
    </Card>
  );
}
```

**File: `frontend/src/pages/VerifyEmail.tsx`**

```tsx
import { useEffect, useState } from 'react';
import { Alert, Button, Card } from 'react-bootstrap';
import { Link } from 'react-router-dom';
import { api, describeError } from '../api/client';
import { readFragmentToken, scrubFragment } from '../auth/urls';

type Phase = 'idle' | 'busy' | 'done' | 'failed';

// A button, not an automatic call on page load: mail scanners that execute JavaScript would otherwise
// consume the single-use token before the person clicks the link.
export function VerifyEmail() {
  const [token] = useState(readFragmentToken);
  useEffect(scrubFragment, []);
  const [phase, setPhase] = useState<Phase>('idle');
  const [message, setMessage] = useState('');

  async function confirm() {
    setPhase('busy');
    try {
      await api('/auth/verify-email', { method: 'POST', body: { token }, auth: false });
      setPhase('done');
    } catch (e) {
      setMessage(describeError(e));
      setPhase('failed');
    }
  }

  let content;
  if (!token) {
    content = <Alert variant="warning">This link is incomplete. Open the link from your e-mail again.</Alert>;
  } else if (phase === 'done') {
    content = (
      <>
        <Alert variant="success">Your e-mail address is confirmed.</Alert>
        <Link to="/login">Sign in</Link>
      </>
    );
  } else if (phase === 'failed') {
    content = (
      <>
        <Alert variant="danger">{message}</Alert>
        <p className="small">
          Links expire after 24 hours. <Link to="/login">Sign in</Link> to request a new one.
        </p>
      </>
    );
  } else {
    content = (
      <>
        <p>Confirm that this e-mail address is yours to finish creating the account.</p>
        <Button disabled={phase === 'busy'} onClick={() => void confirm()}>
          Confirm my e-mail address
        </Button>
      </>
    );
  }

  return (
    <Card className="auth-card mx-auto">
      <Card.Body>
        <h1 className="h4 mb-3">Confirm your e-mail</h1>
        {content}
      </Card.Body>
    </Card>
  );
}
```

**File: `frontend/src/pages/Account.tsx`**

```tsx
import { useState, type FormEvent } from 'react';
import { Alert, Badge, Button, Card, Form } from 'react-bootstrap';
import { Link } from 'react-router-dom';
import { api, describeError } from '../api/client';
import { useAuth } from '../auth/useAuth';
import type { User } from '../auth/types';
import { NoticeAlert, type Notice } from '../components/Notice';

export function Account() {
  const { user, setUser, can, logoutEverywhere } = useAuth();
  const [name, setName] = useState(user?.display_name ?? '');
  const [profileNotice, setProfileNotice] = useState<Notice | null>(null);
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [passwordNotice, setPasswordNotice] = useState<Notice | null>(null);
  const [sessionNotice, setSessionNotice] = useState<Notice | null>(null);

  if (!user) return null;

  async function saveProfile(event: FormEvent) {
    event.preventDefault();
    try {
      const updated = await api<User>('/auth/me', { method: 'PATCH', body: { display_name: name.trim() } });
      setUser(updated);
      setProfileNotice({ ok: true, text: 'Profile saved.' });
    } catch (e) {
      setProfileNotice({ ok: false, text: describeError(e) });
    }
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault();
    if (next !== confirm) {
      setPasswordNotice({ ok: false, text: 'The new passwords do not match.' });
      return;
    }
    try {
      await api('/auth/change-password', {
        method: 'POST',
        body: { current_password: current, new_password: next },
      });
      setCurrent('');
      setNext('');
      setConfirm('');
      setPasswordNotice({ ok: true, text: 'Password changed. Your other devices were signed out.' });
    } catch (e) {
      setPasswordNotice({ ok: false, text: describeError(e) });
    }
  }

  async function signOutEverywhere() {
    try {
      await logoutEverywhere();
    } catch (e) {
      setSessionNotice({ ok: false, text: describeError(e) });
    }
  }

  return (
    <div className="d-grid gap-4">
      <h1 className="h3 mb-0">Your account</h1>

      <Card>
        <Card.Header>Profile</Card.Header>
        <Card.Body>
          <NoticeAlert notice={profileNotice} />
          <Form onSubmit={(event) => void saveProfile(event)}>
            <Form.Group className="mb-3" controlId="account-email">
              <Form.Label>E-mail address</Form.Label>
              <Form.Control readOnly value={user.email} />
              {!user.email_verified && <Form.Text className="text-warning">Not confirmed yet.</Form.Text>}
            </Form.Group>
            <Form.Group className="mb-3" controlId="account-name">
              <Form.Label>Display name</Form.Label>
              <Form.Control
                value={name}
                maxLength={100}
                disabled={!can('profile.update')}
                onChange={(event) => setName(event.target.value)}
              />
            </Form.Group>
            <div className="mb-3 d-flex flex-wrap gap-2 align-items-center">
              <span className="text-secondary small">Roles</span>
              {user.roles.map((role) => (
                <Badge key={role} bg="secondary">
                  {role}
                </Badge>
              ))}
              <span className="text-secondary small ms-3">Sign-in methods</span>
              {user.providers.map((provider) => (
                <Badge key={provider} bg="info" text="dark">
                  {provider}
                </Badge>
              ))}
            </div>
            <Button type="submit" disabled={!can('profile.update') || name.trim() === user.display_name}>
              Save
            </Button>
          </Form>
        </Card.Body>
      </Card>

      <Card>
        <Card.Header>Password</Card.Header>
        <Card.Body>
          {user.has_password ? (
            <>
              <NoticeAlert notice={passwordNotice} />
              <Form onSubmit={(event) => void changePassword(event)}>
                <Form.Group className="mb-3" controlId="account-current">
                  <Form.Label>Current password</Form.Label>
                  <Form.Control
                    type="password"
                    autoComplete="current-password"
                    required
                    value={current}
                    onChange={(event) => setCurrent(event.target.value)}
                  />
                </Form.Group>
                <Form.Group className="mb-3" controlId="account-new">
                  <Form.Label>New password</Form.Label>
                  <Form.Control
                    type="password"
                    autoComplete="new-password"
                    required
                    value={next}
                    onChange={(event) => setNext(event.target.value)}
                  />
                </Form.Group>
                <Form.Group className="mb-3" controlId="account-confirm">
                  <Form.Label>Confirm new password</Form.Label>
                  <Form.Control
                    type="password"
                    autoComplete="new-password"
                    required
                    value={confirm}
                    onChange={(event) => setConfirm(event.target.value)}
                  />
                </Form.Group>
                <Button type="submit">Change password</Button>
              </Form>
            </>
          ) : (
            <Alert variant="info" className="mb-0">
              This account signs in with Google and has no password. To add one, use{' '}
              <Link to="/forgot-password">Forgot your password?</Link>
            </Alert>
          )}
        </Card.Body>
      </Card>

      <Card>
        <Card.Header>Sessions</Card.Header>
        <Card.Body>
          <NoticeAlert notice={sessionNotice} />
          <p className="text-secondary">Signs you out on every device, including this one.</p>
          <Button variant="outline-danger" onClick={() => void signOutEverywhere()}>
            Sign out of all devices
          </Button>
        </Card.Body>
      </Card>
    </div>
  );
}
```

**File: `frontend/src/pages/AdminUsers.tsx`**

```tsx
import { useEffect, useState } from 'react';
import { Alert, Badge, Button, Form, Table } from 'react-bootstrap';
import { api, describeError } from '../api/client';
import { useAuth } from '../auth/useAuth';
import { Loading } from '../components/Loading';

interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  status: 'active' | 'disabled';
  email_verified: boolean;
  roles: string[];
  created_at: string;
  last_login_at: string | null;
}

interface UserPage {
  items: AdminUser[];
  total: number;
  limit: number;
  offset: number;
}

interface Patch {
  status?: 'active' | 'disabled';
  roles?: string[];
}

const PAGE_SIZE = 25;

export function AdminUsers() {
  const { user: me, can } = useAuth();
  const manage = can('users.manage');
  const [page, setPage] = useState<UserPage | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api<UserPage>(`/admin/users?limit=${PAGE_SIZE}&offset=${offset}`, { signal: controller.signal })
      .then((loaded) => {
        setPage(loaded);
        setError(null);
      })
      .catch((e: unknown) => {
        if (!controller.signal.aborted) setError(describeError(e));
      });
    return () => controller.abort();
  }, [offset]);

  async function update(target: AdminUser, patch: Patch) {
    setNotice(null);
    try {
      const updated = await api<AdminUser>(`/admin/users/${target.id}`, { method: 'PATCH', body: patch });
      setPage((current) =>
        current ? { ...current, items: current.items.map((u) => (u.id === updated.id ? updated : u)) } : current,
      );
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function revoke(target: AdminUser) {
    setNotice(null);
    try {
      await api(`/admin/users/${target.id}/revoke-sessions`, { method: 'POST' });
      setNotice(`${target.email} was signed out everywhere.`);
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  function toggleAdmin(target: AdminUser) {
    const isAdmin = target.roles.includes('admin');
    const roles = isAdmin ? target.roles.filter((role) => role !== 'admin') : [...target.roles, 'admin'];
    void update(target, { roles });
  }

  return (
    <>
      <h1 className="h3 mb-3">Users</h1>
      {error && <Alert variant="danger">{error}</Alert>}
      {notice && <Alert variant="success">{notice}</Alert>}
      {page === null && !error && <Loading />}
      {page && (
        <>
          <Table responsive hover size="sm" className="align-middle">
            <thead>
              <tr>
                <th>User</th>
                <th>Status</th>
                <th>Administrator</th>
                <th>Last sign-in</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {page.items.map((u) => {
                const self = u.id === me?.id;
                return (
                  <tr key={u.id}>
                    <td>
                      <div>{u.email}</div>
                      <div className="text-secondary small">
                        {u.display_name}
                        {!u.email_verified && <Badge bg="warning" text="dark" className="ms-2">unverified</Badge>}
                      </div>
                    </td>
                    <td>
                      <Badge bg={u.status === 'active' ? 'success' : 'secondary'}>{u.status}</Badge>
                    </td>
                    <td>
                      <Form.Check
                        type="switch"
                        id={`admin-${u.id}`}
                        aria-label={`Administrator: ${u.email}`}
                        checked={u.roles.includes('admin')}
                        disabled={!manage || self}
                        onChange={() => toggleAdmin(u)}
                      />
                    </td>
                    <td className="small">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : 'never'}</td>
                    <td className="text-end">
                      <Button
                        size="sm"
                        variant="outline-secondary"
                        className="me-2"
                        disabled={!manage || self}
                        onClick={() => void update(u, { status: u.status === 'active' ? 'disabled' : 'active' })}
                      >
                        {u.status === 'active' ? 'Disable' : 'Enable'}
                      </Button>
                      <Button
                        size="sm"
                        variant="outline-danger"
                        disabled={!manage}
                        onClick={() => void revoke(u)}
                      >
                        Sign out everywhere
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          <div className="d-flex justify-content-between align-items-center">
            <span className="text-secondary small">
              {page.total === 0 ? 'No users' : `${page.offset + 1}–${page.offset + page.items.length} of ${page.total}`}
            </span>
            <div className="d-flex gap-2">
              <Button
                size="sm"
                variant="outline-secondary"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline-secondary"
                disabled={offset + PAGE_SIZE >= page.total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      )}
    </>
  );
}
```

## Why these choices

* **`api()` is the single choke point.** Token attachment, error-envelope parsing, `Retry-After`, timeouts and the
  "401 with a token means the session is dead" rule live in one function, so a page cannot forget them.
* **Session restore never signs the user out on a flaky network.** Only a definite `401` clears the stored token.
* **Single-use tokens are handled gently.** Reset keeps the token usable after a weak-password rejection; verification
  needs a click so link scanners cannot burn it.
* **`useAuth().can()` is cosmetic.** Every permission is re-checked by the API; a user who edits the UI state gains
  nothing.
* **Switching to cookie mode (decision D4)** changes only `client.ts` (send `credentials: 'include'`, drop the
  `Authorization` header and `tokenStore`) and `AuthProvider` (no token to adopt); pages and guards stay the same. The
  server-side changes are listed in `05-auth-spec.md`.
