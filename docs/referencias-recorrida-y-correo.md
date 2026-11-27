# Referencias de recorrida, semáforo e informe

Una diferencia entre la etapa actual y la etapa estimada de la captura no invalida una referencia espacial. Los índices se interpretan con la etapa de la captura; la visita verifica cómo está ese lugar hoy.

La ventana operativa de referencia es `SATELLITE_REFERENCE_MAX_AGE_DAYS=45` (configurable). Es un límite de producto para orientar recorridas, no un umbral agronómico validado. Fuera de esa ventana, o si la captura es anterior a la siembra registrada, se conserva la imagen como antecedente y no se ofrece un punto actual. Se mantienen los controles de calidad, nubes, grupo de píxeles, coincidencia de captura y coordenadas dentro del polígono. La imagen nunca confirma por sí sola una enfermedad ni justifica un tratamiento.

El productor muestra verde, amarillo o rojo únicamente cuando una clasificación publicada está respaldada por condiciones medidas con cobertura suficiente. La evaluación parcial o sin evidencia compatible no muestra un semáforo. Las recomendaciones preventivas siguen disponibles.

El informe utiliza el modelo de consulta con cabecera de marca, prioridades, tablas y pies de página numerados. La revisión del modelo cambia para evitar reutilizar PDFs del diseño anterior. Los informes ya descargados conservan su contenido.

## Correo

La revisión local comprobó conexión y autenticación SMTP sin enviar mensajes. Las pruebas aisladas cubren consentimiento, confirmación, vinculación de parcelas, baja, fallo de envío y recuperación mediante nueva solicitud. No se ha probado recepción en un buzón real ni clasificación de spam.

Para producción, `FRONTEND_BASE_URL` debe ser la URL HTTPS pública e incluir `/fecoclima-ia`; el entorno de desarrollo conserva su dirección local. Deben mantenerse activos API, worker, scheduler, notificador, canal de correo y las reglas correspondientes. No se copian credenciales entre entornos ni se envían correos de prueba automáticamente.
