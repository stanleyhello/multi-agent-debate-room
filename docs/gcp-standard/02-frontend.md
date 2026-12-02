# 02 — Frontend: React, TypeScript, Bootstrap/SCSS on Firebase Hosting

The frontend is a static single-page application. It holds **no secrets**, talks to the mid-tier over HTTPS with a
bearer token, and is deployed to Firebase Hosting from `frontend/dist`.

## Requirements

| ID | Requirement |
|----|-------------|
| FE-1 | Stack: Vite, React 19, TypeScript, `react-router-dom` 7, Bootstrap 5.3 **through SCSS**, `react-bootstrap` for behaviour. No MUI, Emotion, Tailwind, Chakra or other UI kit; no CSS-in-JS. |
| FE-2 | TypeScript is strict: `strict`, `noUncheckedIndexedAccess`, `verbatimModuleSyntax`, `allowJs: false`. Every source file is `.ts`/`.tsx`. No `any`, no `@ts-ignore`/`@ts-expect-error` without a one-line reason. `npm run build` runs the type-check first, so a type error fails CI. |
| FE-3 | **One API module.** `src/api/client.ts` is the only code that calls `fetch`. The API base URL comes from `VITE_API_URL` in that file and nowhere else (the reference app repeats `apiUrl` in five files). Pages never build `Authorization` headers. |
| FE-4 | Bootstrap is compiled from SCSS in `src/styles/main.scss`: variable overrides first, then `@import "bootstrap/scss/bootstrap"`, then application styles. Never import a compiled `bootstrap.min.css`, never import `bootstrap/dist/js` (react-bootstrap supplies the behaviour), prefer utility classes over bespoke CSS. |
| FE-5 | Build-time configuration only through `VITE_*` variables. **Everything in the bundle is public**; never place a secret, a service-account key or a private URL in it. |
| FE-6 | Firebase Hosting serves `frontend/dist` with a SPA rewrite, a Content-Security-Policy and the other security headers below, immutable caching for the hashed files under `/assets/` and `no-cache` for every other response, because the HTML document is served for `/` and for every client-side route. |
| FE-7 | Authentication state lives in `AuthProvider` (`09-auth-frontend.md`). Route guards are layout routes. Hiding a menu item is a convenience; the API is the only enforcement. |
| FE-8 | Accessibility baseline: every input has a visible `<Form.Label>` bound with `controlId`; spinners have `role="status"`; errors render in a react-bootstrap `<Alert>` (which has `role="alert"`). |
| FE-9 | End-to-end tests are Playwright against `vite preview` of a **fresh** build (`npm run build:e2e`). A stale `dist` makes tests exercise old code. |
| FE-10 | Links that carry secrets (verify e-mail, reset password) put the token in the URL **fragment** (`#token=`), never the query string, so it is not sent to any server or written to access logs (`05-auth-spec.md`, AU-12). |

## What to do with the source application's UI

| Source application has | Convert to |
|------------------------|------------|
| Create React App, webpack, Parcel, Next.js SPA export | Vite (`vite.config.ts` below) |
| `.js`/`.jsx` files | `.ts`/`.tsx`, one file at a time, typing props and API payloads (`interface`, not `any`) |
| MUI, Emotion, Chakra, Ant, Tailwind, styled-components | `react-bootstrap` components + Bootstrap utility classes + SCSS variables. Port **behaviour and layout**, not pixel values. |
| Compiled `bootstrap.css`, CDN `<link>` | `main.scss` import |
| `fetch`/`axios` calls scattered in components | calls to `api()` from `src/api/client.ts`; keep one typed function per endpoint if the source had a service layer |
| A shared password, `localStorage.authed = '1'` or a hard-coded user | the real authentication in `09-auth-frontend.md` (delete the old gate; do not keep both) |
| Redux/Zustand/MobX | keep it if the application is large and uses it well; otherwise convert to React state + context. Do not add a state library to a small app. |
| Server-side rendering | out of scope: Firebase Hosting serves static files. Convert to client rendering, or stop and ask (decision D1 in `01-conversion-playbook.md`). |

