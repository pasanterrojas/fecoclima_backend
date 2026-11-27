# Auditoría de estaciones — 26 de noviembre de 2026

Se verificaron las 11 estaciones mediante consultas reales al proveedor FECOCLIMA. La consulta auditó valores, tipos, fechas y rangos; no confirma fabricante ni existencia física de sensores que solo entregan null. Los resultados corresponden al momento de la consulta (23:16–23:17 UTC).

| Estación | Muestras | Aire | Temperatura de suelo | Agua en suelo | Hoja |
|---|---:|---|---|---|---|
| Capitan Miranda | 2345 | Entrega valores | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| CIR-San Pedro | 3644 | Lecturas atrasadas | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| Edelira | 3669 | Entrega valores | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| La Paz (Itapúa) | 3023 | Lecturas atrasadas | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| Maria Auxiliadora | 3669 | Entrega valores | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| Pirapó | 3722 | Entrega valores | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| Raul Peña | 3663 | Entrega valores | Entrega valores | Entrega valores (cb) | Entrega valores |
| Santa Inés | 3641 | Entrega valores | Entrega valores | Entrega valores (%) | Interpretación pendiente |
| Santa Rita | 3667 | Entrega valores | Entrega valores | Entrega valores (%) | Fuente sin valores |
| Vacay | 3669 | Entrega valores | Fuente sin valores | Fuente sin valores | Fuente sin valores |
| Yatytay | 3667 | Entrega valores | Lecturas atrasadas | Fuente sin valores | Fuente sin valores |

## Acciones pendientes de evidencia

- Santa Inés: confirmar con el responsable técnico la escala y el umbral del sensor de hojas; no se deducen por similitud con Raúl Peña.
- CIR-San Pedro y La Paz: revisar actualización de la fuente. No ocultar estas incidencias como sensores inexistentes.
- Yatytay: revisar la interrupción del canal de temperatura del suelo.
- Confirmar fabricante, modelo e inventario por estación en Administración > Estaciones > Sensores y capacidades.
- Si se cambia un campo o su unidad, sincronizar y generar un análisis nuevo. Se conservan los informes anteriores como evidencia histórica.

## Verificación de la versión

- Suite completa del backend: 657 pruebas aprobadas.
- TypeScript y compilación de producción del frontend aprobados.
- Pruebas de navegador aprobadas: productor con evaluación parcial y alcance de sensores; administración con configuración y reutilización de auditorías.
- Pruebas de integración: permisos, CSRF, error HTTP del proveedor, preservación del perfil y deduplicación de consultas.

No se promete disponibilidad absoluta del proveedor. La aplicación conserva evidencia, distingue alcance de incidencias y mantiene las evaluaciones parciales sin inventar mediciones.
