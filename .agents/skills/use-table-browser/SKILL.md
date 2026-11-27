---
name: use-table-browser
description: Publish SQLite tables and views in the Datapath table browser, connect a provider, or investigate why a relation is missing from its catalog. Also use for browser drilldown and journal lineage.
---

Когда пользователь просит добавить таблицу в браузер, подключить базу или выяснить, почему отношение отсутствует в каталоге, начните с [инструкции по публикации таблицы](../../../examples/ui-vega/.datapath/resources/table_browser/README.md). Определите владельца базы и проверьте, обнаруживается ли модель провайдера через интроспекцию GraphQL под текущей ролью. Проверьте физическое имя, dbt-узел и ключ строки. При реализации подтвердите появление записи в опубликованном каталоге через GraphQL.

При вопросах о детализации и истории сверяйте гранулярность физического отношения и доступные таблицы с реестром источника.
