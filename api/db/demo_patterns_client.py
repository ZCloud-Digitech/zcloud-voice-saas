"""Persistence for anonymised demo conversation patterns. Nothing else about demos is stored."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Integer, func, select

from api.db.base_client import BaseDBClient
from api.db.models import DemoTrainingPatternModel

_FIELDS = (
    "duration_bucket", "turns", "avg_user_latency_ms", "p90_user_latency_ms", "interruptions",
    "interruptions_recovered", "mood_start", "mood_end", "mood_shift_success", "avg_words_per_turn",
    "voice_gender", "grounded_ratio",
)


class DemoPatternsClient(BaseDBClient):
    async def demo_pattern_insert(self, row: dict[str, Any]) -> int:
        """Insert one pattern row. Unknown keys are rejected so free text can never sneak in."""
        extra = set(row) - set(_FIELDS)
        if extra or set(_FIELDS) - set(row):
            raise ValueError("training pattern fields do not match the whitelist")
        async with self.async_session() as session:
            model = DemoTrainingPatternModel(**row)
            session.add(model)
            await session.commit()
            await session.refresh(model)
            return model.id

    async def demo_pattern_summary(self) -> dict[str, Any]:
        """Aggregate view used to tune prompt templates."""
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(
                        func.count(DemoTrainingPatternModel.id),
                        func.avg(DemoTrainingPatternModel.avg_user_latency_ms),
                        func.avg(DemoTrainingPatternModel.avg_words_per_turn),
                        func.avg(DemoTrainingPatternModel.interruptions_recovered),
                        func.sum(DemoTrainingPatternModel.mood_shift_success.cast(Integer)),
                    )
                )
            ).one()
            return {
                "calls": row[0], "avg_latency_ms": float(row[1] or 0), "avg_words_per_turn": float(row[2] or 0),
                "avg_interruptions_recovered": float(row[3] or 0), "mood_shift_successes": int(row[4] or 0),
            }


