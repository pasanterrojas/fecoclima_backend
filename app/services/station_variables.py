"""Canonical channel registry; hardware identity is never inferred from numeric values."""

VARIABLES = {
    "temperature_c": ("temp", "Temperatura del aire", "°C"),
    "feels_like_c": ("chill", "Sensación térmica", "°C"),
    "heat_index_c": ("hIndex", "Índice de calor", "°C"),
    "humidity_pct": ("humid", "Humedad del aire", "%"),
    "dew_point_c": ("dewpt", "Punto de rocío", "°C"),
    "wind_speed_ms": ("wind", "Velocidad del viento", "m/s"),
    "wind_gust_ms": ("hiWind", "Ráfagas de viento", "m/s"),
    "wind_direction_deg": ("windDir", "Dirección del viento", "°"),
    "rain_mm": ("rain", "Lluvia", "mm"),
    "total_rain_mm": ("totalRain", "Lluvia acumulada", "mm"),
    "pressure_hpa": ("barom", "Presión atmosférica", "hPa"),
    "solar_wm2": ("solar", "Radiación solar", "W/m²"),
    "evapotranspiration_mm": ("et", "Evapotranspiración", "mm"),
    "uv_index": ("uv", "Índice UV", "índice"),
    "min_temperature_c": ("minTemperatura", "Temperatura mínima", "°C"),
    "max_temperature_c": ("maxTemperatura", "Temperatura máxima", "°C"),
    "soil_temperature_c": ("temperaturaSuelo", "Temperatura del suelo", "°C"),
    "soil_moisture_pct": ("humedadSuelo", "Agua en el suelo", "%"),
    "leaf_sensor_value": ("sensorHoja", "Sensor de hojas", "señal"),
}
RULE_CHANNELS = {
    "temperature_avg_c": "temperature_c",
    "humidity_avg_pct": "humidity_pct",
    "rain_sum_mm": "rain_mm",
    "soil_temperature_avg_c": "soil_temperature_c",
    "soil_moisture_avg_pct": "soil_moisture_pct",
    "soil_tension_avg_cb": "soil_moisture_pct",
    "leaf_wetness_hours": "leaf_sensor_value",
}
STRUCTURAL_STATES = {
    "NOT_INSTALLED",
    "NOT_INTEGRATED",
    "NOT_REPORTED",
    "UNMAPPED",
    "UNCONFIGURED",
    "MAPPING_PENDING",
}
STATE_LABELS = {
    "AVAILABLE": "Entrega datos",
    "STALE": "Lectura atrasada",
    "NO_RECENT_DATA": "Dejó de entregar datos",
    "NOT_INSTALLED": "Sensor no instalado (confirmado)",
    "NOT_INTEGRATED": "Pendiente de integración (confirmado)",
    "NOT_REPORTED": "La fuente no entrega valores; sensor sin confirmar",
    "UNMAPPED": "Campo recibido sin correspondencia",
    "UNCONFIGURED": "Falta configurar interpretación",
    "MAPPING_PENDING": "Sincronización pendiente tras cambiar correspondencia",
    "INVALID_DATA": "Valores no válidos",
    "UNKNOWN": "Sin evidencia suficiente",
}