## Layout

```text
firebase.json                   (repository root)
frontend/
  package.json  tsconfig.json  tsconfig.node.json  vite.config.ts  playwright.config.ts
  index.html  .env.example  .env.e2e
  src/
    main.tsx  App.tsx  vite-env.d.ts
    api/client.ts                          09-auth-frontend.md
    auth/…                                 09-auth-frontend.md
    components/Layout.tsx  Loading.tsx     this document / 09
    pages/Home.tsx  NotFound.tsx  Notes.tsx   this document
    pages/Login.tsx … Account.tsx  AdminUsers.tsx   09-auth-frontend.md
    styles/main.scss
  e2e/env.ts  support.ts  smoke.spec.ts  auth.spec.ts      10-testing.md
```

## Files

**File: `frontend/package.json`**

```json
{
  "name": "myapp-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "engines": {
    "node": ">=22"
  },
  "scripts": {
    "dev": "vite",
    "typecheck": "tsc --noEmit -p tsconfig.json && tsc --noEmit -p tsconfig.node.json",
    "build": "npm run typecheck && vite build",
    "build:e2e": "npm run typecheck && vite build --mode e2e --outDir dist-e2e --emptyOutDir",
    "preview": "vite preview --host 127.0.0.1 --port 4173 --strictPort",
    "preview:e2e": "vite preview --mode e2e --outDir dist-e2e --host 127.0.0.1 --port 4173 --strictPort",
    "test": "playwright test"
  },
  "dependencies": {
    "bootstrap": "^5.3.8",
    "react": "^19.3.0",
    "react-bootstrap": "^2.10.10",
    "react-dom": "^19.3.0",
    "react-router-dom": "^7.18.4"
  },
  "devDependencies": {
    "@playwright/test": "1.64.0",
    "@types/google.accounts": "^0.0.18",
    "@types/node": "^22.0.0",
    "@types/react": "^19.2.0",
    "@types/react-dom": "^19.2.0",
    "@vitejs/plugin-react": "^5.0.4",
    "sass": "^1.90.0",
    "typescript": "^5.9.3",
    "vite": "^8.3.4"
  }
}
```

The standard ships no lockfile. The first `npm install` creates `package-lock.json`; commit it, and use `npm ci` from then
on (CI always does, and `npm ci` refuses to run without the lockfile). Keep `@playwright/test` pinned exactly: the browser
build that `npx playwright install` downloads must match the library version.

**File: `frontend/tsconfig.json`**

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "jsx": "react-jsx",
    "types": ["vite/client", "google.accounts"],
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noImplicitOverride": true,
    "noFallthroughCasesInSwitch": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "verbatimModuleSyntax": true,
    "isolatedModules": true,
    "allowJs": false,
    "skipLibCheck": true,
    "noEmit": true,
    "useDefineForClassFields": true
  },
  "include": ["src"]
}
```

**File: `frontend/tsconfig.node.json`**

```json
{
  "compilerOptions": {
    "target": "ES2023",
    "lib": ["ES2023"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "types": ["node"],
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "verbatimModuleSyntax": true,
    "isolatedModules": true,
    "skipLibCheck": true,
    "noEmit": true
  },
  "include": ["vite.config.ts", "playwright.config.ts", "e2e"]
}
```

**File: `frontend/vite.config.ts`**

```ts
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', port: 5173, strictPort: true },
  build: { target: 'es2022' },
  css: {
    preprocessorOptions: {
      scss: {
        // Bootstrap 5.3 still uses @import and global Sass functions. Silence exactly those
        // deprecations (remove this block when Bootstrap 6 ships), and anything inside node_modules.
        // Do not add 'mixed-decls': Sass 1.108 reports it as obsolete and prints a warning for silencing it.
        silenceDeprecations: ['import', 'color-functions', 'global-builtin'],
        quietDeps: true,
      },
    },
  },
});
```

**File: `frontend/index.html`**

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>MyApp</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

No inline scripts or styles: the Content-Security-Policy below forbids them.

**File: `frontend/.env.example`**

```bash
# Copy to frontend/.env.local (git-ignored). Read at build time; everything here ends up in the public bundle.
VITE_API_URL=http://127.0.0.1:8080
# Optional: enables the "Continue with Google" button (the same value as the API's GOOGLE_OAUTH_CLIENT_ID).
# VITE_GOOGLE_CLIENT_ID=<web client id>.apps.googleusercontent.com
```

**File: `frontend/.env.e2e`**

```bash
# Loaded by `vite build --mode e2e` only. Contains no secrets and is committed.
VITE_API_URL=http://127.0.0.1:8080
```

**File: `frontend/src/vite-env.d.ts`**

```ts
/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL: string;
  readonly VITE_GOOGLE_CLIENT_ID?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
