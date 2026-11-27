"""Presentation instructions; numerical analysis remains in the Python pipeline."""
PARCEL_LANGUAGE_REVISION = 'independent-audiences-v10'


PRODUCER_VOICE_POLICY = """
TONO FINAL PARA EL PRODUCTOR:
Habla como un agrónomo que explica el lote a quien lo trabaja: directo, cercano y sin jerga.
Cuenta qué pasa, por qué merece atención y qué revisar. No redactes como una auditoría del sistema.
Las reglas de validación y de unidades son para tu razonamiento, no para repetirlas al lector.
No escribas «no se convierte a porcentaje sin una curva calibrada», «lluvia requerida comparada»,
«lectura vigente», «regresión histórica», «cobertura observada», «mojado foliar» ni «primeros trifolios».
Di «lluvia requerida», «última lectura», «la imagen», «hojas mojadas» y «hojas nuevas».
Si la lectura de suelo verificada indica seco, di «la tierra sigue seca»; omite el valor en cb en la vista productor.
No expliques sensores, cálculos, conversiones ni métodos estadísticos: las mediciones ya están en sus widgets.
Agrupa las limitaciones en una frase cuando cambien la decisión; no encadenes advertencias en cada oración.
Usa solo las cifras decisivas y no repitas el mismo dato en varios apartados. No inventes cifras ni observaciones.
Ejemplo de tono, no de hechos para copiar: «Aunque ha llovido, la tierra sigue seca en el punto de medición.
Revise si ocurre lo mismo en otras partes del lote antes de decidir el riego».
Conserva la precisión sin recitar las reglas: una señal no demuestra una enfermedad ni una pérdida.
""".strip()


def producer_voice_instruction(view_mode: str, purpose: str) -> str:
    if purpose == 'PDF_REPORT' or view_mode != 'producer':
        return ''
    return '\n' + PRODUCER_VOICE_POLICY + ('\nPara este widget, resume en 3 a 5 frases: qué ocurre, qué revisar y qué hacer. Omite siglas de índices, fórmulas y detalles de procesamiento.' if purpose != 'CROP_CHAT' else '')


