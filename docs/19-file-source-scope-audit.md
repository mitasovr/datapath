# Аудит файловых источников и стабильных контрактов

> Исторический аудит прежнего файлового конвейера. Актуальный контракт загрузки описан в [Form API](16-form-api.md).

Дата: 5 ноября 2026. Задача аудита: DP-165DE, связана с DP-CA2FC.

## Вывод

Реализована большая часть архитектурного фундамента и рабочий вертикальный
сценарий одного банковского XLS. Исходная задача целиком не завершена:
универсальный файловый вход, PDF до стабильного контракта, единая публикация и
дедупликация, полный UI и сквозная матрица acceptance остаются открытыми.
Статусы verified у библиотечных задач нельзя переносить на готовность всей цепочки.

Аудит относится к рабочему дереву относительно HEAD: до добавления этого отчёта
140 изменённых/новых файлов, 30 817 добавленных и 556 удалённых строк. Это объём
diff, а не объём бизнес-логики: в него входят fixtures, схемы и UI JSON.
Основание требований — предоставленная пользователем реконструкция постановки
и актуальные описания задач, прочитанные через GraphQL работающего instance local.

## Покрытие исходной постановки

| Требование | Оценка текущего результата |
| --- | --- |
| Переиспользуемая настройка по образцу | Реализованы декларации и скил; для одного реального банковского XLS журнал фиксирует настройку и автоматический replay на 142 строки. Переносимость на другие классы ещё не доказана. |
| Файл, таблицы, стабильный контракт как разные уровни | Реализованы ExtractedDataset, semantic registry, роли и cardinality таблиц, stableContracts, mappings, JSON Schema и SQL assertions. |
| Один ресурс, несколько разделов, общая БД | Соблюдено в banking, storage banking.sqlite. Разделы sources/source/transactions/merchant-rules присутствуют. |
| XLS/XLSX/CSV/TSV/PDF через общий вход | XLS/XLSX и базовый native PDF подключены. CSV/TSV имеют отдельный parser и tests, но extract_file их не dispatch-ит. |
| Rust extractor вместо npm-wrapper | Есть настоящий Rust crate, in-process dependency, CLI, Layout IR, golden fixtures. Crate находится внутри monorepo, publish=false; самостоятельная библиотечная поставка и mobile boundary не завершены. Полная замена прежнего внешнего проекта этим аудитом не подтверждена. |
| Детерминированное 0/1/N matching | Реализовано на уровне extraction и semantic registries, включая строгие схемы и неоднозначность. |
| Полная агентская настройка | Скилы настройки, PDF DSL и безопасного обнаружения существуют. Есть context API и guarded resume. Универсальное предложение/выбор класса остаётся агентской процедурой; публикация runtime фактически ограничена transactions/v1. |
| Staging → bank/owner dedup → final view | Для одного банковского формата есть SQL-цепочка. transactions_stable пока SELECT из одного icard_transactions; несколько банков и несколько adapters с UNION ALL в примере не показаны. |
| Ключ и дедупликация между форматами | Rust fingerprint/reconciliation и tests существуют. Банковский UI использует другую SQL-реализацию; единая семантика и реальные перекрывающиеся форматы не подтверждены. |
| Синхронная форма и долговечная очередь | Реализованы queue, artifacts, статусы, lease/recovery, replay, source instances. Полное равенство downstream sync/worker не достигнуто: run_form_worker_once вызывает resume без contract registries. Выбор исполнителя agent/local LLM в проверенном пути не реализован. |
| UI источников, файлов, очереди, evidence | Частично: список/создание/страница источника, XLS/XLSX upload, дата в истории, транзакции. Нет полного UI очереди, evidence, diagnostics/validation, переименования. |
| Два отдельных скила | Реализованы, разделение discovery и authoring выдержано. Дополнительно выделен PDF authoring skill. |
| Сквозной XLS/PDF acceptance | Есть историческое live evidence одного XLS и текущие автоматические tests. PDF unknown→authoring→contract→UI, реальные overlaps, второй банк/владелец и mobile acceptance не завершены. |

## Изменения замысла в процессе