```

**File: `frontend/src/main.tsx`**

```tsx
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { App } from './App';
import { AuthProvider } from './auth/AuthProvider';
import './styles/main.scss';

const container = document.getElementById('root');
if (!container) throw new Error('Missing #root element');

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
```

**File: `frontend/src/App.tsx`**

```tsx
import { Route, Routes } from 'react-router-dom';
import { RequireAuth } from './auth/RequireAuth';
import { RequirePermission } from './auth/RequirePermission';
import { Layout } from './components/Layout';
import { Account } from './pages/Account';
import { AdminUsers } from './pages/AdminUsers';
import { ForgotPassword } from './pages/ForgotPassword';
import { Home } from './pages/Home';
import { Login } from './pages/Login';
import { NotFound } from './pages/NotFound';
import { Notes } from './pages/Notes';
import { Register } from './pages/Register';
import { ResetPassword } from './pages/ResetPassword';
import { VerifyEmail } from './pages/VerifyEmail';

// Add the converted application's routes inside <RequireAuth>, each wrapped in the
// <RequirePermission> that matches the permission its API endpoints require.
export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="login" element={<Login />} />
        <Route path="register" element={<Register />} />
        <Route path="forgot-password" element={<ForgotPassword />} />
        <Route path="reset-password" element={<ResetPassword />} />
        <Route path="verify-email" element={<VerifyEmail />} />
        <Route element={<RequireAuth />}>
          <Route path="account" element={<Account />} />
          <Route element={<RequirePermission permission="notes.read" />}>
            <Route path="notes" element={<Notes />} />
          </Route>
          <Route element={<RequirePermission permission="users.read" />}>
            <Route path="admin/users" element={<AdminUsers />} />
          </Route>
        </Route>
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
```

**File: `frontend/src/components/Layout.tsx`**

```tsx
import { Button, Container, Nav, Navbar } from 'react-bootstrap';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/useAuth';

export function Layout() {
  const { status, user, can, logout } = useAuth();
  const navigate = useNavigate();

  async function signOut() {
    await logout();
    navigate('/login');
  }

  return (
    <>
      <Navbar expand="md" bg="dark" data-bs-theme="dark">
        <Container>
          <Navbar.Brand as={NavLink} to="/">
            MyApp
          </Navbar.Brand>
          <Navbar.Toggle aria-controls="main-nav" />
          <Navbar.Collapse id="main-nav">
            <Nav className="me-auto">
              {can('notes.read') && (
                <Nav.Link as={NavLink} to="/notes">
                  Notes
                </Nav.Link>
              )}
              {can('users.read') && (
                <Nav.Link as={NavLink} to="/admin/users">
                  Users
                </Nav.Link>
              )}
            </Nav>
            <Nav className="align-items-md-center gap-md-2">
              {status === 'authenticated' && user && (
                <>
                  <Nav.Link as={NavLink} to="/account">
                    {user.display_name || user.email}
                  </Nav.Link>
                  <Button variant="outline-light" size="sm" onClick={() => void signOut()}>
                    Sign out
                  </Button>
                </>
              )}
              {status === 'anonymous' && (
                <>
                  <Nav.Link as={NavLink} to="/login">
                    Sign in
                  </Nav.Link>
                  <Nav.Link as={NavLink} to="/register">
                    Create account
                  </Nav.Link>
                </>
              )}
            </Nav>
          </Navbar.Collapse>
        </Container>
      </Navbar>
      <Container as="main" className="py-4">
        <Outlet />
      </Container>
    </>
  );
}
```

**File: `frontend/src/pages/Home.tsx`**

```tsx
import { Link } from 'react-router-dom';
import { useAuth } from '../auth/useAuth';

