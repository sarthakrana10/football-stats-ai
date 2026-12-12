# Python backend and sync, TypeScript page

The backend is a Python FastAPI app, the sync job is a Python script, and the page is a TypeScript React app. All of it lives in one repository: the page and the API deploy together on Vercel, and the sync job runs on GitHub Actions. We chose Python for everything that touches data (the sync, the Question type calculations, the AI calls) and accepted a second language for the page, because the page needs full control over the chat, the Candidates list and the Proof tables.

## Considered Options

- **TypeScript everywhere (Next.js)**: one language and the smoothest Vercel setup, but it moves the data and sync code out of Python.
- **Streamlit**: one language, but little control over the UI, and its free hosting sleeps when idle, so a visitor waits for it to wake up.
