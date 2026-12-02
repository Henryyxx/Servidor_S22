# Proyectos · Alojamiento de aplicaciones (Etapa 3)

Cada subcarpeta de este directorio es una aplicación estática servida
por nginx en `https://<servidor>:8766/apps/<nombre>/`.

## Reglas

- Solo archivos estáticos (HTML/CSS/JS). Sin base de datos, sin puerto
  nuevo y sin llamadas a API externas por ahora.
- Cada app necesita un `index.html` en su carpeta raíz.
- Solo lectura: nginx no permite subir ni modificar archivos por HTTP.
- Sin listado de directorios (`autoindex off`): sin `index.html` no se
  ve nada.

## Añadir una app

```sh
mkdir -p ~/servidor/proyectos/<nombre>
# copia o crea ~/servidor/proyectos/<nombre>/index.html
```

Queda disponible de inmediato en `/apps/<nombre>/`, sin reiniciar nada.
El Control Center la lista en `/api/status` (campo `apps`) y en el
dashboard, y `~/servidor/scripts/check_apps.sh` comprueba su estado.

## App de ejemplo

- `hola/` — página estática de saludo, creada el 2026-11-15.
