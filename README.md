# SFI — Gestor de Autoridades 0.1.0
Biblioteca Emilio Carilla — UNT.

## Windows
Instalar Python 3.11 o 3.12 de 64 bits. Descargar el repositorio y ejecutar iniciar.bat. Requiere internet para instalar dependencias; el procesamiento es local. Ejecutar compilar.bat para crear dist/SFI-Autoridades/SFI-Autoridades.exe (conservar toda la carpeta). Pruebas: .venv\Scripts\python.exe -m unittest -v.

## Uso
Crear proyecto SQLite, importar catálogo XML o ISO 2709, revisar encabezamientos y sus registros asociados. Editar los subcampos JSON (ejemplo: [["a","Apellido, Nombre"],["d","1900-1980"]]), aprobar o descartar. Variantes son sugerencias, no identidad comprobada. Fusionar manualmente por ID y deshacer en orden inverso. Exportar CSV de auditoría o MARC de aprobados. Abrir una copia SQLite para restaurar.

## Límites y seguridad
Versión piloto sin prueba gráfica en Windows. No modifica Koha. No incluye conciliación contra autoridades existentes, vinculación automática de analíticas, validación masiva ni normalización de series. Los encabezamientos nombre-título quedan fuera de la extracción inicial. Materias compuestas y subdivisiones requieren revisión específica. No importar en producción: comprobar estructura MARC, tipos de autoridad y enlaces en entorno de prueba. No subir catálogo ni bases de datos a GitHub.