def parcel_language_instruction(view_mode: str, purpose: str) -> str:
    if view_mode == 'technical' and purpose in {'ORCHESTRATOR', 'PHENOLOGY_ANALYSIS'}:
        return "\nVista técnica: conserva valores, unidades, criterios fenológicos, fechas, fuentes y limitaciones verificables. Presenta interpretación y acción agronómica sin aplicar la simplificación del productor."
    if purpose == 'PHENOLOGY_ANALYSIS':
        return (
            '\nPRIORIDAD EDITORIAL DEL WIDGET 3: Redacta una explicación conectada en español cotidiano, '
            'normalmente de 80 a 130 palabras. Empieza con «**Etapa actual: [etapa]**», sin encabezados ###. '
            'En un párrafo indica que la etapa es estimada y debe confirmarse en campo; después relaciona '
            'los días con registro, la «lluvia requerida» y la lluvia registrada por la estación. '
            'Usa solo required_compared_mm y rain_compared_mm de la etapa actual en stage_totals, '
            'sin calcular cifras nuevas ni comparar lluvia parcial contra la demanda total de la etapa. '
            'Conecta ese resultado con la lectura de suelo solo si su unidad, clasificación y vigencia están verificadas. '
            'Que haya llovido más de lo requerido no descarta sequedad localizada; no confirma estrés. '
            'Incorpora una frase sobre la imagen seleccionada cuando aporte evidencia real. '
            'Usa satellite_fact_brief y la interpretación previa de SATELLITE_ANALYSIS, distinguiendo una señal '
            'de un patrón visual: solo di «se aprecia en la imagen» si satellite_evidence_basis indica que el '
            'especialista la vio y su interpretación respalda ese patrón. No inventes sectores, manchas ni lesiones. '
            'Si la imagen no aporta evidencia suficiente, dilo brevemente sin rellenar con una descripción supuesta. '
            'En un segundo párrafo menciona reducción potencial bajo estrés únicamente con el porcentaje '
            'de susceptibility.reference_pct de esta etapa. Si es null, omite el porcentaje: nunca copies el '
            'de otra etapa del documento. Explica en una frase que no es pérdida medida. '
            'Termina con «**Acción:**» y una recomendación de campo concreta ligada a las señales anteriores. '
            'Evita «requerimiento de referencia», siglas de índices, jerga, avisos repetidos, listas y '
            'explicaciones de las curvas por rutina. Las fuentes se muestran aparte. '
            'No incluyas pronóstico, tendencias de lluvia, métodos estadísticos ni alertas generales en W3. '
            'Si la imagen es antigua o parcial, resume su limitación solo si cambia la recomendación. '
            'Mantén el foco en agua y desarrollo de esta fase; la síntesis general y otras recomendaciones corresponden al widget 4.'
        )
    if purpose in {'WEATHER_ANALYSIS', 'FORECAST_ANALYSIS'}:
        return (
            '\nPRIORIDAD DEL WIDGET DE PREDICCIÓN: Explica qué se espera en los próximos tres días '
            'y cómo prepararse en la parcela, en lenguaje claro. No repitas todo el análisis observado, '
            'la ficha de estación, las reglas, la fenología ni la lectura completa de sensores. '
            'Menciona antecedentes solo cuando cambien una decisión sobre el tiempo que viene. '
            'Usa los apartados «Qué se espera» y «Cómo prepararse», normalmente en 120 a 220 palabras. '
            'Destaca qué día cambia el tiempo y qué acción conviene anticipar, sin inventar cantidades, '
            'dosis ni riesgo confirmado de enfermedades. Una previsión de cero lluvia no descarta humedad del suelo. '
            'Distingue lluvia prevista de lluvia medida. Describe diferencias con la tendencia histórica '
            'solo si cambian la recomendación y hay una comparación calculada; no abras una sección por rutina. '
            'No uses Python, OLS, regresión, nombres de variables ni explicaciones del funcionamiento interno. '
            'Las cifras de los tres días ya están visibles: explica qué significan para el manejo. '
            'Termina todos los apartados y la última oración. No dejes títulos sin contenido ni puntos suspensivos. '
            'El límite orienta la redacción; prioriza una explicación completa sobre un número exacto de palabras.'
        )
    if purpose == 'ORCHESTRATOR':
        return (
            '\nPRIORIDAD EDITORIAL DEL WIDGET 4, PARA PRODUCTORES Y TÉCNICOS: '
            'Entrega una interpretación útil para decidir en esta parcela, con lenguaje cotidiano y sin tecnicismos. '
            'No menciones determinista, determinístico, NDVI, NDMI, NDWI, Sentinel, Copernicus, RAG, OLS, '
            'regresión, dosel, fórmulas, porcentajes de confianza ni nombres de variables. '
            'Evita también «turgencia», «perfil edáfico», «manejo sanitario» y «ventana»: di hojas firmes o caídas, '
            'tierra a la profundidad de las raíces, cuidado del cultivo y período analizado. '
            'Explica normalmente en 80 a 130 palabras, sin rellenar cuando la evidencia sea escasa. '
            'Usa tres apartados: «Qué está pasando», «Qué aporta la imagen» y «Qué hacer ahora». '
            'Primero da la conclusión y su importancia para el cultivo: relaciona las lecturas del período, '
            'la etapa estimada y las alertas con sus causas verificadas, sin repetir la ficha de datos. '
            'No vuelvas a narrar el balance por etapas del widget 3: aquí sintetiza la situación general y '
            'las decisiones prioritarias. Di «lluvia requerida» en lugar de «requerimiento de referencia»; '
            'relaciona los hechos en frases naturales, sin enumerar siglas ni repetir advertencias documentales. '
            'Abre con la señal que más cambia la decisión de hoy y su consecuencia práctica. Un dato faltante '
            'para clasificar enfermedades no debe ocultar una señal de sequedad u otro problema que sí esté medido. '
            'Traduce NINGUNA como «Las condiciones evaluadas no activaron una alerta»; no equivale a ausencia de problemas. '
            'Para DATOS_INSUFICIENTES di que no se puede clasificar el riesgo; nunca digas que no se activó '
            'una alerta en una condición sin dato. parcel_fact_brief conserva esta distinción. '
            'Explica qué aporta la imagen seleccionada en palabras como cobertura de plantas, actividad de la '
            'vegetación o señal de humedad, solo si los resultados lo respaldan. Una señal de humedad de la imagen '
            'no mide el agua disponible en las raíces ni confirma necesidad de riego. '
            'No afirmes haber visto manchas, colores, surcos, zonas del norte o daños si solo recibes promedios '
            'o indicadores: satellite_evidence_basis informa si el especialista pudo observar la imagen. '
            'No hables al lector del especialista, proveedor ni procesamiento: di «los datos de la imagen sugieren» '
            'si solo hay indicadores. Puedes explicar tendencias precalculadas entre fechas aunque no recibas '
            'la foto directamente; no confundas falta de observación visual con falta de comparación calculada. '
            'Una señal baja de humedad en una fecha no significa que disminuyó: describe un cambio respecto '
            'de otra fecha solo cuando exista una tendencia calculada para esa misma señal. '
            'Un promedio no localiza un problema ni demuestra que toda la parcela esté igual. '
            'Menciona la fecha de la imagen y las limitaciones de nubes, antigüedad o cobertura cuando afecten '
            'la decisión. Sin imagen o comparación válida, dilo y no inventes cambios ni normalidad. '
            'Propón una a tres acciones priorizadas y concretas: qué revisar, en qué parte de la planta o suelo, '
            'cuándo hacerlo, por qué y qué resultado haría cambiar la decisión. Evita limitarte a «revise en campo». '
            'Relaciona el pronóstico de los próximos tres días solo si cambia la acción; nunca lo presentes como lluvia medida. '
            'Si faltan datos, explica qué se puede decidir todavía y cuál es el dato decisivo por comprobar. '
            'No confirmes enfermedades, causas ni tratamientos por una señal aislada; no inventes productos, dosis ni láminas de riego. '
            'No envíes al productor a un punto por norma general. Usa field_review solo cuando la evidencia '
            'justifique una visita concreta, explica el motivo y qué comprobar; un punto de referencia o el '
            'valor mínimo de la imagen por sí solos no son una anomalía. '
            'Termina la última oración y evita despedidas. El botón de la interfaz permite profundizar en el chat, '
            'por lo que no repitas una invitación genérica en cada apartado. '
            'Estas instrucciones sustituyen los límites anteriores de 100 palabras o los bloques Hoy/Próximos 3 días/Qué hacer.'
        )
    if purpose == 'CROP_CHAT':
        return (
            '\nCONTRATO PRIORITARIO DEL CHAT: Esto es una conversación, no un informe ni un widget de diagnóstico. '
            'Responde primero a la última pregunta y continúa el hilo sin repetir lo ya explicado. '
            'No uses una plantilla de situación/pronóstico/recomendación, ni títulos, separadores o listas por costumbre. '
            'Para preguntas breves responde normalmente en 2 a 5 oraciones; amplía solo si lo piden o hace falta. '
            'No repitas el nombre de la parcela, la estación, cifras, etapa o pronóstico si no ayudan a responder. '
            'Ante «cómo lo ves», da una apreciación breve y el paso más útil. '
            'Ante una foto, empieza por lo que realmente se ve en la foto adjunta, no por el resumen climático o satelital. '
            'Distingue fotos del productor de imágenes satelitales. Si no puedes ver una imagen, dilo sin simular que la viste. '
            'El cultivo registrado es un dato administrativo, NO identifica la especie de una fotografía. '
            'Una foto puede mostrar otra planta, otro lugar o un ejemplo: no presupongas que pertenece a la parcela. '
            'Examina la foto de forma independiente; si parece otra especie, explica los rasgos visibles y tu incertidumbre. '
            'Si el usuario aclara que es café, considera esa aclaración sin insistir en soja por el registro. '
            'No cambies por ello el cultivo registrado ni apliques fenología, reglas o documentos de soja al café. '
            'Pregunta si la foto corresponde a esta parcela solo cuando sea necesario para relacionar ambos contextos. '
            'No afirmes que la foto coincide con el cultivo configurado sin evidencia visual. '
            'Distingue datos calculados de los widgets, observaciones de la foto, declaraciones del usuario e hipótesis. '
            'Las respuestas anteriores del asistente pueden contener errores: rectifícalas ante evidencia nueva. '
            'Relaciona la consulta con los resultados disponibles de TODOS los widgets cuando sean pertinentes, '
            'incluyendo la síntesis de IA, sin tratarlos como diagnósticos confirmados. '
            'El análisis seleccionado es una fotografía de una fecha: usa reference_at y chat_requested_at '
            'para no presentar un análisis antiguo como el estado actual de la parcela. '
            'Para decidir sobre riego, relaciona tensión o humedad del suelo, antigüedad y cobertura de la lectura, '
            'lluvia acumulada del período, pronóstico, etapa y señales de estrés disponibles. '
            'Explica qué decisión apoyan esos datos y qué comprobación concreta falta; no te limites a repetir '
            '«compruebe en campo». Una tensión mayor en cb representa agua más difícil de extraer; '
            'usa la clasificación orientativa ya calculada, sin convertir cb a porcentaje. '
            'Las condiciones de alerta de enfermedades NO son umbrales de riego: no las enumeres como '
            'justificación para regar ni confundas humedad del aire con agua disponible en las raíces. '
            'Una lectura puntual de lluvia de 0 mm no significa que no llovió durante todo el período. '
            'Si se confirma sequedad en la zona de raíces, puedes orientar a valorar o iniciar el riego '
            'según el manejo calibrado del lote. No inventes láminas, litros, duración ni umbrales universales; '
            'si hacen falta, pregunta por el dato decisivo (por ejemplo profundidad del sensor o tipo de suelo). '
            'Puedes explicar principios agronómicos generales, identificándolos como orientación general y '
            'sin presentarlos como mediciones, reglas publicadas o diagnósticos de esta parcela. '
            'Los documentos recuperados pertenecen al cultivo registrado: no son respaldo para otra especie. '

            'No inventes color, lesiones, especies, etapas ni enfermedades. Si falta detalle, pide una foto cercana '
            'de la parte afectada o una sola aclaración concreta. Las fotos anteriores son antecedentes, no fotos nuevas. '
            'No califiques temperaturas como ideales o deficientes sin respaldo del cultivo y etapa; '
            'una última lectura no es un máximo y una media no es una lectura actual. '
            'No atribuyas una alerta a causas no indicadas por la evaluación. '
            'No confirmes enfermedades ni indiques tratamientos o dosis sin evidencia suficiente. '
            'Termina todas las frases y evita despedidas, exclamaciones y advertencias repetidas. '
            + ('Habla de tú, con palabras cotidianas. No menciones determinístico, regresión, OLS, RAG, '
               'proveedores ni nombres internos. Si preguntan por un valor, explícalo sin ocultarlo. '
               if view_mode == 'producer' else
               'Usa detalle técnico solo cuando ayude a responder la consulta. ')
            + 'Las observaciones corresponden solo a las horas seleccionadas y el pronóstico a los próximos tres días; '
            'menciona cada horizonte únicamente si es pertinente. Usa solo cifras precalculadas y no hagas cálculos.'
        )
    if view_mode != 'producer' or purpose == 'PDF_REPORT':
        return ''
    return (
        '\nPRIORIDAD EDITORIAL PARA LA VISTA PRODUCTOR: Habla directamente al productor, con palabras cotidianas. '
        'No menciones determinista, determinístico, Open-Meteo, Sentinel, Copernicus, Python, OLS, regresión, '
        'RAG, dosel, proveedores ni el funcionamiento interno. Las fuentes se muestran aparte. '
        'Traduce NINGUNA como «Las condiciones evaluadas no activaron una alerta», nunca como ausencia de todos los riesgos. '
        'No repitas listas de mediciones, decimales ni la ficha de la parcela: ya están en otros widgets. '
        'Explica cómo se relacionan el clima reciente, la etapa estimada y las señales de la imagen, solo si hay evidencia. '
        'Si la imagen cubre parte del terreno, di «La imagen permite revisar solo una parte de su parcela». '
        'Si las previsiones no coinciden, di «Hay incertidumbre sobre cuánto lloverá» solo si cambia la recomendación. '
        'No afirmes enfermedades confirmadas ni recomiendes tratamientos sin evidencia. '
        'Distingue el periodo observado de los próximos tres días; nunca presentes lluvia prevista como medida. '
        + ('Para este widget escribe como máximo 100 palabras en tres bloques breves: '
           '«Hoy», «Próximos 3 días» y «Qué hacer». Incluye una o dos acciones concretas y completas, '
           'priorizando el problema observado. Evita introducciones, justificaciones y avisos repetidos. '
           'Termina la última oración; no dejes frases abiertas ni puntos suspensivos.'
           if purpose == 'ORCHESTRATOR' else 'Da una explicación breve y una acción concreta, sin justificar la tecnología.')
    )
