# Informe de entrega · SFI 0.5.1

**Biblioteca Emilio Carilla, FFyL, UNT · 3 de diciembre de 2026**

Se auditó la rama principal a partir del commit `aca6792762ba0520b034d65fea35cb60a9ff4c63`. Se revisaron el acceso SQLite, la importación, los dos motores de análisis, las revisiones individuales y por lote, las exportaciones, la interfaz Qt, el diagnóstico y los scripts de Windows. El repositorio no tenía incidencias abiertas al inicio de la revisión.

## Compatibilidad con el proyecto existente

La base original se abrió con `mode=ro`. La API de respaldo de SQLite generó una copia consistente. En ella se abrió el proyecto, se incorporaron índices y se regeneraron los dos análisis. Se compararon mediante SHA-256 todas las filas, ordenadas por rowid, de cada tabla de datos e historial antes y después.

| Tabla | Filas verificadas | Resultado |
|---|---:|---|
| Registros bibliográficos | 97.800 | Contenido idéntico |
| Candidatos | 71.585 | Contenido idéntico |
| Apariciones | 290.840 | Contenido idéntico |
| Menciones adicionales | 118.001 | Contenido idéntico |
| Revisiones de materias | 3 | Contenido idéntico |
| Historial | 3 | Contenido idéntico |

SQLite devolvió `ok` en la comprobación de integridad rápida y cero filas en la comprobación de claves externas. Los resultados derivados del análisis se pueden regenerar. Para repetir el procedimiento con otra base, usar `verificar_proyecto.py`.

## Correcciones y funcionalidades

- **Integridad de archivos.** Las exportaciones generan un archivo temporal junto al destino y lo reemplazan al finalizar. Se protege el proyecto abierto, sus archivos auxiliares y otros destinos SQLite existentes. Se comprobó que un fallo al reemplazar conserva la exportación previa. Abrir un archivo incompatible conserva la conexión al proyecto activo.
- **Revisión.** La fusión manual y el descarte comprueban vínculos con propuestas o variantes. La comparación distingue una fecha de nacimiento abierta de una fecha de muerte abierta. La aprobación múltiple verifica las filas seleccionadas dentro de una transacción y conserva una entrada tradicional de historial por candidato. Los lotes de materias conservan su reversión conjunta.
- **Cotejo.** Catalogación puede comparar con un archivo externo de autoridades y exportar candidatos con sus coincidencias y números de control. Hay informes por aparición para series y analíticas, con los posibles destinos locales. Los resultados requieren interpretación profesional.
- **MARC.** El 008 de autoridades tiene 40 posiciones y codifica el tipo de registro. Los campos 130 y 430 llevan los caracteres de no alfabetización en el segundo indicador. Las apariciones bibliográficas conservadas permiten recuperar el indicador de los antiguos 830. Cuando el dato resulta ambiguo se identifica el candidato y se detiene la exportación. Se rechazan registros o campos que exceden el tamaño de ISO 2709 y se preserva el archivo previo. Referencias técnicas de la Library of Congress al pie.
- **Rendimiento.** Se reutilizan las claves de comparación en el análisis avanzado. Se añadieron índices para variantes y menciones adicionales. Una búsqueda vacía evita normalizar encabezamientos fila por fila. La vista de registros asociados carga 200 apariciones por página.
- **Windows.** La compilación crea un directorio de entrega nuevo en cada ejecución. La base real estaba dentro de una distribución anterior. Se corrigió un conflicto de DLL ICU que impedía iniciar el ejecutable empaquetado. También se corrigió una conexión de diagnóstico que mantenía el archivo SQLite abierto en Windows.

## Pruebas ejecutadas

| Prueba | Resultado |
|---|---|
| Suite de regresión | 14 de 14 correctas. Incluye las dos pruebas existentes y las nuevas pruebas de integridad de archivos, SQLite, interfaz, MARC, cotejo y aprobación atómica. |
| Diagnóstico de la aplicación | 12 de 12 correctas con la base copiada. Esta batería también se invoca desde la suite. |
| Reimportación del XML bibliográfico completo en un proyecto vacío | 97.800 registros en 21,05 s. SQLite devolvió `ok` en `integrity_check`. |
| Análisis global | 71.585 candidatos examinados y 2.998 coincidencias materia-persona. Entre 1,31 y 1,76 s en dos ejecuciones. |
| Análisis avanzado | 56.173 candidatos elegibles, 1.157 pares, 5.534 denominaciones editoriales y cero coincidencias geográficas. Entre 15,16 y 18,24 s, frente a 76,32 s en una ejecución de 0.5.0 sobre otra copia del mismo proyecto. Son mediciones locales, con carga variable. |
| Interfaz Qt con el catálogo completo | Apertura y recorrido de las 14 secciones. En un encabezamiento con 4.175 apariciones se verificó el paso de las filas 1–200 a 201–400. |
| Exportaciones sobre una copia del catálogo | CSV con 71.585 candidatos. Las tres decisiones existentes produjeron 206 propuestas bibliográficas 600. Los informes de títulos procesaron 22.268 menciones de series y 46.775 de analíticas. |
| MARC e importación interrumpida | Lectura de retorno de XML e ISO 2709, cotejo en ambos formatos, 130/430 heredado y límites de longitud. Un XML incompleto revirtió las filas ya leídas. |
| Paquete distribuible | Compilación y arranque desde el ZIP extraído con los complementos Qt de Windows y fuera de pantalla. Ambos arranques abrieron la ventana, crearon un proyecto temporal, ejecutaron el diagnóstico y finalizaron con código 0. |

Entorno observado: Windows 11 de 64 bits, Python 3.13.12, PySide6 6.12.1, pymarc 5.4.1, RapidFuzz 3.14.7, defusedxml 0.7.1 y PyInstaller 6.22.3. `pip check` finalizó sin conflictos.

ZIP probado: `SFI-Autoridades-0.5.1-Windows.zip` · 50.130.471 bytes. SHA-256: `4e239f95c37046551cf490016631b0b57935bdd20be8aebaa226cd5d94494712`.

## Límites pendientes

La validación institucional de los tipos de autoridad, la carga en la instancia Koha de la UNT y la aceptación manual por Catalogación quedan pendientes. El cotejo de autoridades externas se ensayó con archivos de prueba. Los informes se basan en coincidencias textuales y pueden omitir variantes ortográficas o títulos con calificadores. El análisis avanzado omite bloques de más de 180 candidatos y la interfaz informa cuántos omitió. Las combinaciones nombre–título y los vínculos automáticos en Koha siguen fuera del flujo de escritura.

Las pruebas cubrieron un equipo Windows 11. Quedan pendientes la prueba en otra estación del personal y la evaluación visual de todos los diálogos a distintas escalas de pantalla. Las pruebas de concurrencia entre varias estaciones, interrupción física del equipo y recuperación ante fallos de disco no formaron parte de esta entrega.

[Campo 008 de autoridades](https://www.loc.gov/marc/authority/ad008.html) · [Campo 130](https://www.loc.gov/marc/authority/ad130.html) · [Campo 430](https://www.loc.gov/marc/authority/ad430.html)
