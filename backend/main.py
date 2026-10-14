from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://project-ae205225-2ad4-4410-9fd.web.app",
        "https://project-ae205225-2ad4-4410-9fd.firebaseapp.com",
    ],
    allow_methods=["GET"],
    allow_headers=[],
    allow_credentials=False,
)


@app.get("/health")
def health():
    return {"status": "ok"}