// A router <Link> carrying Bootstrap's button classes. react-bootstrap's <Button as={Link}> does not
// typecheck, and the markup is identical.
export function Home() {
  const { status, user } = useAuth();
  return (
    <div className="py-5 text-center">
      <h1 className="display-5 fw-bold">MyApp</h1>
      <p className="lead text-secondary">Replace this page with the converted application's home screen.</p>
      {status === 'authenticated' && user && (
        <p>
          Signed in as <strong>{user.email}</strong>.
        </p>
      )}
      {status === 'anonymous' && (
        <div className="d-flex justify-content-center gap-2">
          <Link className="btn btn-primary" to="/login">
            Sign in
          </Link>
          <Link className="btn btn-outline-primary" to="/register">
            Create account
          </Link>
        </div>
      )}
    </div>
  );
}
```

**File: `frontend/src/pages/NotFound.tsx`**

```tsx
import { Link } from 'react-router-dom';

export function NotFound() {
  return (
    <div className="py-5 text-center">
      <h1 className="h3">Page not found</h1>
      <p className="text-secondary">That address does not exist.</p>
      <Link to="/">Back to the home page</Link>
    </div>
  );
}
```

**File: `frontend/src/pages/Notes.tsx`**

```tsx
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Alert, Button, Card, Form, ListGroup } from 'react-bootstrap';
import { api, describeError } from '../api/client';
import { useAuth } from '../auth/useAuth';
import { Loading } from '../components/Loading';

interface Note {
  id: number;
  title: string;
  body: string;
  created_at: string;
  updated_at: string;
}

