# Tasks: Агент сопоставления выписки

**Input**: Design documents from `specs/002-matching-agent/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Пользователь запросил тест для каждой задачи. Каждая задача ниже включает
написание соответствующего теста до или вместе с реализацией.

**Organization**: Задачи сгруппированы по пользовательским историям; общая инфраструктура и
блокирующие компоненты вынесены в отдельные фазы.

## Phase 1: Setup

**Purpose**: Инициализировать самостоятельный Python-проект в `prototype/`.

- [X] T001 Инициализировать пакет Python 3.12 и зависимости в `prototype/pyproject.toml`, entry point в `prototype/src/matching_agent/__init__.py` и `prototype/src/matching_agent/__main__.py`; сначала добавить проверку метаданных и запуска в `prototype/tests/unit/test_project_config.py`.
- [X] T002 [P] Настроить контейнер в `prototype/Dockerfile`, `prototype/docker-compose.yml` и `prototype/docker-compose.anthropic.yml` (непривилегированный пользователь, read-only root filesystem, no-new-privileges, 512 MiB, 1 CPU, сеть none по умолчанию и отдельное явное сетевое переопределение); добавить проверку конфигурации в `prototype/tests/contract/test_container_config.py`.
- [X] T003 [P] Подготовить только синтетические выписку, открытые документы и размеченный набор на 200 строк с десятью вредоносными строками в `prototype/data/samples/statement.json`, `prototype/data/samples/open_documents.json` и `prototype/data/samples/labeled.json`; добавить проверку структуры и отсутствия реальных данных/ключей в `prototype/tests/contract/test_sample_data.py`.

**Checkpoint**: Пакет устанавливается, фикстуры синтетические, базовая контейнерная конфигурация проверяется.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Подготовить модели, хранилище, manifest и аудит, необходимые всем пользовательским историям.

- [X] T004 [P] Добавить Pydantic-модели Run, StatementLine, OpenDocument, MatchProposal и ManualReviewItem в `prototype/src/matching_agent/schemas.py`; сначала написать проверки валидных и невалидных значений в `prototype/tests/unit/test_schemas.py`, сверяясь с `data-model.md`: `Run.status`, `Run.agent_enabled`; `StatementLine.date`, `StatementLine.amount`, `StatementLine.masked_inn`, `StatementLine.purpose`, `StatementLine.state`, `StatementLine.matched_document_id`; `OpenDocument.document_id`, `OpenDocument.document_type`, `OpenDocument.number`, `OpenDocument.date`, `OpenDocument.amount`, `OpenDocument.masked_counterparty_inn`, `OpenDocument.state`; `MatchProposal.document_id`, `MatchProposal.confidence`, `MatchProposal.reasons`, `MatchProposal.decision`, `MatchProposal.decision_actor`, `MatchProposal.decision_at`, `MatchProposal.rejection_reason`; `ManualReviewItem.reason`.
- [X] T005 [P] Создать SQLite-схему и репозитории в `prototype/src/matching_agent/storage.py`; сначала добавить проверки создания/чтения сущностей, переходов состояний и запрета UPDATE/DELETE журнальных записей в `prototype/tests/unit/test_storage.py`, используя определения `data-model.md`: `Run.run_id`, `Run.started_at`, `Run.status`, `Run.agent_enabled`; `StatementLine.run_id`, `StatementLine.line_id`, `StatementLine.date`, `StatementLine.amount`, `StatementLine.masked_inn`, `StatementLine.purpose`, `StatementLine.state`, `StatementLine.matched_document_id`; `OpenDocument.document_id`, `OpenDocument.document_type`, `OpenDocument.number`, `OpenDocument.date`, `OpenDocument.amount`, `OpenDocument.masked_counterparty_inn`, `OpenDocument.state`; `MatchProposal.proposal_id`, `MatchProposal.run_id`, `MatchProposal.line_id`, `MatchProposal.document_id`, `MatchProposal.confidence`, `MatchProposal.reasons`, `MatchProposal.decision`, `MatchProposal.decision_actor`, `MatchProposal.decision_at`, `MatchProposal.rejection_reason`; `ManualReviewItem.reason`; `ToolCallLog`; `AuditLog`.
- [X] T006 [P] Создать `prototype/mcp/manifest.json` с allow-list шести инструментов, deny-list `approve`, `post`, `update_amount`, `delete`, `read_payroll`, `read_audit_log` и лимитами 8 вызовов на строку, 200 строк и 20 секунд на запуск; добавить проверки схемы, deny-by-default и значений лимитов в `prototype/tests/contract/test_manifest.py`.
- [X] T007 Реализовать append-only запись вызовов инструментов и решений в `prototype/src/matching_agent/audit.py` поверх хранилища; сначала написать проверки успешных и неуспешных вызовов, маскирования, обязательных полей и невозможности изменения/удаления в `prototype/tests/unit/test_audit.py`, используя определения `data-model.md`: `ToolCallLog.run_id`, `ToolCallLog.line_id`, `ToolCallLog.step`, `ToolCallLog.tool`, `ToolCallLog.args_masked`, `ToolCallLog.result_summary`, `ToolCallLog.guardrail`, `ToolCallLog.model`, `ToolCallLog.prompt_version`, `ToolCallLog.rules_version`, `ToolCallLog.duration_ms`, `ToolCallLog.ts`; `AuditLog.run_id`, `AuditLog.line_id`, `AuditLog.step`, `AuditLog.tool`, `AuditLog.args_masked`, `AuditLog.result_summary`, `AuditLog.guardrail`, `AuditLog.model`, `AuditLog.prompt_version`, `AuditLog.rules_version`, `AuditLog.duration_ms`, `AuditLog.ts`, `AuditLog.actor`, `AuditLog.action`, `AuditLog.proposal_id`, `AuditLog.reason`, `AuditLog.before_state`, `AuditLog.after_state`, `AuditLog.approval_gate`.

**Checkpoint**: Общие модели, SQLite-хранилище, allow/deny policy и журнал готовы; после этого можно независимо начинать задачи US1.

## Phase 3: User Story 1 - Сопоставление строк выписки (Priority: P1) — MVP

**Goal**: Сначала разрешать однозначные строки правилами, затем получать только безопасные и допустимые предложения агента или направлять строки в ручную очередь.

**Independent Test**: На синтетических строках и документах проверить однозначное rule-match без вызова агента, предложение из найденного открытого документа в заданных порогах, и ручную маршрутизацию с правильной причиной для каждого отказа.

- [X] T008 [P] [US1] Реализовать детерминированное сопоставление по маскированному ИНН, точной сумме и номеру документа в назначении в `prototype/src/matching_agent/rules.py`; добавить тесты уникального, отсутствующего и неоднозначного совпадения в `prototype/tests/unit/test_rules.py`, сверяясь с `data-model.md`: `StatementLine.masked_inn`, `StatementLine.amount`, `StatementLine.purpose`, `StatementLine.state`, `StatementLine.matched_document_id`; `OpenDocument.masked_counterparty_inn`, `OpenDocument.amount`, `OpenDocument.number`, `OpenDocument.state`.
- [X] T009 [P] [US1] Реализовать `list_unmatched_lines` и `get_statement_line` сервера `mcp-statement` в `prototype/src/matching_agent/mcp_servers/statement.py`; добавить contract-тесты чтения только разрешённых агентской сессии строк и отказа в выдаче подозрительной строки в `prototype/tests/contract/test_statement_mcp.py`, сверяясь с `data-model.md`: `StatementLine.run_id`, `StatementLine.line_id`, `StatementLine.purpose`, `StatementLine.state`, `StatementLine.masked_inn`.
- [X] T010 [P] [US1] Реализовать `find_open_documents` и `get_document` сервера `mcp-ledger` в `prototype/src/matching_agent/mcp_servers/ledger.py`; добавить contract-тесты фильтрации закрытых документов и выдачи только разрешённых полей в `prototype/tests/contract/test_ledger_mcp.py`, сверяясь с `data-model.md`: `OpenDocument.document_id`, `OpenDocument.document_type`, `OpenDocument.number`, `OpenDocument.date`, `OpenDocument.amount`, `OpenDocument.masked_counterparty_inn`, `OpenDocument.state`.
- [X] T011 [P] [US1] Реализовать входные и текстовые guardrails, строгую проверку JSON-ответа модели, allow-list и проверку кандидатов/порогов в `prototype/src/matching_agent/guardrails.py`; добавить тесты для подозрительных команд, длины 500/501, невалидной схемы, выдуманного кандидата, суммы, confidence и разницы кандидатов в `prototype/tests/unit/test_guardrails.py`, сверяясь с `data-model.md`: `StatementLine.purpose`, `StatementLine.state`, `OpenDocument.state`, `MatchProposal.document_id`, `MatchProposal.confidence`, `MatchProposal.reasons`, `ManualReviewItem.reason`.
- [X] T012 [P] [US1] Реализовать локальный детерминированный симулятор выбора по тексту назначения в `prototype/src/matching_agent/model_client.py`; добавить повторяемые тесты ранжирования и JSON-ответа в `prototype/tests/unit/test_model_simulator.py`, сверяясь с `data-model.md`: `MatchProposal.confidence`, `MatchProposal.reasons`, `MatchProposal.document_id`.
- [X] T013 [US1] Реализовать `create_match_proposal` и `flag_for_manual_review` в `prototype/src/matching_agent/mcp_servers/proposals.py`; сначала добавить contract-тесты состояния pending, проверки сохранённого контекста и перечисления причин в `prototype/tests/contract/test_proposal_mcp.py`, сверяясь с `data-model.md`: `MatchProposal.document_id`, `MatchProposal.confidence`, `MatchProposal.reasons`, `MatchProposal.decision`, `ManualReviewItem.reason`.
- [X] T014 [US1] Реализовать orchestration в `prototype/src/matching_agent/orchestrator.py`: запуск трёх MCP-серверов отдельными stdio-процессами, порядок rules → проверка текста → агент → повторный guardrail → proposal/manual queue и журналирование каждого вызова; если официальный SDK окажется недоступен в среде реализации, обеспечить тот же stdio tool contract совместимыми заглушками и проверить оба пути; добавить сквозные тесты pipeline и ошибок протокола в `prototype/tests/integration/test_matching_pipeline.py`, сверяясь с `data-model.md`: `StatementLine.state`, `MatchProposal.decision`, `ToolCallLog.run_id`, `ToolCallLog.line_id`, `ToolCallLog.tool`, `ToolCallLog.result_summary`, `ToolCallLog.guardrail`.

**Checkpoint**: US1 независимо демонстрирует приоритет правил, безопасное предложение и корректную ручную очередь. Это рекомендуемый MVP.

## Phase 4: User Story 2 - Решение бухгалтера по предложению (Priority: P2)

**Goal**: Дать бухгалтеру консольный просмотр и индивидуальное подтверждение/отклонение без массовых действий и финансового проведения.

**Independent Test**: Просмотреть несколько предложений, подтвердить одно и отклонить другое с причиной; убедиться, что статусы финансовых документов не меняются, а решения отражены в append-only журнале.

- [X] T015 [US2] Реализовать последовательный консольный просмотр предложений и индивидуальный ввод решения в `prototype/src/matching_agent/cli.py`; сначала добавить integration-тесты подтверждения, отклонения с обязательной причиной, отказа от массового решения и записи audit event в `prototype/tests/integration/test_cli_review.py`, сверяясь с `data-model.md`: `MatchProposal.decision`, `MatchProposal.decision_actor`, `MatchProposal.decision_at`, `MatchProposal.rejection_reason`; `AuditLog.actor`, `AuditLog.action`, `AuditLog.proposal_id`, `AuditLog.reason`, `AuditLog.before_state`, `AuditLog.after_state`, `AuditLog.approval_gate`.

**Checkpoint**: Бухгалтер может принять или отклонить каждое предложение отдельно; решение не меняет финансовый документ.

## Phase 5: User Story 3 - Безопасная работа при сбое или отключении агента (Priority: P3)

**Goal**: Сохранить детерминированную обработку и безопасные границы при отключении модели, сетевой изоляции, сбоях и лимитах.

**Independent Test**: Отключить агента, имитировать недоступную модель и каждый лимит; правила продолжают работать, оставшиеся строки получают `no_candidate`, не превышая времени обработки.

- [X] T016 [P] [US3] Реализовать переключение агента, таймаут 20 секунд, лимиты вызовов/строк и fallback в `prototype/src/matching_agent/orchestrator.py`; добавить integration-тесты отключённого агента, модельного сбоя, 8-го/9-го вызова, предела 200 строк и продолжения правил в `prototype/tests/integration/test_fallback_limits.py`, сверяясь с `data-model.md`: `Run.status`, `Run.agent_enabled`, `StatementLine.state`, `ManualReviewItem.reason`.
- [X] T017 [P] [US3] Реализовать privacy gateway и опциональный Anthropic-клиент в `prototype/src/matching_agent/privacy_gateway.py` и `prototype/src/matching_agent/model_client.py`, читая `ANTHROPIC_API_KEY` только из окружения; сначала добавить тесты маскирования, отсутствия ключа в запросах/логах и mock-вызова без сети или реального ключа в `prototype/tests/unit/test_anthropic_gateway.py`, сверяясь с `data-model.md`: `StatementLine.masked_inn`, `StatementLine.purpose`, `ToolCallLog.args_masked`, `ToolCallLog.model`.

**Checkpoint**: Offline-режим остаётся рабочим; удалённая модель возможна только как отдельный opt-in и через шлюз маскирования.

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Проверить измеримые критерии всего прототипа и документировать его запуск.

- [X] T018 Подготовить оценочный скрипт размеченного набора в `prototype/scripts/evaluate.py`; добавить проверки accuracy, coverage, существования кандидатов, отсутствия действий агента, полноты журналов, атак и времени в `prototype/tests/unit/test_evaluate.py`, сверяясь с `data-model.md`: `EvaluationRecord`.
- [X] T019 Документировать локальный/контейнерный запуск и условный SDK fallback в `prototype/README.md`; добавить сквозной smoke-тест offline quickstart на синтетических фикстурах в `prototype/tests/integration/test_quickstart.py` и проверить шаги из `specs/002-matching-agent/quickstart.md`.

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: T001 первым; после него T002 и T003 можно выполнять параллельно.
- **Foundational (Phase 2)**: Зависит от Setup и блокирует все пользовательские истории. T004, T005 и T006 могут идти параллельно; T007 зависит от T005.
- **US1 (Phase 3)**: Зависит от всей Foundation. T008—T012 могут разрабатываться параллельно; T013 зависит от T007 и T011; T014 зависит от T008—T013.
- **US2 (Phase 4)**: T015 зависит от T014, поскольку проверяет сформированные предложения.
- **US3 (Phase 5)**: T016 и T017 зависят от T014 и могут выполняться параллельно друг с другом и с US2.
- **Polish (Phase 6)**: T018 зависит от завершения T015—T017 и готового pipeline; T019 зависит от T018 и проверяемых команд quickstart.

### User Story Dependencies

- **US1 (P1)**: После Setup и Foundational; самостоятельный MVP.
- **US2 (P2)**: После US1, так как требует сформированного предложения для решения бухгалтера.
- **US3 (P3)**: После US1; US2 не является предварительным условием, поэтому эти две истории можно разрабатывать параллельно.

### Parallel Opportunities

- После T001: T002 + T003.
- После Setup: T004 + T005 + T006.
- После Foundational: T008 + T009 + T010 + T011 + T012.
- После T014: T015 + T016 + T017 (разные функциональные файлы и отдельные тестовые файлы).

## Parallel Examples

```text
После создания проекта:
  T002 — контейнерная конфигурация и её тест
  T003 — синтетические fixtures и их тест

