"""
Meta Ads Collector — REST API Server

一个轻量的 FastAPI 服务，为 Java 等外部应用提供 HTTP 方式的
Meta Ad Library 广告采集能力。

启动方式:
    python api_server.py
    或:
    uvicorn api_server:app --host 0.0.0.0 --port 8026

环境变量:
    META_PROXY          代理地址 (如 http://127.0.0.1:7897)
    META_COOKIES        登录态 cookies (可选, "k=v; k2=v2" 格式)
    META_TIMEOUT        请求超时秒数 (默认 30)
    META_MAX_RETRIES    单个请求最大重试 (默认 3)
    API_HOST            服务监听地址 (默认 0.0.0.0)
    API_PORT            服务监听端口 (默认 8026)
    API_WORKERS         工作线程数 (默认 4)
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from typing import Any, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from meta_ads_collector.collector import MetaAdsCollector
from meta_ads_collector.exceptions import MetaAdsError, RateLimitError

# ── 日志 ──────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("meta-api")


# ── 全局 Collector + 线程锁 ────────────────────────────────────
# MetaAdsClient 内部的 session/token 不是线程安全的，所有广告
# 采集请求通过一把锁串行化；轻量的 typeahead 可以并发。
_collector_lock = threading.Lock()
_collector: Optional[MetaAdsCollector] = None


def _build_collector() -> MetaAdsCollector:
    """根据环境变量构造一个 Collector 实例。"""
    proxy = os.environ.get("META_PROXY") or None
    cookies = os.environ.get("META_COOKIES") or None
    timeout = int(os.environ.get("META_TIMEOUT", "30"))
    max_retries = int(os.environ.get("META_MAX_RETRIES", "3"))

    collector = MetaAdsCollector(
        proxy=proxy,
        timeout=timeout,
        max_retries=max_retries,
        cookies=cookies,
    )
    mode = f"proxy={proxy}" if proxy else "direct"
    logger.info(
        "Collector initialized (%s, cookies=%s, timeout=%ds, max_retries=%d)",
        mode, "present" if cookies else "none", timeout, max_retries,
    )
    return collector


def _get_collector() -> MetaAdsCollector:
    global _collector
    if _collector is None:
        _collector = _build_collector()
    return _collector


# ── Pydantic 请求 / 响应模型 ──────────────────────────────────

class AdSearchRequest(BaseModel):
    """POST /api/v1/ads/search 请求体"""
    query: Optional[str] = Field(None, description="关键字搜索 (如 'nike')")
    country: str = Field("US", description="国家代码, ISO 3166-1 alpha-2")
    page_ids: Optional[list[str]] = Field(None, description="限定 Page ID 列表")
    ad_type: str = Field("ALL", description="ALL | POLITICAL_AND_ISSUE_ADS | HOUSING_ADS | EMPLOYMENT_ADS | CREDIT_ADS")
    status: str = Field("ACTIVE", description="ACTIVE | INACTIVE | ALL")
    search_type: str = Field("KEYWORD_UNORDERED", description="KEYWORD_UNORDERED | KEYWORD_EXACT_PHRASE | PAGE")
    sort_by: Optional[str] = Field(None, description="None (relevancy) or SORT_BY_TOTAL_IMPRESSIONS")
    max_results: int = Field(10, ge=1, le=500, description="最大返回条数")
    page_size: int = Field(10, ge=1, le=30, description="每页请求条数")
    include_raw: bool = Field(False, description="返回原始 api_fields")
    enrich: bool = Field(False, description="额外请求 ad details (EU/US 透明信息)")
    deduplicate: bool = Field(False, description="本次运行内去重")


class PageSearchRequest(BaseModel):
    """POST /api/v1/pages/search 请求体"""
    query: str = Field(..., description="页面名称关键字 (如 'Nike')")
    country: str = Field("US", description="国家代码")
    limit: int = Field(20, ge=1, le=50, description="最多返回多少候选页面")


class HealthResponse(BaseModel):
    """GET /api/v1/health 响应"""
    status: str = "ok"
    version: str
    uptime_seconds: float


class ErrorResponse(BaseModel):
    """统一错误响应"""
    error: str
    detail: Optional[str] = None
    code: Optional[str] = None


# ── FastAPI 应用 ──────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _collector
    _collector = _build_collector()
    logger.info("Meta Ads API server ready")
    yield
    if _collector is not None:
        try:
            _collector.client.close()
        except Exception:
            pass
        _collector = None
    logger.info("Meta Ads API server shut down")


app = FastAPI(
    title="Meta Ads Collector REST API",
    version="1.0.0",
    description="HTTP 接口封装的 Meta Ad Library 广告采集服务，供 Java 等外部应用调用。",
    lifespan=lifespan,
)

# 允许跨域，方便本地 Java/前端调用
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

import time as _time
_START = _time.time()


# ── Endpoints ─────────────────────────────────────────────────

@app.get("/api/v1/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """服务健康检查。"""
    try:
        from meta_ads_collector import __version__
        ver = __version__
    except Exception:
        ver = "unknown"
    return HealthResponse(
        status="ok",
        version=ver,
        uptime_seconds=round(_time.time() - _START, 1),
    )


@app.post("/api/v1/pages/search")
async def search_pages(req: PageSearchRequest) -> dict[str, Any]:
    """
    根据页面名称做 typeahead 查询，拿到 page_id 后可用 ads/search 精确采集。

    这个端点不走 GraphQL rate-limit 逻辑，可安全并发调用。
    """
    collector = _get_collector()
    try:
        pages = collector.search_pages(query=req.query, country=req.country)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e

    # 截断到 limit
    pages = pages[: req.limit]
    return {
        "total": len(pages),
        "pages": [p.to_dict() for p in pages],
    }


@app.post("/api/v1/ads/search")
async def search_ads(req: AdSearchRequest) -> dict[str, Any]:
    """
    执行一次广告采集。返回结构化 JSON。

    注意: Meta 会按出口 IP 对这个 endpoint 做 rate limit (错误码 1675004)。
    如果连续收到 RateLimitError，请换代理出口 IP 或稍后再试。
    """
    collector = _get_collector()

    # 锁内串行化所有 GraphQL 请求
    with _collector_lock:
        try:
            ads: list[Any] = []
            for ad in collector.search(
                query=req.query or "",
                country=req.country,
                ad_type=req.ad_type,
                status=req.status,
                page_ids=req.page_ids,
                search_type=req.search_type,
                sort_by=req.sort_by,
                max_results=req.max_results,
                page_size=req.page_size,
            ):
                if req.enrich:
                    try:
                        ad = collector.enrich_ad(ad)
                    except Exception as e:
                        logger.warning("enrich failed for %s: %s", ad.id, e)
                ads.append(ad)

            stats = collector.stats.copy()
            stats["end_time"] = _time.time()

            return {
                "total": len(ads),
                "ads": [a.to_dict(include_raw=req.include_raw) for a in ads],
                "stats": stats,
            }

        except RateLimitError as e:
            raise HTTPException(
                status_code=429,
                detail=ErrorResponse(
                    error="rate_limit",
                    detail=str(e),
                    code="1675004",
                ).model_dump(),
            ) from e
        except MetaAdsError as e:
            raise HTTPException(
                status_code=502,
                detail=ErrorResponse(error="meta_error", detail=str(e)).model_dump(),
            ) from e
        except Exception as e:
            logger.exception("Unexpected error during ad search")
            raise HTTPException(
                status_code=500,
                detail=ErrorResponse(error="internal", detail=str(e)).model_dump(),
            ) from e


# ── 直接运行入口 ───────────────────────────────────────────────

def main() -> None:
    host = os.environ.get("API_HOST", "0.0.0.0")
    port = int(os.environ.get("API_PORT", "8026"))
    log_level = os.environ.get("API_LOG_LEVEL", "info")

    logger.info("Starting Meta Ads REST API on %s:%s", host, port)
    uvicorn.run("api_server:app", host=host, port=port, log_level=log_level, reload=False)


if __name__ == "__main__":
    main()