1. **Материализованная публикация заменена вычисляемыми view.** Текущее описание
   в docs/17 явно фиксирует storageMode=view: GraphQL читает производные view,
   старые published_transactions UI не использует. Это позволяет применять
   изменения mapping к старым raw imports без повторной загрузки. Цена —
   изменение воспроизводимости и границы атомарности. Старый receipt теперь
   подтверждает проверку в момент обработки, а не неизменный набор результатов.
2. **Добавлен durable source instance.** Клиент передаёт source_instance_id,
   сервер разрешает provider/subject и сохраняет контекст. Это полезное
   уточнение исходного понятия источника, а не посторонний scope.
3. **Extraction DSL применяется и к таблицам XLS.** Для банковской преамбулы
   добавлен декларативный records.ignoreWhen, общий для форматов.
4. **Реальный банковский сценарий расширил продукт.** Появились merchant parsing,
   source_unique_key из details, LIKE-правила, inline-редактор и история правил.
   Это выходит за первоначальный минимум ingestion/contract.
5. **Расширен общий UI runtime.** Композиция таблиц, сортировка через URL,
   inline forms, frontend snapshots и быстрое применение UI — инфраструктурные
   улучшения, вызванные банковским примером.
6. **Уточнены безопасные границы агента.** Read-only attention, sanitized context,
   revision guards и явный выбор project/instance уменьшают риск работы не с тем
   источником. Это обоснованное развитие исходного workflow.
7. **Mobile отложен; PDF ограничен базовым native-text.** По переданному контексту
   отсрочка mobile согласована. OCR и сложные fonts/matrices вынесены отдельно;
   они не должны маскировать незавершённость даже базового PDF downstream.

## Существенные расхождения реализации

### Публикация не защищает данные, которые читает UI

В datapath-form-api/src/lib.rs handle_multipart сначала вызывает runtime.submit,
а потом run_domain_pipeline и validation. ResumeFormSteps также сначала
сохраняет raw import, затем проверяет mapping. publish_active_mapping читает view,
валидирует, вычисляет Rust reconciliation, но возвращает только число строк и
receipt. Результат reconciliation не становится источником UI.

transactions_stable читает icard_transactions, а та — все подходящие raw imports
без фильтра успешного completed/publication. Следовательно, failure последующей
валидации не откатывает уже записанный raw import и не гарантирует его невидимость
в стабильных view. Это противоречит исходному требованию отсутствия частичной
публикации. Библиотечный publish_transactions_sqlite действительно атомарен,
но текущий Form API его не вызывает.

Проверка на SQLite in-memory с реальными SQL-файлами: raw строка с currency=INVALID
немедленно видна в transactions_stable. Это проверка границы SQL, а не отправка
невалидного файла в пользовательский runtime.

### В продукте существуют две семантики дедупликации

Rust transaction_fingerprint нормализует время в UTC, сумму, текст и включает
provider/subject; reconciliation предпочитает source ID как evidence. SQL
icard_transactions использует текстовую конкатенацию, hex и собственные window
functions. Результат Rust вычисляется отдельно и фактически используется для
validatedRows. При изменении одного алгоритма UI не обязан следовать ему.

Синтетическая проверка SQL: одинаковые bank reference, время, сумма и владелец
при разных merchant-текстах дают две операции. Это не универсальное требование
сливать любые похожие платежи; это контрпример достаточности текущего механизма
для сопоставления одной операции между различающимися форматами. В примере
зарегистрирован только один adapter, поэтому полный cross-format сценарий ещё
не продемонстрирован. Совпадающие реальные платежи в тестовых multiplicity cases
сохраняются, но это более узкая гарантия.

### CSV и TSV не включены в единый файловый dispatch

extract_delimited и его tests существуют. Однако extract_file принимает только
XLS/XLSX/PDF и возвращает unsupported_input для остальных. Значит наличие parser
не равно выполнению требования общего входа Form API/queue/agent.

### PDF extraction не доведён до semantic dataset

