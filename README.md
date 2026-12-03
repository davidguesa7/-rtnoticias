# Recolección de Telegram para Lag

GitHub Actions recoge publicaciones de `@rtnoticias` y sube un archivo cifrado por lote. El repositorio no publica el contenido sin cifrar. Lag prepara el boletín; el flujo no usa Gemini ni genera resúmenes en GitHub.

- `main.py` guarda el texto y las leyendas sin truncarlos, fecha, enlace y referencia a publicaciones multimedia. No descarga videos, imágenes o audios.
- `capturas_lag.jsonl` solo publica datos de control: rango, conteo, identificador y huella del archivo cifrado.
- `ultimo_id.txt` avanza únicamente después de una subida confirmada. Si hay más de 500 publicaciones pendientes, el siguiente lote empieza donde terminó el anterior.
- La recolección se programa a las 11:15 UTC, antes del boletín de las 7:10 a. m. de California. También se admite ejecución manual de main.
- Los archivos cifrados se conservan 14 días. `lag-recipient.pem` contiene solo el certificado público. `resumen_hoy.txt` es histórico y ya no se actualiza.
