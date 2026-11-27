"""Operational age policy for dated field references, independent of crop stage changes."""

from datetime import UTC, date, datetime

from app.core.config import settings


def satellite_reference(context: dict, *, now: datetime | None = None) -> dict:
    if now is None and context.get("reference_at"):
        try:
            now = datetime.fromisoformat(str(context["reference_at"]).replace("Z", "+00:00"))
            now = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
        except (TypeError, ValueError):
            pass
    scene = context.get("satellite") or {}
    limit = max(1, min(90, settings.satellite_reference_max_age_days))
    result = {"eligible": False, "status": "NO_SCENE", "max_age_days": limit, "age_days": None}
    if not scene:
        return result
    try:
        captured = datetime.fromisoformat(str(scene["captured_at"]).replace("Z", "+00:00"))
        captured = captured.replace(tzinfo=UTC) if captured.tzinfo is None else captured.astimezone(UTC)
        age = ((now or datetime.now(UTC)) - captured).total_seconds() / 86400
        result.update(captured_at=scene["captured_at"], age_days=round(age, 1))
        planting = (context.get("plot") or {}).get("planting_date")
        if planting and captured.date() < date.fromisoformat(str(planting)):
            return {**result, "status": "PREVIOUS_CROP"}
    except (KeyError, ValueError, TypeError):
        return {**result, "status": "INVALID_DATE"}
    if age < 0 or not isinstance(scene.get("data_is_stale"), bool):
        return {**result, "status": "UNVERIFIED_DATE"}
    if age > limit:
        return {**result, "status": "TOO_OLD"}
    current_limit = (scene.get("analysis") or {}).get("thresholds", {}).get("max_age_days", 20)
    historical = bool(scene.get("data_is_stale")) or age > current_limit
    return {
        **result,
        "eligible": True,
        "status": "HISTORICAL_REFERENCE" if historical else "DATED_REFERENCE",
        "warning": "La imagen orienta dónde revisar; confirme cómo está esa zona hoy.",
    }