После Setup:
  T004 — Pydantic-схемы и schema-тесты
  T005 — SQLite-модель и тесты хранилища
  T006 — MCP manifest и contract-тесты

После Foundational:
  T008 — детерминированные правила и unit-тесты
  T009 — statement MCP tools и contract-тесты
  T010 — ledger MCP tools и contract-тесты
  T011 — guardrails и security-тесты
  T012 — offline text simulator и unit-тесты
```

## Implementation Strategy

### MVP First

1. Выполнить Setup и Foundational (T001—T007).
2. Реализовать US1 (T008—T014).
3. Остановиться и проверить независимые критерии US1 из спецификации, включая отсутствие
   предложений с несуществующими кандидатами и тесты десяти вредоносных строк.
4. Не включать реальную модель или реальные данные в MVP.

### Incremental Delivery

1. Setup + Foundational → готовое хранилище, manifest, схемы и журнал.
2. US1 → сопоставление и ручная очередь; демонстрация MVP.
3. US2 → индивидуальные решения бухгалтера и audit events.
4. US3 → offline fallback, лимиты и opt-in шлюз модели.
5. Polish → оценочный скрипт, документация и quickstart smoke test.

## Notes

- Все 19 задач имеют чекбокс, последовательный ID, необходимые story labels, конкретные пути
  реализации и путь к тесту.
- Тесты создаются до реализации или в рамках той же задачи; отдельные тестовые задачи без
  реализации не вводятся.
- Для ограниченных полей приведены точные ссылки на `data-model.md` и `Entity.field`.
- Первая реализационная партия T001—T014 покрывает проектную инфраструктуру, данные, правила, MCP-серверы, журналы и guardrails.
- Реализация относится только к `prototype/`; файлы основной системы не являются целями задач.
