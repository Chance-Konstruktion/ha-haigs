# HAIGS

**H**ome **A**ssistant **I**ndependent **G**it **S**ource

<p align="center">
  <img src="logo.png" alt="Logotipo de HAIGS" width="192">
</p>

> [🇬🇧 English](README.md) · [🇩🇪 Deutsch](README.de.md) · [🇨🇳 简体中文](README.zh-Hans.md) · [🇷🇺 Русский](README.ru.md) · 🇪🇸 Español

Una tienda de componentes personalizados de Home Assistant alojados en **GitLab**, **Gitea** o **Forgejo** ([Codeberg](https://codeberg.org)) en lugar de GitHub. Añádelos, descúbrelos y mantenlos actualizados, tanto en servidores propios como en repositorios públicos.

Home Assistant Marketplace (desde 2026.11, anteriormente HACS) solo conoce GitHub. HAIGS es una integración independiente que funciona *junto a* Marketplace y lo complementa con soporte para GitLab, Gitea y Forgejo/Codeberg. También sigue gestionando aplicaciones **AppDaemon** y scripts **Python**, que Marketplace no admite. No es un fork ni modifica el código de Marketplace.

## Funciones

- **Panel de tienda familiar** — la misma tabla, grupos, búsqueda, filtros y página de detalles que en la tienda HACS, con una columna *Origen* que indica el forge y el host.
- **Cualquier número de instancias** — GitLab, Gitea y Forgejo en cualquier combinación; cada instancia tiene su propio token e intervalo de comprobación. El proveedor se detecta automáticamente.
- **Descubrimiento** — los proyectos con el tema `hacs` aparecen en *Nuevos*; un segundo tema (`hacs-plugin`, `hacs-theme`, …) establece la categoría.
- **Repositorios personalizados** — pega la URL de cualquier proyecto, elige una categoría e instálalo.
- **Actualizaciones** — se crea una entidad de actualización por cada repositorio instalado; primero se usan las versiones publicadas (releases) y, como alternativa, las etiquetas (tags).
- **Instalaciones seguras** — los archivos comprimidos se comprueban para detectar rutas que escapen del destino, tamaño, número de archivos y enlaces simbólicos; los archivos se preparan en un directorio temporal y se sustituyen de forma atómica, con reversión en caso de error; la desinstalación elimina exactamente lo que se instaló.
- **Modo desarrollador** — para cada instancia, permite instalar el último commit de la rama predeterminada en lugar de una versión publicada.
- **Catálogo oficial de HACS opcional** — muestra los aproximadamente 4000 repositorios de HACS en la misma tienda, de modo que basta con una sola entrada en la barra lateral. Marketplace muestra el mismo catálogo; HAIGS conserva esta función como opción, desactivada de forma predeterminada.
- **Iconos de integraciones** desde la carpeta `brand/` del repositorio, mediante el proxy de marcas de Home Assistant.
- **Siguientes pasos claros** después de instalar una integración: aviso de reinicio, botón de configuración o indicación cuando se necesita configuración YAML.

Más información: [docs/features.md](docs/features.md) · Sitio web: <https://chance-konstruktion.github.io/ha-haigs/>

## Instalación

**Mediante Marketplace (Home Assistant 2026.11 y posterior)**

El instalador de HACS deja de funcionar en Home Assistant 2026.11; Marketplace es su sucesor integrado. Los repositorios personalizados necesitan una conexión con GitHub (inicio de sesión mediante dispositivo, solo lectura); Marketplace te guía durante la configuración.

1. *Ajustes → Marketplace → ⋮ → Repositorios personalizados → Añadir desde enlace* →
   `https://github.com/Chance-Konstruktion/ha-haigs`, tipo *Integración*.
2. Descarga **HAIGS**, reinicia si se solicita y continúa con el paso 3.

**Mediante HACS (Home Assistant hasta 2026.10 inclusive)**

[![Abre tu instancia de Home Assistant y este repositorio en HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Chance-Konstruktion&repository=ha-haigs&category=integration)

O manualmente:

1. HACS → ⋮ → *Repositorios personalizados* →
   `https://github.com/Chance-Konstruktion/ha-haigs`, tipo *Integración*.
2. Descarga **HAIGS** y reinicia Home Assistant.
3. *Ajustes → Dispositivos y servicios → Añadir integración* → **HAIGS**. Introduce el host (gitlab.com, codeberg.org, gitea.com o tu propio servidor) y, para repositorios privados, un token de lectura. Deja el proveedor en **auto**.

   [![Abre tu instancia de Home Assistant e inicia la configuración de esta integración.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=haigs)
4. **HAIGS** aparecerá en la barra lateral. Añade más instancias del mismo modo.

**Manualmente:** descomprime `haigs-vX.Y.Z.zip` desde la
[página de versiones](https://github.com/Chance-Konstruktion/ha-haigs/releases) en tu directorio de configuración, reinicia y continúa con el paso 3.

**Sin GitHub:** HAIGS también se publica en su instancia de origen,
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs` (pública, no se necesita cuenta). Descomprime `haigs-vX.Y.Z.zip` desde sus
[versiones](https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs/-/releases) en tu directorio de configuración y reinicia. Para que HAIGS pueda actualizarse desde allí: añade la instancia `gitlab.schanz.ipv64.net` en HAIGS y, después, selecciona *Opciones → Añadir repositorio personalizado* →
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs`.

**Migrar un repositorio de HACS a HAIGS:** elimínalo primero de HACS (HACS → el repositorio → ⋮ → *Eliminar*). De lo contrario, HACS seguirá comprobándolo y escribirá `no manifest at custom_components/None` en el registro en cada ejecución.

**Idioma:** los nombres de los atributos de las entidades de actualización de HAIGS están en alemán de forma predeterminada (`quelle`, `veroeffentlicht_am`, `kategorie`, `vorabversionen`, `fehler`). Elige *English* en el diálogo de configuración o en *Opciones → Idioma* para obtener `source`, `published_at`, `category`, `prereleases`, `error`.

**Requisitos:** Home Assistant 2025.2 o posterior. Solo se necesita un token para repositorios privados (`read_api` en GitLab, un token de solo lectura en Gitea/Forgejo).

## Para propietarios de repositorios

1. Establece el tema `hacs` en tu proyecto.
2. Incluye un archivo `hacs.json` válido en la rama predeterminada:

   ```json
   {
     "name": "My integration",
     "render_readme": true,
     "homeassistant": "2025.2.0"
   }
   ```

3. Publica versiones o etiquetas. La estructura estándar de HACS (`custom_components/<domain>/`) funciona sin un archivo comprimido generado; si hay una versión publicada con exactamente un archivo ZIP adjunto, se prefiere ese archivo.

Más diseños y opciones: [docs/features.md](docs/features.md#for-repository-owners).

## Solución de problemas

Consulta [docs/features.md](docs/features.md#troubleshooting): prueba de conexión, certificados autofirmados, repositorios que faltan y retrasos en las actualizaciones.

## Desarrollo

```bash
python -m pytest -q                                              # core, no HA
python -m pytest tests_ha -q -p pytest_homeassistant_custom_component
```

En Windows, establece primero `PYTHONUTF8=1`. El desarrollo se realiza en un GitLab autoalojado y se mantiene un espejo en GitHub; los identificadores del código y las notas de ingeniería están en alemán. Consulta [ARCHITEKTUR.md](ARCHITEKTUR.md), [CHANGELOG.md](CHANGELOG.md) y [MITARBEIT.md](MITARBEIT.md).

## Licencia

[MIT](LICENSE) — Copyright (c) 2026 chance-konstruktion y los colaboradores de HAIGS.
