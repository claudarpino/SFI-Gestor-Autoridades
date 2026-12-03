# SFI — Gestor de Autoridades 0.5.1

Biblioteca Emilio Carilla · Facultad de Filosofía y Letras · Universidad Nacional de Tucumán.

## Abrir el proyecto de Catalogación

1. Extraer el ZIP completo en una carpeta nueva y abrir `SFI-Autoridades.exe`. Conservar la carpeta `_internal` junto al ejecutable.
2. En **Abrir proyecto**, seleccionar la base SQLite de trabajo. Esta opción recupera el catálogo, los candidatos, las revisiones y el historial. **Nuevo proyecto** e **Importar catálogo** sirven para iniciar otro proyecto.
3. Usar **Copia de seguridad** para guardar el proyecto en un archivo nuevo, preferentemente fuera de la carpeta del programa. Para restaurar, abrir esa copia.

## Revisar y entregar resultados

- Buscar un encabezamiento por tipo y estado. **Registros asociados** muestra las apariciones en páginas de 200 filas, con el inventario, la signatura y los datos MARC importados.
- Para aprobar varias formas ya verificadas, seleccionar las filas con Ctrl o Mayús y usar **Aprobar selección**. Revisar la lista completa y confirmar. Si una fila falla la validación, se cancela el lote. Cada aprobación conserva su propia entrada en el historial y se puede deshacer individualmente.
- **Análisis global** reúne materias compuestas y posibles duplicados. **Normalización avanzada** propone variantes, nombres geográficos y denominaciones editoriales. Verificar identidad, fechas y fuentes antes de fusionar. Se puede deshacer la última operación del historial, incluidos los lotes de materias.
- **Cotejar autoridades MARC** compara los candidatos activos con un archivo de autoridades MARCXML o ISO 2709. El CSV distingue coincidencia única, ambigua, ausencia de coincidencia e indicadores pendientes de revisión. Incluye el 001 externo cuando existe. Conserva calificadores, orden de subcampos e indicadores.
- **Cotejar series o analíticas** genera un CSV por aparición. Compara menciones 490 con títulos uniformes simples y títulos 773 con títulos bibliográficos locales. Los IDs del informe sirven para investigar cada coincidencia.
- **CSV** exporta la auditoría de candidatos. **Exportar propuestas 600** entrega las decisiones por aparición bibliográfica. **MARC** exporta las autoridades aprobadas y sus variantes en XML o ISO 2709. Validar el resultado en el entorno de prueba de Koha de la Biblioteca antes de importarlo.

## Desarrollo y pruebas en Windows

Con Python de 64 bits, ejecutar `iniciar.bat` para iniciar desde las fuentes. La primera instalación de dependencias requiere conectividad. Para generar una entrega independiente, ejecutar `compilar.bat`. El proceso ejecuta las pruebas, crea una carpeta nueva dentro de `dist`, comprueba el ejecutable y genera un ZIP.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe verificar_proyecto.py "D:\Catalogacion\proyecto.sqlite"
```

El verificador lee el proyecto mediante la API de respaldo de SQLite, analiza una copia temporal y compara todas las filas de las tablas de trabajo existentes. Requiere espacio libre para la copia y sus índices.

[Informe de auditoría, pruebas y límites de la versión 0.5.1](AUDITORIA-0.5.1.md)
