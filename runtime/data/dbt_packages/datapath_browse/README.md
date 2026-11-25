# Datapath SQLite table browser

Add the local package from `DATAPATH_DBT_PACKAGES_ROOT` to a SQLite dbt project. Call
`datapath_browse.physical_table(var('physical_browser_tables'))` in the
resource's `browse_table` model.

The registry uses the exact names of published SQLite tables or views as keys.
Each entry declares a dbt `source` pair or `model` name and a list of physical
`key` columns whose full tuple uniquely identifies a row. The registered
relation must exist when dbt compiles the browser model. A resource compiling a
SQLite view for runtime publication can create empty source tables and views
from its declarations before compilation.

The model returns `table` rows with physical DDL and row counts, `column` rows
with SQLite names, zero-based ordinals, and declared types, and `cell` rows with
native SQLite storage types and one-based row ordinals in key order. The
type-tagged composite row key distinguishes text, numbers, blobs, and nulls.
Cell values travel as text, with SQL nulls preserved, blobs in hexadecimal, and
numbers encoded without losing SQLite precision. The model exposes every
visible column, including generated SQLite columns, for each registered
relation.
