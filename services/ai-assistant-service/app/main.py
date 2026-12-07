from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from qdrant_client.http.exceptions import ApiException

from app.config import Settings
from app.rag.service import RagService
from app.schemas import ChatRequest, ChatResponse, HealthResponse


settings = Settings.from_environment()
rag_service = RagService(settings)
capacity = asyncio.Semaphore(settings.max_concurrent_requests)
tenant_counts: dict[str, int] = {}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        tenant_counts.update(await rag_service.ingest())
        if rag_service.store.mode == "server":
            await rag_service.reranker.warmup()
        yield
    finally:
        await rag_service.close()

app = FastAPI(
    title="Ecommerce AI Assistant",
    version="0.1.0",
    description="RAG chatbot dùng chung cho Fashion Ecommerce và DynamicMart.",
    lifespan=lifespan,
)

@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _exception: RequestValidationError) -> JSONResponse:
    # Validation errors may contain the original request body.
    rag_service.metrics.outcomes["invalid_request"] += 1
    return JSONResponse(
        status_code=422,
        content={"detail": "Dữ liệu yêu cầu trợ lý không hợp lệ."},
    )


async def handle_chat(request: ChatRequest) -> ChatResponse:
    metrics = rag_service.metrics
    if capacity.locked():
        metrics.outcomes["overloaded"] += 1
        raise HTTPException(429, "Trợ lý đang bận. Vui lòng thử lại.", headers={"Retry-After": "2"})
    async with capacity:
        started = perf_counter()
        metrics.in_flight += 1
        try:
            async with asyncio.timeout(settings.request_timeout_seconds):
                reply = await rag_service.ask(request)
            metrics.outcomes[reply.answer_mode] += 1
            return reply
        except TimeoutError:
            metrics.outcomes["timeout"] += 1
            raise HTTPException(504, "Trợ lý chưa phản hồi kịp. Vui lòng thử lại.") from None
        except (ApiException, httpx.HTTPError):
            metrics.outcomes["dependency_error"] += 1
            raise HTTPException(503, "Dịch vụ trợ lý đang tạm thời gián đoạn.") from None
        finally:
            metrics.in_flight -= 1
            metrics.latencies["request"].observe(perf_counter() - started)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        embedding_provider=rag_service.embedding_provider.name,
        embedding_model=settings.ollama_embedding_model,
        chat_model=settings.ollama_chat_model,
        llm_synthesis=settings.enable_llm_synthesis,
        vector_store="qdrant",
        vector_store_mode=rag_service.store.mode,
        reranker_status=rag_service.reranker.status,
        reranker_model=settings.cross_encoder_model,
        tenants=tenant_counts,
    )


@app.get("/ready", include_in_schema=False)
async def readiness() -> JSONResponse:
    required_models = {settings.ollama_embedding_model}
    if settings.enable_llm_synthesis:
        required_models.add(settings.ollama_chat_model)
    try:
        models = await rag_service.chat_client.available_models()
        indexed = bool(tenant_counts.get("dynamicmart")) and await asyncio.to_thread(
            rag_service.store.client.collection_exists, settings.qdrant_collection,
        )
        ready = (
            indexed
            and required_models.issubset(models)
            and rag_service.embedding_provider is rag_service.ollama_embeddings
            and rag_service.store.mode == "server"
        )
    except (ApiException, httpx.HTTPError, KeyError, ValueError):
        ready = False
    return JSONResponse({"status": "ready" if ready else "unavailable"}, status_code=200 if ready else 503)


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(rag_service.metrics.render(), media_type="text/plain; version=0.0.4")


@app.post("/v1/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    return await handle_chat(request)


@app.post("/api/v1/assistant/chat", response_model=ChatResponse, include_in_schema=False)
async def dynamicmart_chat(request: ChatRequest) -> ChatResponse:
    return await handle_chat(request.model_copy(update={"tenant": "dynamicmart"}))


@app.post("/api/v1/assistant/chat/stream", include_in_schema=False)
async def dynamicmart_chat_stream(request: ChatRequest) -> Response:
    dynamicmart_request = request.model_copy(update={"tenant": "dynamicmart"})
    result = await handle_chat(dynamicmart_request)
    return Response(
        json.dumps({"type": "result", "data": result.model_dump()}, ensure_ascii=False) + "\n",
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store"},
    )
