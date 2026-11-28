# Reusing This Application in Another Project

Using this app as a reference is a good idea, but copying the whole working folder in as-is is not the best way to do it.

## What’s in the folder now

- **It’s large.** About 760 MB on disk, but git tracks about 166 files. Most of the size is installed dependencies: `.venv` is 579 MB (24,553 files) and `frontend\node_modules` is 176 MB (62,694 files). There’s also `.git`, `dist`, and `__pycache__`.
- **It contains secrets.** There are real `.env` files in `backend\.env` and `midtier\ms_debate_orch\.env`. If the new repo’s `.gitignore` doesn’t match this one, they could get committed. The `midtier\` folder has no tracked code at all, only a virtualenv, `__pycache__`, and that `.env`.
- **The nested `.git` folder causes trouble.** The parent repo treats the copy as an embedded repository, so its files won’t be committed normally.
- **The new app’s tools may pick up the copy.** Its TypeScript, linting, test discovery, and Vite setup can find the second `package.json`, `tsconfig.json`, and test folders. A coding agent may also edit the copy, or import directly from `/app-theme/`. Either way, the new app ends up depending on a folder that was supposed to be temporary.
- **The visual design isn’t self-contained.** If “theme” means the look, it’s spread across [`frontend/src/style.css`](frontend/src/style.css) (22 CSS variables) and four styling libraries: MUI, Emotion, Bootstrap, and react-bootstrap (see [`frontend/package.json`](frontend/package.json)).
- **Features depend on this backend.** Four files point at `VITE_API_URL`, defaulting to `http://127.0.0.1:8080`, and eight files call `fetch`. Copying a page won’t work unless you also bring its backend endpoints or adapt it to your own API.

## A better approach

1. **Best option: don’t copy anything.** Open both projects in one VS Code workspace (File > Add Folder to Workspace). The agent can read this app and write into the new one, and nothing is duplicated.
2. **If you want a copy, export only the tracked files:**
   ```powershell
   git archive --format=zip -o ..\debate-room-ref.zip HEAD
   ```
   I tested this: the zip is 6.93 MB and contains no `.env`, `node_modules`, or `.venv` files. Unzip it into something like `reference/debate-room/`. In the new app, add that folder to `.gitignore` and exclude it from the TypeScript, lint, and test settings. Delete it once the port is done.
3. **Give the agent narrow, specific instructions.** Name the features you want, for example “the debate transcript UI and its `/debate` endpoint.” Tell it to treat the reference folder as read-only and never import from it, and to adapt the code into the new app’s own structure and styling library. Port one feature at a time, and run the new app’s tests after each.
4. **If both apps will keep changing and need to share code,** pull the shared parts into a separate package instead of copying them.

This repo is a team project under `stanleyhello` and has no LICENSE file, so check with your teammates or course policy before reusing the code elsewhere.
