"""Privacy-safe conversation-pattern analyzer.

Only numbers and enum labels leave this module. Text passed to ``record_turn`` is reduced to a
word count and then discarded; no string from a call is ever stored, so the output cannot contain
names, numbers, quotes or any other PII. ``to_row`` validates this against a strict whitelist.
"""

from __future__ import annotations

from statistics import mean

from api.hq.demo.mood import MOODS

ROW_FIELDS = {
    "duration_bucket": str, "turns": int, "avg_user_latency_ms": int, "p90_user_latency_ms": int,
    "interruptions": int, "interruptions_recovered": int, "mood_start": str, "mood_end": str,
    "mood_shift_success": bool, "avg_words_per_turn": float, "voice_gender": str, "grounded_ratio": float,
}
DURATION_BUCKETS = ("lt30", "30to60", "60to90", "90to120")


def _bucket(seconds: float) -> str:
    return DURATION_BUCKETS[min(int(seconds // 30), 3)] if seconds < 120 else "90to120"


class PatternAccumulator:
    def __init__(self, voice_gender: str):
        self.voice_gender = voice_gender if voice_gender in ("male", "female") else "female"
        self.latencies: list[int] = []
        self.words: list[int] = []
        self.moods: list[str] = []
        self.grounded: list[bool] = []
        self.interruptions = 0
        self.recovered = 0

    def record_turn(self, *, user_text: str, response_latency_ms: int, mood: str, grounded: bool,
                    interrupted: bool = False, recovered: bool = False) -> None:
        """``user_text`` is only counted, never kept."""
        self.words.append(len(user_text.split()))
        self.latencies.append(max(0, int(response_latency_ms)))
        self.moods.append(mood if mood in MOODS else "neutral")
        self.grounded.append(bool(grounded))
        if interrupted:
            self.interruptions += 1
            self.recovered += int(bool(recovered))

    def finalize(self, duration_seconds: float) -> dict | None:
        if not self.moods:
            return None  # nothing worth learning from
        lat = sorted(self.latencies)
        p90 = lat[min(len(lat) - 1, int(0.9 * len(lat)))]
        bad = ("angry", "urgent")
        start, end = self.moods[0], self.moods[-1]
        row = {
            "duration_bucket": _bucket(duration_seconds), "turns": len(self.moods),
            "avg_user_latency_ms": int(mean(lat)), "p90_user_latency_ms": int(p90),
            "interruptions": self.interruptions, "interruptions_recovered": self.recovered,
            "mood_start": start, "mood_end": end,
            "mood_shift_success": start in bad and end not in bad,
            "avg_words_per_turn": round(float(mean(self.words)), 1), "voice_gender": self.voice_gender,
            "grounded_ratio": round(float(sum(self.grounded)) / len(self.grounded), 2),
        }
        return validate_row(row)


def validate_row(row: dict) -> dict:
    """Reject anything outside the numeric/enum whitelist (defence against PII leaking in)."""
    if set(row) != set(ROW_FIELDS):
        raise ValueError("unexpected fields in training pattern")
    for key, typ in ROW_FIELDS.items():
        if not isinstance(row[key], typ) or (typ is int and isinstance(row[key], bool)):
            raise ValueError(f"bad type for {key}")
    for key in ("duration_bucket", "mood_start", "mood_end", "voice_gender"):
        if len(row[key]) > 12 or not row[key].replace("_", "").isalnum():
            raise ValueError(f"bad label for {key}")
    return row