pipeline_extraction_from_parsed для любого PDF создаёт NeedsAgent и placeholder
dataset, а не таблицы, полученные выбранным DSL. В Form API extraction.records
могут сохраниться, но resolved_pipeline_semantics читает именно этот исходный
dataset. При подключённом строгом semantic registry отсутствует мост
DSL result → табличный ExtractedDataset → source-format matching.

Тест known_pdf_is_matched_extracted_and_persisted_synchronously подтверждает
узкий extraction/storage path, а не банковский stable-contract путь целиком.
В banking нет зарегистрированного PDF формата/mapping. Сам PDF provider также
базовый: сложные fonts/ToUnicode, полноценная геометрия и OCR остаются открытыми.

### Летнее время преобразуется неверно

bulgarian-statement-transactions-v1.sql дописывает :00+02:00 для любой даты.
Для Europe/Sofia 1 июля 2026 нужен +03:00. Проверка на синтетической строке
воспроизвела часовое смещение. Это влияет и на occurred_at, и на fingerprint.

### Переиспользование контрактов пока ограничено

Реестры декларативны и допускают несколько контрактов. Но publish_active_mapping
отклоняет target, отличный от transactions/v1, и десериализует строки как
TransactionV1. Новый класс данных требует изменения runtime, а не только нового
набора деклараций. Для первого банковского среза это допустимое ограничение,
для общей исходной цели — незавершённая часть.

## Что осталось сделать

Приоритет 1 — согласовать и реализовать единую границу публикации для view-mode,
исключить видимость не прошедших проверку imports; свести SQL/Rust dedup к одному
авторитетному поведению; исправить timezone; подключить CSV/TSV; соединить PDF DSL
с semantic ExtractedDataset; обеспечить contracts в worker path.

Приоритет 2 — закрыть DP-DF61C: очередь и состояния, diagnostics, extracted
tables/evidence, полная история загрузок и переименование источника через журнал,
несколько файлов и переход после upload. Текущий source UI ограничен XLS/XLSX,
одним FileInput без multiple и историей только с created_at.

Приоритет 3 — завершить DP-72CB7 на разных новых файлах, а не только идентичном
content replay: unknown XLS/PDF → authoring → automatic next-file processing;
реальные overlapping statements, два формата банка, второй банк и владелец;
recovery и совпадение UI с проверенным результатом. Затем отдельно согласованные
mobile bindings и PDF/OCR capabilities, самостоятельная поставка extractor.

DP-CA2FC, DP-F11B9 и DP-72CB7 обоснованно остаются in_progress. DP-DF61C уже
частично реализована другими задачами, поэтому not_started не описывает покрытие
всего UI. Поздние UI/merchant задачи требуют связей с основной веткой, чтобы
агрегация журнала не теряла фактически выполненную работу. Исходные статусы в
рамках аудита не изменялись.

## Проверка аудита

- cargo test -p datapath-data-contracts -p datapath-extract
  -p datapath-processing-core -p datapath-form-api: 129 tests passed.
- pnpm test из runtime/frontend: 177 tests, 23 files passed.
- python3 -m unittest discover -s runtime/data/tests -p 'test_*.py': 54 passed.
- python3 -m unittest discover -s runtime/cli/tests -p 'test_*.py': 70 passed.
- datapath validate --project examples/ui-vega --json: 71 files, 0 errors/warnings.
- Синтетические SQLite-проверки реальных resource SQL: DST mismatch,
  отсутствие publication gate и зависимость dedup от merchant текста воспроизведены.
- git diff --check HEAD: четыре замечания new blank line at EOF в уже добавленных
  Cargo.toml и grouped-rows fixtures. Это косметика, отдельно от смысловых дефектов.
- Instance local проверен как running/healthy. Записи пользователей не менялись,
  исходные файлы и содержимое attention item не читались, новые imports не создавались.
- Исторический live XLS acceptance взят из журнала DP-C9C3F/DP-376C2;
  новый live upload, browser UI acceptance и mobile запуск в этом аудите не выполнялись.

Для investigation применены существующие executable checks, а не новые тесты
производственного кода. Синтетические probes воспроизводят текущие ограничения;
исправления и их TDD остаются отдельной работой.
