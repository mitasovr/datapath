//! Direct NDC comparisons and ordering for registered collection columns.
//! Only known identifiers and fixed operators enter SQL. Values are bound.
use super::identifier;
use anyhow::{ensure, Result};
use serde::Deserialize;
use serde_json::{Map, Value};

// Track every column needed by a query, including non-projected predicates
// and order targets. A view can skip costly counts when only listing names.
pub(super) struct Columns<'a> {
    available: &'a Map<String, Value>,
    used: std::collections::BTreeSet<String>,
}

impl<'a> Columns<'a> {
    pub fn new(available: &'a Map<String, Value>) -> Self {
        Self {
            available,
            used: Default::default(),
        }
    }

    pub fn select(&mut self, name: &str) -> Result<String> {
        ensure!(
            identifier(name) && self.available.contains_key(name),
            "unsupported column"
        );
        self.used.insert(name.to_owned());
        Ok(format!(r#""{name}""#))
    }

    pub fn hint(&self, table: &str) -> String {
        // Both table and column names have passed identifier validation.
        let names = self
            .used
            .iter()
            .map(|name| format!("'{name}'"))
            .collect::<Vec<_>>()
            .join(",");
        format!(r#"SET VARIABLE "datapath_columns_{table}" = [{names}]"#)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Column {
    #[serde(rename = "type")]
    kind: String,
    name: String,
    #[serde(default)]
    path: Vec<Value>,
    #[serde(default)]
    arguments: Map<String, Value>,
    field_path: Option<Vec<String>>,
}

impl Column {
    fn sql(&self, columns: &mut Columns) -> Result<String> {
        ensure!(
            self.kind == "column"
                && self.path.is_empty()
                && self.arguments.is_empty()
                && self.field_path.as_ref().is_none_or(Vec::is_empty),
            "unsupported comparison or ordering target"
        );
        columns.select(&self.name)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, tag = "type", rename_all = "snake_case")]
pub(super) enum Operand {
    Scalar { value: Value },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, tag = "type", rename_all = "snake_case")]
pub(super) enum Predicate {
    And {
        expressions: Vec<Predicate>,
    },
    Or {
        expressions: Vec<Predicate>,
    },
    Not {
        expression: Box<Predicate>,
    },
    UnaryComparisonOperator {
        column: Column,
        operator: String,
    },
    BinaryComparisonOperator {
        column: Column,
        operator: String,
        value: Operand,
    },
}

impl Predicate {
    pub fn sql(&self, columns: &mut Columns, params: &mut Vec<Value>) -> Result<String> {
        match self {
            Self::And { expressions } | Self::Or { expressions } => {
                let and = matches!(self, Self::And { .. });
                if expressions.is_empty() {
                    return Ok(if and { "TRUE" } else { "FALSE" }.into());
                }
                let parts = expressions
                    .iter()
                    .map(|p| p.sql(columns, params))
                    .collect::<Result<Vec<_>>>()?;
                Ok(format!(
                    "({})",
                    parts.join(if and { " AND " } else { " OR " })
                ))
            }
            Self::Not { expression } => Ok(format!("NOT ({})", expression.sql(columns, params)?)),
            Self::UnaryComparisonOperator { column, operator } => {
                ensure!(operator == "is_null", "unsupported unary operator");
                Ok(format!("{} IS NULL", column.sql(columns)?))
            }
            Self::BinaryComparisonOperator {
                column,
                operator,
                value: Operand::Scalar { value },
            } => {
                ensure!(
                    operator == "_eq"
                        && (value.is_string() || value.is_number() || value.is_boolean()),
                    "expected scalar equality"
                );
                params.push(value.clone());
                Ok(format!("{} = ?", column.sql(columns)?))
            }
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct OrderBy {
    elements: Vec<Element>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Element {
    target: Column,
    order_direction: String,
}

impl OrderBy {
    pub fn apply(&self, columns: &mut Columns, sql: &mut String) -> Result<()> {
        for (i, element) in self.elements.iter().enumerate() {
            sql.push_str(if i == 0 { " ORDER BY " } else { ", " });
            sql.push_str(&element.target.sql(columns)?);
            sql.push_str(match element.order_direction.as_str() {
                "asc" => " ASC NULLS FIRST",
                "desc" => " DESC NULLS LAST",
                _ => anyhow::bail!("unsupported direction"),
            });
        }
        Ok(())
    }
}
