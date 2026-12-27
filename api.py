"""FastAPI BYOK backend for All to Markdown (single URL, file upload, and SSE doc crawler)."""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import tempfile
from pathlib import Path
from typing import AsyncIterator, Literal, Optional
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langchain_openai import ChatOpenAI
from markitdown import MarkItDown
from pydantic import BaseModel, Field

from crawl_documentation import download_html, extract_next_link

PROVIDER_BASE_URLS: dict[str, Optional[str]] = {
    "openai": None,
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_CRAWL_PAGES = 20

app = FastAPI(
    title="All to Markdown API",
    version="1.0.0",
    description="BYOK backend for converting URLs, files, and documentation sites to Markdown.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://www.maximofn.com",
        "https://maximofn.com",
        "http://localhost:4321",
        "http://localhost:3000",
    ],
    allow_origin_regex=r"^https://[a-zA-Z0-9-]+\.vercel\.app$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def validate_public_url(url: str) -> str:
    """Reject non-HTTP(S) schemes and private/loopback hosts to prevent SSRF."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="URL must start with http:// or https://")

    host = parsed.hostname.lower()
    if host in ("localhost", "0.0.0.0", "::1") or host.endswith((".local", ".internal")):
        raise HTTPException(status_code=400, detail="Private or local hosts are not allowed")

    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip_str = info[4][0]
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
            ):
                raise HTTPException(status_code=400, detail="Target host resolves to a private network")
    except HTTPException:
        raise
    except socket.gaierror:
        raise HTTPException(status_code=400, detail=f"Could not resolve hostname: {host}")

    return url.strip()


def build_byok_llm(
    api_key: str,
    provider: str,
    model: str,
    base_url: Optional[str] = None,
) -> ChatOpenAI:
    resolved_base = base_url.strip() if (provider == "custom" and base_url) else PROVIDER_BASE_URLS.get(provider)
    kwargs: dict = {
        "model": model.strip(),
        "api_key": api_key.strip(),
        "timeout": 45,
        "max_retries": 1,
    }
    if resolved_base:
        kwargs["base_url"] = resolved_base
    return ChatOpenAI(**kwargs)


class ConvertUrlRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)


class CrawlRequest(BaseModel):
    start_url: str = Field(..., min_length=8, max_length=2048)
    api_key: str = Field(..., min_length=6, max_length=512)
    provider: Literal["openai", "openrouter", "gemini", "custom"] = "openai"
    model: str = Field(default="gpt-4o-mini", min_length=2, max_length=120)
    base_url: Optional[str] = Field(default=None, max_length=512)
    max_pages: int = Field(default=5, ge=1, le=MAX_CRAWL_PAGES)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "all-to-markdown"}


@app.post("/api/convert-url")
def convert_url(req: ConvertUrlRequest) -> dict:
    url = validate_public_url(req.url)
    try:
        md = MarkItDown()
        result = md.convert(url)
        text = result.text_content or ""
        return {
            "url": url,
            "title": result.title or url,
            "markdown": text,
            "chars": len(text),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Conversion failed: {exc}")


@app.post("/api/convert-file")
async def convert_file(file: UploadFile = File(...)) -> dict:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 15 MB limit")

    suffix = Path(file.filename or "upload.bin").suffix or ".bin"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(data)
            tmp_path = tmp.name

        md = MarkItDown()
        result = md.convert(tmp_path)
        text = result.text_content or ""
        return {
            "filename": file.filename or "document",
            "title": result.title or (file.filename or "document"),
            "markdown": text,
            "chars": len(text),
        }
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not convert file: {exc}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@app.post("/api/crawl")
async def crawl_docs(req: CrawlRequest) -> StreamingResponse:
    start_url = validate_public_url(req.start_url)

    async def event_stream() -> AsyncIterator[str]:
        try:
            llm = build_byok_llm(
                api_key=req.api_key,
                provider=req.provider,
                model=req.model,
                base_url=req.base_url,
            )
        except Exception as exc:
            yield _sse({"type": "error", "message": f"Invalid LLM configuration: {exc}"})
            return

        md = MarkItDown()
        visited: set[str] = set()
        current_url: Optional[str] = start_url
        page_index = 0

        while current_url and page_index < req.max_pages:
            if current_url in visited:
                yield _sse({"type": "status", "message": f"Already visited {current_url}, stopping."})
                break

            try:
                validate_public_url(current_url)
            except HTTPException as exc:
                yield _sse({"type": "error", "message": f"Skipped blocked URL {current_url}: {exc.detail}"})
                break

            visited.add(current_url)
            page_index += 1
            yield _sse({"type": "status", "message": f"[{page_index}/{req.max_pages}] Downloading {current_url}"})

            html = download_html(current_url)
            if not html:
                yield _sse({"type": "error", "message": f"Failed to download {current_url}"})
                break

            try:
                converted = md.convert(current_url)
                markdown_text = converted.text_content or ""
                title = converted.title or current_url
            except Exception as exc:
                yield _sse({"type": "error", "message": f"MarkItDown error on {current_url}: {exc}"})
                break

            next_url: Optional[str] = None
            if page_index < req.max_pages:
                yield _sse({"type": "status", "message": f"[{page_index}/{req.max_pages}] Asking {req.model} for next page link..."})
                try:
                    next_url = extract_next_link(html, current_url, llm)
                except Exception as exc:
                    yield _sse({"type": "error", "message": f"LLM error: {exc}"})
                    yield _sse({
                        "type": "page",
                        "index": page_index,
                        "url": current_url,
                        "title": title,
                        "markdown": markdown_text,
                        "chars": len(markdown_text),
                        "next_url": None,
                    })
                    break

            yield _sse({
                "type": "page",
                "index": page_index,
                "url": current_url,
                "title": title,
                "markdown": markdown_text,
                "chars": len(markdown_text),
                "next_url": next_url,
            })

            current_url = next_url

        yield _sse({"type": "done", "total_pages": page_index})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
