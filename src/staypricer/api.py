"""HTTP API: price nights, explain prices and run the owner's approval flow."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from staypricer import __version__
from staypricer.approval import (
    DecisionError,
    DecisionStatus,
    DecisionStore,
    RecommendationNotFoundError,
    RecordedRecommendation,
)
from staypricer.config import RoomType, UnknownRoomTypeError, load_config
from staypricer.engine import PricingEngine, PricingError, build_engine
from staypricer.models import PricingRequest, Recommendation


class DecisionBody(BaseModel):
    by: str = "owner"
    note: str | None = None


class OverrideBody(DecisionBody):
    price: int = Field(gt=0, description="The price the owner wants instead")


class RulesInfo(BaseModel):
    source: str
    version: str
    sha256: str


class Health(BaseModel):
    status: str
    version: str
    property: str
    rules_version: str


def create_app(
    config_path: str | Path | None = None,
    db_path: str | Path | None = None,
    *,
    engine: PricingEngine | None = None,
    store: DecisionStore | None = None,
) -> FastAPI:
    """Build the API. Paths default to $STAYPRICER_CONFIG and $STAYPRICER_DB."""
    if engine is None:
        config = load_config(config_path or os.environ.get("STAYPRICER_CONFIG") or None)
        engine = build_engine(config)
    owns_store = store is None
    if store is None:
        store = DecisionStore(db_path or os.environ.get("STAYPRICER_DB", "staypricer.db"))
    pricing = engine
    decisions = store
    config = pricing.config

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if owns_store:
            decisions.close()

    app = FastAPI(
        title="staypricer",
        version=__version__,
        summary="Explainable nightly-rate recommendations for small hotels and homestays.",
        lifespan=lifespan,
    )

    @app.exception_handler(PricingError)
    async def _pricing_error(_: Request, exc: PricingError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(UnknownRoomTypeError)
    async def _unknown_room(_: Request, exc: UnknownRoomTypeError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(RecommendationNotFoundError)
    async def _not_found(_: Request, exc: RecommendationNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(DecisionError)
    async def _conflict(_: Request, exc: DecisionError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.get("/health", tags=["service"])
    def health() -> Health:
        return Health(
            status="ok",
            version=__version__,
            property=config.property.name,
            rules_version=pricing.rules.version,
        )

    @app.get("/rules", tags=["service"])
    def rules() -> RulesInfo:
        return RulesInfo(
            source=pricing.rules.source,
            version=pricing.rules.version,
            sha256=pricing.rules.sha256,
        )

    @app.get("/room-types", tags=["service"])
    def room_types() -> list[RoomType]:
        return config.room_types

    @app.post("/quote", tags=["pricing"])
    def quote(request: PricingRequest) -> Recommendation:
        """Price one night and explain it, without recording anything."""
        return pricing.recommend(request)

    @app.post("/recommendations", tags=["approval"], status_code=201)
    def create_recommendation(request: PricingRequest) -> RecordedRecommendation:
        """Price one night and record it: auto-applied inside the band, else queued."""
        recommendation = pricing.recommend(request)
        return decisions.record(recommendation, config.pricing.auto_apply_band)

    @app.get("/recommendations", tags=["approval"])
    def list_recommendations(
        status: DecisionStatus | None = None,
        limit: int = Query(default=100, ge=1, le=1000),
    ) -> list[RecordedRecommendation]:
        return decisions.find(status, limit)

    @app.get("/recommendations/{recommendation_id}", tags=["approval"])
    def get_recommendation(recommendation_id: int) -> RecordedRecommendation:
        return decisions.get(recommendation_id)

    @app.post("/recommendations/{recommendation_id}/approve", tags=["approval"])
    def approve(recommendation_id: int, body: DecisionBody | None = None) -> RecordedRecommendation:
        body = body or DecisionBody()
        return decisions.approve(recommendation_id, by=body.by, note=body.note)

    @app.post("/recommendations/{recommendation_id}/override", tags=["approval"])
    def override(recommendation_id: int, body: OverrideBody) -> RecordedRecommendation:
        return decisions.override(recommendation_id, body.price, by=body.by, note=body.note)

    @app.post("/recommendations/{recommendation_id}/reject", tags=["approval"])
    def reject(recommendation_id: int, body: DecisionBody | None = None) -> RecordedRecommendation:
        body = body or DecisionBody()
        return decisions.reject(recommendation_id, by=body.by, note=body.note)

    return app
