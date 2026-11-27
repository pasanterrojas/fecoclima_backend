# Capacidades por estación

Cada estación conserva un perfil de evidencia independiente en `integration_config.sensor_capabilities_audit`. El fabricante/modelo solo se declara mediante inventario; no se deduce del nombre de la estación, campos null o rangos numéricos.

- `AVAILABLE`: canal con valores numéricos válidos y recientes.
- `STALE` / `NO_RECENT_DATA`: hubo valores o el sensor está confirmado instalado, pero faltan lecturas actuales. Es una incidencia que debe investigarse.
- `NOT_REPORTED`: el proveedor no entregó valores en la muestra auditada. No confirma ausencia física del sensor.
- `NOT_INSTALLED` / `NOT_INTEGRATED`: declaración explícita del administrador.
- `UNMAPPED`: el campo fuente contiene números pero no se obtuvo la variable canónica.
- `UNCONFIGURED`: falta interpretar la señal, por ejemplo convertir una escala de hoja a horas con un criterio validado.
- `INVALID_DATA`: hay valores fuera de rango; no se usan como mediciones válidas.
- `UNKNOWN`: evidencia insuficiente.

## Contrato

- `GET /stations/capabilities`: perfiles de todas las estaciones, sin consultar fuentes externas (analista/administración).
- `POST /stations/capabilities/audit`: encola verificaciones por estación. Reutiliza verificaciones de los últimos 15 minutos y evita duplicar trabajos pendientes (administración + CSRF).
- `GET /stations/{id}/capabilities`: evidencia, inventario y correspondencia editable.
- `PUT /stations/{id}/capabilities`: guarda `manufacturer`, `model`, `sensors` (`auto`, `installed`, `not_installed`, `not_integrated`) y `field_mapping` por variable canónica (`source_field`, `source_unit`). Solo administración + CSRF.

Las sincronizaciones ordinarias actualizan el perfil con el mismo lote recibido, sin nuevas consultas al proveedor. Una consulta fallida conserva el último perfil válido y registra el fallo. La vigencia se recalcula al leer el perfil. Las verificaciones masivas consultan un bloque mensual por estación del proveedor FECOCLIMA; para fuentes manuales/importadas se consulta la base local. El perfil no contiene credenciales ni respuestas crudas del proveedor.

Las condiciones agronómicas no se eliminan ni se redistribuyen sus umbrales. Las condiciones no evaluables se identifican como alcance de la estación o como incidencia de medición; la evaluación parcial mantiene los límites conservadores del motor. Suelo en cb y en % nunca se convierte sin calibración. Un cero numérico sigue siendo un dato válido.

Los contadores diarios de lluvia/ET se agregan por incrementos y reinicios locales, no sumando el mismo acumulado en cada muestra. En ventanas parciales se requiere una lectura de base suficientemente cercana; si falta, el total queda sin evaluar.

## Operación

Administración > Estaciones muestra el resumen auditado y permite verificar todas. En cada ficha, Sensores y capacidades permite declarar inventario y mapear nombres de campos de modelos diferentes. Si cambia una correspondencia, sincronice lecturas y genere un análisis nuevo. Los análisis guardados conservan su evidencia histórica.

No hace falta una migración: se utilizan los campos JSON existentes. La producción debe recibir backend (API y worker) y frontend juntos. No publique una capacidad o unidad como confirmada sin evidencia o inventario explícito.

## Contingencia por polígono

`context.decision_support` entrega un plan preventivo independiente de que el semáforo de enfermedades esté completo. Usa condiciones cumplidas con cobertura temporal suficiente de las estaciones seleccionadas, imagen seleccionada utilizable, pronóstico explícitamente estimado y recomendaciones documentales para la etapa. Las lecturas atrasadas no disparan señales actuales. El riesgo calculado y sus umbrales se conservan.

El productor recibe primero acciones y fuentes; los detalles de mediciones pendientes quedan desplegables. Las interpretaciones sin IA también incluyen el plan. Las consultas de análisis existentes calculan esta orientación en la respuesta sin modificar su evidencia histórica. No requiere llamadas adicionales, Copernicus ni un modelo de pago.

No se imputan valores por similitud entre estaciones sin un modelo validado por variable, distancia, relieve y error. Una recomendación preventiva no es un diagnóstico ni una alerta grave confirmada. Los enlaces de Maps mantienen la validación de puntos de inspección existente; no se inventan ubicaciones por falta de sensores.