// The worked example from 08-auth-ops-and-example.md. Copy its shape for each converted feature.
export function Notes() {
  const { can } = useAuth();
  const [notes, setNotes] = useState<Note[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      setNotes(await api<Note[]>('/notes', { signal }));
      setError(null);
    } catch (e) {
      if (!signal.aborted) setError(describeError(e));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function add(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const note = await api<Note>('/notes', { method: 'POST', body: { title, body } });
      setNotes((current) => [note, ...(current ?? [])]);
      setTitle('');
      setBody('');
      setError(null);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: number) {
    try {
      await api(`/notes/${id}`, { method: 'DELETE' });
      setNotes((current) => (current ?? []).filter((note) => note.id !== id));
    } catch (e) {
      setError(describeError(e));
    }
  }

  return (
    <>
      <h1 className="h3 mb-3">Notes</h1>
      {error && <Alert variant="danger">{error}</Alert>}
      {can('notes.write') && (
        <Card className="mb-4">
          <Card.Body>
            <Form onSubmit={(event) => void add(event)}>
              <Form.Group className="mb-3" controlId="note-title">
                <Form.Label>Title</Form.Label>
                <Form.Control
                  value={title}
                  maxLength={200}
                  required
                  onChange={(event) => setTitle(event.target.value)}
                />
              </Form.Group>
              <Form.Group className="mb-3" controlId="note-body">
                <Form.Label>Text</Form.Label>
                <Form.Control
                  as="textarea"
                  rows={3}
                  value={body}
                  maxLength={10000}
                  onChange={(event) => setBody(event.target.value)}
                />
              </Form.Group>
              <Button type="submit" disabled={busy || !title.trim()}>
                Add note
              </Button>
            </Form>
          </Card.Body>
        </Card>
      )}
      {notes === null && !error && <Loading />}
      {notes?.length === 0 && <p className="text-secondary">No notes yet.</p>}
      <ListGroup>
        {notes?.map((note) => (
          <ListGroup.Item key={note.id} className="d-flex justify-content-between align-items-start gap-3">
            <div>
              <div className="fw-semibold">{note.title}</div>
              <div className="text-secondary text-break preserve-lines">{note.body}</div>
            </div>
            {can('notes.write') && (
              <Button
                variant="outline-danger"
                size="sm"
                aria-label={`Delete ${note.title}`}
                onClick={() => void remove(note.id)}
              >
                Delete
              </Button>
            )}
          </ListGroup.Item>
        ))}
      </ListGroup>
    </>
  );
}
```

The CSP forbids inline `style="..."` attributes written into markup (`index.html`, server-rendered HTML). Prefer a
class in `main.scss` (see `.preserve-lines`) or a Bootstrap utility over a `style` prop.

**File: `frontend/src/styles/main.scss`**

```scss
// 1. Brand: override any Bootstrap variable here, BEFORE the import.
$primary: #0b5ed7;
$font-family-sans-serif: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;

// 2. Bootstrap. To shrink the CSS, replace this line with the individual partials you use
//    (functions, variables, maps, mixins, root, reboot, containers, grid, buttons, forms, ...).
@import "bootstrap/scss/bootstrap";

// 3. Application styles (keep this short; prefer Bootstrap utility classes).
.auth-card {
  max-width: 28rem;
}

.preserve-lines {
  white-space: pre-wrap;
}
```

**File: `firebase.json`**

```json
{
  "hosting": {
    "public": "frontend/dist",
    "ignore": ["firebase.json", "**/.*", "**/node_modules/**"],
    "rewrites": [{ "source": "**", "destination": "/index.html" }],
    "headers": [
      {
        "source": "**",
        "headers": [
          {
            "key": "Content-Security-Policy",
            "value": "default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client; style-src 'self' https://accounts.google.com/gsi/style; img-src 'self' data:; connect-src 'self' __API_ORIGIN__ https://accounts.google.com/gsi/; frame-src https://accounts.google.com/gsi/; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
          },
          { "key": "X-Content-Type-Options", "value": "nosniff" },
          { "key": "Referrer-Policy", "value": "strict-origin-when-cross-origin" },
          { "key": "Permissions-Policy", "value": "camera=(), microphone=(), geolocation=()" },
          { "key": "Cross-Origin-Opener-Policy", "value": "same-origin-allow-popups" },
          { "key": "Cache-Control", "value": "no-cache" }
        ]
      },
      {
        "source": "/assets/**",
        "headers": [{ "key": "Cache-Control", "value": "public, max-age=31536000, immutable" }]
      }
    ]
  }
}
```

Header rules match the **requested** path, before any rewrite. A rule for `/index.html` would therefore miss `/` and every
deep link such as `/login`, which Hosting answers with `index.html` through the rewrite, and the browser would keep that
document for Hosting's default hour: after a release, a returning visitor could load the old document, which points at
hashed files that no longer exist. So `no-cache` rides on the catch-all rule (the browser revalidates the cheap HTML on each
visit) and the `/assets/**` rule, which comes **after** it, overrides it for the content-hashed files that never change.
Keep that order. Hosting applies matching rules in the order written; the first deploy confirms that a later rule wins
(`13-checklists-and-pitfalls.md`, "Verify after the first deploy", the item "The live site: smoke test and headers").

`__API_ORIGIN__` is a placeholder that CI replaces with the real Cloud Run origin (for example
`https://myapp-api-abc123-uw.a.run.app`, no trailing slash) **before** `firebase deploy`. CI fails the release if
`firebase.json` has no placeholder left to replace, because the page could then never call the API (`12-cicd.md`).
If you serve the API from the same origin (cookie mode,
decision D4) replace it with `'self'`. If the application does not use "Sign in with Google", delete every
`accounts.google.com` source and the `Cross-Origin-Opener-Policy` header.

**File: `frontend/playwright.config.ts`**

```ts
import { defineConfig, devices } from '@playwright/test';
import { ADMIN_EMAIL, API_URL, IS_LIVE, OUTBOX_DIR, WEB_URL } from './e2e/env';

// The interpreter that has midtier/requirements-dev.txt installed.
const python = process.env.E2E_PYTHON ?? 'python';
// A local PostgreSQL superuser. The test API creates, uses and drops its own database with it.
const adminDsn = process.env.TEST_ADMIN_DSN ?? 'postgresql://postgres:postgres@127.0.0.1:5432/postgres';

export default defineConfig({
  testDir: './e2e',
  // With E2E_BASE_URL set, only the credential-free smoke tests run, against that deployed site.
  testMatch: IS_LIVE ? /smoke\.spec\.ts$/ : /\.spec\.ts$/,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: { baseURL: WEB_URL, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: IS_LIVE
    ? undefined
    : [
        {
          command: 'npm run build:e2e && npm run preview:e2e',
          url: WEB_URL,
          reuseExistingServer: false,
          timeout: 180_000,
        },
        {
          // Builds a fresh database, creates the first administrator, serves the API (10-testing.md).
          command: `${python} -m tests.e2e_server`,
          cwd: '../midtier',
          url: `${API_URL}/health`,
          reuseExistingServer: false,
          timeout: 90_000,
          // SIGINT lets uvicorn finish and Python run its exit hooks, which drop the throw-away database.
          // (Uvicorn re-raises SIGTERM with the default action, so that signal would skip the hooks.) Ignored on
          // Windows; the next run replaces a database left behind.
          gracefulShutdown: { signal: 'SIGINT', timeout: 10_000 },
          env: {
            TEST_ADMIN_DSN: adminDsn,
            APP_BASE_URL: WEB_URL,
            EMAIL_OUTBOX_DIR: OUTBOX_DIR,
            E2E_ADMIN_EMAIL: ADMIN_EMAIL,
          },
        },
      ],
});
```

## Local development

```bash
# 1. database + API: see 04-backend-postgres.md "Local workflow" (API on http://127.0.0.1:8080)
cd frontend
cp .env.example .env.local          # Windows: Copy-Item .env.example .env.local
npm ci                               # a new project has no package-lock.json yet: run `npm install` once and commit it
npm run dev                          # http://127.0.0.1:5173 (already in the API's CORS_ORIGINS)
```

`npm run build` must finish without type errors and without Sass warnings from your own files (Bootstrap's own
deprecation notices are silenced in `vite.config.ts`). `npm test` builds the e2e bundle, starts `vite preview` and a test
API, and runs Playwright (`10-testing.md`). It needs PostgreSQL running and `TEST_ADMIN_DSN` pointing at a local
superuser; the test API builds, uses and drops its own database, so your development data is never touched.

## Security notes specific to the browser

* **Token storage.** The bearer token is kept in `localStorage` (`09-auth-frontend.md`), which any script running on the
  page can read. The mitigations are the strict CSP above (no inline script, a short allow-list), no third-party
  scripts other than Google's sign-in library, short idle and absolute lifetimes, server-side revocation, and
  never rendering untrusted HTML (React escapes by default: do not use `dangerouslySetInnerHTML` with user data).
  If the risk assessment rejects this, use cookie mode (decision D4, `05-auth-spec.md`).
* **Open redirects.** The post-login destination is validated by `safeRedirect()`; reuse it for any redirect target
  taken from the URL or state.
* **Clickjacking.** `frame-ancestors 'none'` in the CSP; do not weaken it to embed the app.
