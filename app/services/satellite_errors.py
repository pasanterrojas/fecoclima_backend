"""Safe provider diagnostics shared by satellite processing and parcel status."""

import re
from typing import Any

import httpx


def provider_failure_details(error: Exception | str) -> dict[str, str] | None:
    message = str(error)
    if isinstance(error, httpx.HTTPStatusError):
        message = f"HTTP {error.response.status_code}: {error.response.text}"
    if "ACCESS_INSUFFICIENT_PROCESSING_UNITS" in message:
        return {
            "error_code": "ACCESS_INSUFFICIENT_PROCESSING_UNITS",
            "message": (
                "Copernicus no tiene unidades de procesamiento o solicitudes disponibles en la cuenta "
                "configurada. La administración debe revisar el cupo de la cuenta antes de volver a "
                "solicitar imágenes."
            ),
        }
    if "RATE_LIMIT_EXCEEDED" in message or re.search(r"HTTP(?:/\S+)?\s+429\b", message):
        return {
            "error_code": "RATE_LIMIT_EXCEEDED",
            "message": (
                "Copernicus alcanzó el límite temporal de solicitudes. "
                "Espere antes de volver a solicitar imágenes."
            ),
        }
    if "COPERNICUS_ACCESS_DENIED" in message or re.search(r"HTTP(?:/\S+)?\s+(401|403)\b", message):
        return {
            "error_code": "COPERNICUS_ACCESS_DENIED",
            "message": (
                "Copernicus rechazó el acceso al procesamiento. La administración debe revisar "
                "las credenciales y permisos de la cuenta."
            ),
        }
    return None


def satellite_job_failure(job: Any) -> dict[str, str] | None:
    """Include legacy jobs that mislabeled provider failures as NO_VALID_SCENE.

    Only fixed messages reach the public API; raw provider errors can contain
    request details that must remain in internal diagnostics.
    """
    if not job:
        return None
    optical = (job.result or {}).get("sentinel_2") or {}
    candidates = optical.get("candidate_checks") or []
    for error in [optical.get("error_code", ""), optical.get("processing_error", ""),
                  getattr(job, "error_message", ""),
                  *(check.get("error_code") or check.get("reason", "") for check in candidates)]:
        failure = provider_failure_details(error)
        if failure:
            return failure
    if (job.status in {"FAILED", "CANCELLED"}
            or optical.get("status") in {"UNAVAILABLE", "FAILED"}
            or (candidates and all(check.get("status") == "FAILED" for check in candidates))):
        return {
            "error_code": "COPERNICUS_UNAVAILABLE",
            "message": (
                "El servicio satelital no pudo completar la búsqueda o el procesamiento. "
                "Puede volver a intentar más tarde."
            ),
        }
    return None
