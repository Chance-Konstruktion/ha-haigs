# HAIGS

**H**ome **A**ssistant **I**ndependent **G**it **S**ource

<p align="center">
  <img src="logo.png" alt="Логотип HAIGS" width="192">
</p>

> [🇬🇧 English](README.md) · [🇩🇪 Deutsch](README.de.md) · [🇨🇳 简体中文](README.zh-Hans.md) · 🇷🇺 Русский · [🇪🇸 Español](README.es.md)

Магазин пользовательских компонентов Home Assistant, размещённых не на GitHub, а в **GitLab**, **Gitea** или **Forgejo** ([Codeberg](https://codeberg.org)). Добавляйте их, находите новые и поддерживайте в актуальном состоянии — на собственном сервере или в публичных репозиториях.

Home Assistant Marketplace (с версии 2026.11 — ранее HACS) поддерживает только GitHub. HAIGS — отдельная интеграция, работающая *параллельно* с ним и дополняющая его поддержкой GitLab, Gitea и Forgejo/Codeberg. Она также продолжает управлять приложениями **AppDaemon** и скриптами **Python**, с которыми Marketplace не работает. HAIGS не является форком и не изменяет код Marketplace.

## Возможности

- **Знакомая панель магазина** — та же таблица, группы, поиск, фильтры и страница сведений, что и в магазине HACS; добавлена колонка *Источник* с указанием forge-платформы и хоста.
- **Любое количество экземпляров** — GitLab, Gitea и Forgejo в любых сочетаниях; у каждого экземпляра собственный токен и интервал проверки. Провайдер определяется автоматически.
- **Обнаружение** — проекты с темой `hacs` появляются в разделе *Новые*; вторая тема (`hacs-plugin`, `hacs-theme` и т. п.) задаёт категорию.
- **Пользовательские репозитории** — вставьте URL любого проекта, выберите категорию и установите его.
- **Обновления** — для каждого установленного репозитория создаётся отдельная сущность обновления; сначала используются релизы, а при их отсутствии — теги.
- **Безопасная установка** — архивы проверяются на выход за пределы путей, размер, число файлов и символические ссылки; файлы подготавливаются во временном каталоге и переключаются атомарно, при ошибке выполняется откат; при удалении убираются только установленные файлы.
- **Режим разработчика** — для каждого экземпляра можно устанавливать последний коммит ветки по умолчанию вместо релиза.
- **Необязательный официальный каталог HACS** — около 4000 репозиториев HACS можно показывать в том же магазине, чтобы хватало одной записи в боковой панели. Marketplace показывает тот же каталог; в HAIGS эта возможность оставлена как опция и по умолчанию отключена.
- **Значки интеграций** из каталога `brand/` репозитория через прокси брендов Home Assistant.
- **Понятные дальнейшие действия** после установки интеграции: подсказка о перезапуске, кнопка настройки или сообщение о необходимости конфигурации YAML.

Подробнее: [docs/features.md](docs/features.md) · Сайт: <https://chance-konstruktion.github.io/ha-haigs/>

## Установка

**Через Marketplace (Home Assistant 2026.11 и новее)**

Установщик HACS перестаёт работать в Home Assistant 2026.11 — его встроенным преемником стал Marketplace. Для пользовательских репозиториев требуется подключение к GitHub (вход через устройство, только чтение); Marketplace проведёт вас через настройку.

1. *Настройки → Marketplace → ⋮ → Пользовательские репозитории → Добавить по ссылке* → `https://github.com/Chance-Konstruktion/ha-haigs`, тип *Интеграция*.
2. Загрузите **HAIGS**, при запросе перезапустите систему и перейдите к шагу 3.

**Через HACS (Home Assistant до версии 2026.10 включительно)**

[![Откройте свой экземпляр Home Assistant и этот репозиторий в HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Chance-Konstruktion&repository=ha-haigs&category=integration)

Или вручную:

1. HACS → ⋮ → *Пользовательские репозитории* → `https://github.com/Chance-Konstruktion/ha-haigs`, тип *Интеграция*.
2. Загрузите **HAIGS** и перезапустите Home Assistant.
3. *Настройки → Устройства и службы → Добавить интеграцию* → **HAIGS**. Укажите хост (gitlab.com, codeberg.org, gitea.com или собственный сервер); для приватных репозиториев нужен токен только для чтения. Провайдера оставьте в режиме **auto**.

   [![Откройте свой экземпляр Home Assistant и начните настройку интеграции.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=haigs)
4. **HAIGS** появится в боковой панели. Другие экземпляры добавляются таким же способом.

**Вручную:** распакуйте файл `haigs-vX.Y.Z.zip` из раздела
[релизов](https://github.com/Chance-Konstruktion/ha-haigs/releases) в каталог конфигурации, перезапустите Home Assistant и перейдите к шагу 3.

**Без GitHub:** HAIGS также публикуется в домашнем экземпляре проекта:
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs` (публичный, учётная запись не нужна). Распакуйте `haigs-vX.Y.Z.zip` из его
[релизов](https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs/-/releases) в каталог конфигурации и перезапустите Home Assistant. Чтобы HAIGS мог обновляться оттуда самостоятельно: добавьте экземпляр `gitlab.schanz.ipv64.net` в HAIGS, затем выберите *Параметры → Добавить пользовательский репозиторий* →
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs`.

**Перенос репозитория из HACS в HAIGS:** сначала удалите его из HACS (HACS → репозиторий → ⋮ → *Удалить*). Иначе HACS продолжит проверять его и при каждом запуске записывать в журнал сообщение `no manifest at custom_components/None`.

**Язык:** названия атрибутов сущностей обновления HAIGS по умолчанию немецкие (`quelle`, `veroeffentlicht_am`, `kategorie`, `vorabversionen`, `fehler`). Выберите *English* в диалоге настройки или в разделе *Параметры → Язык*, чтобы использовать `source`, `published_at`, `category`, `prereleases`, `error`.

**Требования:** Home Assistant 2025.2 или новее. Токен нужен только для приватных репозиториев (`read_api` в GitLab, токен только для чтения в Gitea/Forgejo).

## Владельцам репозиториев

1. Установите для проекта тему `hacs`.
2. Разместите корректный файл `hacs.json` в ветке по умолчанию:

   ```json
   {
     "name": "My integration",
     "render_readme": true,
     "homeassistant": "2025.2.0"
   }
   ```

3. Публикуйте релизы или теги. Стандартная структура HACS (`custom_components/<domain>/`) работает и без собранного архива; при наличии релиза ровно с одним ZIP-вложением он будет предпочтительным.

Другие варианты структуры и параметры: [docs/features.md](docs/features.md#for-repository-owners).

## Устранение неполадок

См. [docs/features.md](docs/features.md#troubleshooting) — проверка соединения, самоподписанные сертификаты, отсутствующие репозитории и задержки обновлений.

## Разработка

```bash
python -m pytest -q                                              # core, no HA
python -m pytest tests_ha -q -p pytest_homeassistant_custom_component
```

В Windows сначала установите `PYTHONUTF8=1`. Разработка ведётся на собственном сервере GitLab, а репозиторий зеркалируется на GitHub; идентификаторы в коде и инженерные заметки написаны на немецком языке. См. [ARCHITEKTUR.md](ARCHITEKTUR.md), [CHANGELOG.md](CHANGELOG.md) и [MITARBEIT.md](MITARBEIT.md).

## Лицензия

[MIT](LICENSE) — Copyright (c) 2026 chance-konstruktion и участники проекта HAIGS.
