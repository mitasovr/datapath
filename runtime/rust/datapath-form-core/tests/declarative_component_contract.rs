use jsonschema::{Resource, Validator};
use serde_json::{json, Map, Value};

const ACTION_SCHEMA_URI: &str = "https://datapath.local/schemas/action.schema.json";
const COMPONENT_SCHEMA_URI: &str = "https://datapath.local/schemas/component.schema.json";
const ACTION_SCHEMA_SOURCE: &str = include_str!("../../../contracts/schemas/action.schema.json");
const COMPONENT_SCHEMA_SOURCE: &str =
    include_str!("../../../contracts/schemas/component.schema.json");
const UI_SCHEMA_SOURCE: &str = include_str!("../../../contracts/schemas/ui.schema.json");

fn parse_schema(source: &str) -> Value {
    serde_json::from_str(source).expect("valid contract schema JSON")
}

#[test]
fn banking_inline_rule_interfaces_validate_against_the_public_ui_contract() {
    let validator = ui_validator();
    for source in [
        include_str!("../../../../examples/ui-vega/.datapath/resources/banking/ui/analytics.json"),
        include_str!(
            "../../../../examples/ui-vega/.datapath/resources/banking/ui/transactions.json"
        ),
        include_str!(
            "../../../../examples/ui-vega/.datapath/resources/banking/ui/merchant-rules.json"
        ),
    ] {
        let value: Value = serde_json::from_str(source).unwrap();
        let errors = validator
            .iter_errors(&value)
            .map(|error| error.to_string())
            .collect::<Vec<_>>();
        assert!(errors.is_empty(), "{}", errors.join("\n"));
    }
}

fn component_validator() -> Validator {
    let action = parse_schema(ACTION_SCHEMA_SOURCE);
    let component = parse_schema(COMPONENT_SCHEMA_SOURCE);
    jsonschema::options()
        .with_resource(ACTION_SCHEMA_URI, Resource::from_contents(action))
        .build(&component)
        .expect("valid component JSON Schema")
}

fn ui_validator() -> Validator {
    let action = parse_schema(ACTION_SCHEMA_SOURCE);
    let component = parse_schema(COMPONENT_SCHEMA_SOURCE);
    let ui = parse_schema(UI_SCHEMA_SOURCE);
    jsonschema::options()
        .with_resources(
            [
                (ACTION_SCHEMA_URI, Resource::from_contents(action)),
                (COMPONENT_SCHEMA_URI, Resource::from_contents(component)),
            ]
            .into_iter(),
        )
        .build(&ui)
        .expect("valid UI JSON Schema")
}

fn component(component_type: &str, props: Value) -> Value {
    json!({"type": component_type, "props": props, "children": []})
}

fn minimal_components() -> Vec<(&'static str, Value)> {
    vec![
        ("TwoColumnLayout", json!({"sidebarWidth": 240})),
        ("Sidebar", json!({"label": "Project navigation"})),
        ("Navigation", json!({"title": "Datapath"})),
        ("NavigationGroup", json!({"label": "Planning"})),
        ("NavigationItem", json!({"label": "Timeline"})),
        ("Main", json!({})),
        ("Table", json!({})),
        ("TableHead", json!({})),
        ("TableBody", json!({})),
        ("TableRow", json!({})),
        ("TableHeader", json!({"sort": "ascending"})),
        ("TableCell", json!({"value": "example"})),
        (
            "ActionButton",
            json!({"label":"Refresh", "action":{"type":"refreshQueries"}}),
        ),
        ("Details", json!({"label":"Edit"})),
        (
            "SelectInput",
            json!({"name":"match_type", "label":"Match", "options":[{"value":"exact","label":"Exact"}]}),
        ),
        (
            "MatchPreview",
            json!({"items":[],"field":"name","pattern":"A","matchType":"prefix"}),
        ),
        ("Card", json!({"title": "Tasks"})),
        ("TableBrowser", json!({})),
        (
            "TaskTracker",
            json!({
                "spec": {"$file": "../visualizations/project-gantt.task-tracker.json"},
                "data": {"source": "graphql", "queryId": "tasks", "endpoint": "/graphql",
                         "resultPath": ["data", "tasks"]},
            }),
        ),
        (
            "DataTable",
            json!({
                "source": "graphql",
                "queryId": "tasks",
                "endpoint": "/graphql",
                "resultPath": ["data", "tasks"],
                "columns": [{"field": "title", "label": "Title"}]
            }),
        ),
        (
            "TodoList",
            json!({
                "source": "graphql",
                "queryId": "todos",
                "endpoint": "/graphql",
                "resultPath": ["data", "todos"],
                "mutationEndpoint": "/api/forms"
            }),
        ),
        (
            "Query",
            json!({
                "queryId": "todo_by_id",
                "endpoint": "/graphql",
                "variables": {"todoId": {"$context": ["parameters", "todoId"]}},
                "resultSelector": ["data", "todo"],
                "as": "todo"
            }),
        ),
        ("Text", json!({"value": {"$context": ["todo", "title"]}})),
        (
            "ForEach",
            json!({
                "items": {"$context": ["todos"]},
                "as": "todo",
                "indexAs": "todoIndex",
                "itemKey": ["uuid"]
            }),
        ),
        (
            "Form",
            json!({"ariaLabel": "Create task", "endpoint": "/api/forms"}),
        ),
        ("FieldGroup", json!({})),
        ("TextInput", json!({"name": "title", "label": "Title"})),
        ("FileInput", json!({"name": "file", "label": "File"})),
        ("HiddenInput", json!({"name": "type", "value": "task"})),
        ("UUIDInput", json!({"name": "task_uuid", "seed": "task"})),
        ("SubmitButton", json!({"label": "Create"})),
        ("TodoSummary", json!({})),
        ("TodoItems", json!({"emptyMessage": "No todos"})),
        ("EmptyState", json!({"message": "No data"})),
        ("Outlet", json!({})),
    ]
}

#[test]
fn accepts_props_for_every_registered_component() {
    let validator = component_validator();
    for (component_type, props) in minimal_components() {
        let declaration = component(component_type, props);
        assert!(
            validator.is_valid(&declaration),
            "expected {component_type} declaration to be valid: {declaration}"
        );
    }
}

#[test]
fn rejects_unknown_props_for_every_registered_component() {
    let validator = component_validator();
    for (component_type, props) in minimal_components() {
        let mut props = props.as_object().cloned().unwrap_or_else(Map::new);
        props.insert("unexpected".to_string(), json!(true));
        let declaration = component(component_type, Value::Object(props));
        assert!(
            !validator.is_valid(&declaration),
            "expected {component_type} to reject unknown props"
        );
    }
}

#[test]
fn validates_table_browser_discovery_and_query_modes() {
    let validator = component_validator();
    for props in [
        json!({"mode":"discover","as":"providers"}),
        json!({"mode":"query","as":"records"}),
        json!({"mode":"query","resource":{"$context":["parameters","resource"]},
               "table":{"$context":["parameters","table"]},"as":"records"}),
    ] {
        assert!(validator.is_valid(&component("TableBrowserQuery", props)));
    }
    assert!(!validator.is_valid(&component("TableBrowserQuery",
        json!({"mode":"discover"}))));
}

#[test]
fn accepts_nonempty_table_browser_provider_props() {
    let validator = component_validator();
    assert!(validator.is_valid(&component(
        "TableBrowser",
        json!({
            "queryPrefix": "catalog",
            "browseRoute": "catalog-browser",
            "tableAliases": {"archive": "archive_events"},
            "recordKeyColumns": {"archive_events": "event_ref"},
        }),
    )));
    assert!(!validator.is_valid(&component(
        "TableBrowser",
        json!({"queryPrefix": ""}),
    )));
    assert!(!validator.is_valid(&component(
        "TableBrowser",
        json!({"browseRoute": ""}),
    )));
    for invalid in [
        json!({"tableAliases": {"": "tasks"}}),
        json!({"tableAliases": {"old": ""}}),
        json!({"recordKeyColumns": {"": "event_ref"}}),
        json!({"recordKeyColumns": {"archive_events": ""}}),
        json!({"wideTableMap": {"events": "tasks"}}),
        json!({"wideRecordFields": {"events": "uuid"}}),
        json!({"journalTables": ["tasks"]}),
        json!({"catalogExcludedTables": ["archive"]}),
        json!({"eventFieldColumns": {"events": ["title"]}}),
    ] {
        assert!(!validator.is_valid(&component("TableBrowser", invalid)));
    }
}

#[test]
fn accepts_actions_only_on_declared_component_props() {
    let validator = component_validator();
    let navigate = json!({
        "type": "navigate",
        "to": {
            "route": "details",
            "params": {"todoId": {"$context": ["row", "uuid"]}}
        }
    });

    assert!(validator.is_valid(&component(
        "DataTable",
        json!({
            "source": "graphql",
            "queryId": "tasks",
            "endpoint": "/graphql",
            "resultPath": ["data", "tasks"],
            "columns": [{"field": "title", "label": "Title"}],
            "rowAction": navigate
        }),
    )));
    assert!(validator.is_valid(&component(
        "NavigationItem",
        json!({
            "label": "Tasks",
            "action": {"type": "navigate", "to": {"route": "list"}}
        }),
    )));
    assert!(!validator.is_valid(&component(
        "Card",
        json!({
            "title": "Tasks",
            "action": {"type": "navigate", "to": {"route": "list"}}
        }),
    )));
}

#[test]
fn validates_context_expressions_in_graphql_variables() {
    let validator = component_validator();
    let props = |variables: Value| {
        json!({
            "source": "graphql",
            "queryId": "tasks",
            "endpoint": "/graphql",
            "variables": variables,
            "resultPath": ["data", "tasks"],
            "columns": [{"field": "title", "label": "Title"}]
        })
    };

    assert!(validator.is_valid(&component(
        "DataTable",
        props(json!({"groupId": {"$context": ["parameters", "groupId"]}})),
    )));
    assert!(!validator.is_valid(&component(
        "DataTable",
        props(json!({"groupId": {"$ref": ["parameters", "groupId"]}})),
    )));
}

#[test]
fn validates_query_selector_and_context_contract() {
    let validator = component_validator();
    let props = |selector: Value, variables: Value| {
        json!({
            "queryId": "todo_by_id",
            "endpoint": "/graphql",
            "variables": variables,
            "resultSelector": selector,
            "as": "todo"
        })
    };

    assert!(validator.is_valid(&component(
        "Query",
        props(
            json!(["data", "todo"]),
            json!({"todoId": {"$context": ["parameters", "todoId"]}}),
        ),
    )));
    assert!(!validator.is_valid(&component("Query", props(json!([]), json!({})),)));
    assert!(!validator.is_valid(&component(
        "Query",
        props(
            json!(["data", "todo"]),
            json!({"todoId": {"$ref": ["parameters", "todoId"]}}),
        ),
    )));
    assert!(validator.is_valid(&component(
        "Text",
        json!({"value": {"$context": ["todo", "title"]}}),
    )));
}

#[test]
fn validates_context_bound_edit_form_props() {
    let validator = component_validator();
    assert!(validator.is_valid(&component(
        "TextInput",
        json!({
            "name": "value",
            "label": "Title",
            "defaultValue": {"$context": ["todo", "title"]}
        }),
    )));
    assert!(validator.is_valid(&component(
        "HiddenInput",
        json!({"name": "task_uuid", "value": {"$context": ["todo", "uuid"]}}),
    )));
    assert!(validator.is_valid(&component(
        "Form",
        json!({
            "ariaLabel": "Edit todo",
            "endpoint": "/api/forms",
            "onSuccess": {
                "type": "navigate",
                "to": {
                    "route": "todoDetails",
                    "params": {"todoId": {"$context": ["todo", "uuid"]}}
                }
            }
        }),
    )));
    assert!(!validator.is_valid(&component(
        "TextInput",
        json!({
            "name": "value",
            "label": "Title",
            "defaultValue": {"$ref": ["todo", "title"]}
        }),
    )));
}

#[test]
fn validates_for_each_props() {
    let validator = component_validator();
    assert!(validator.is_valid(&component(
        "ForEach",
        json!({
            "items": {"$context": ["todos"]},
            "as": "todo",
            "indexAs": "todoIndex",
            "itemKey": ["uuid"]
        }),
    )));
    assert!(validator.is_valid(&component(
        "ForEach",
        json!({"items": ["one", "two"], "as": "item"}),
    )));
    assert!(!validator.is_valid(&component(
        "ForEach",
        json!({"items": {"$ref": ["todos"]}, "as": "todo"}),
    )));
    assert!(!validator.is_valid(&component(
        "ForEach",
        json!({"items": [], "as": "todo", "itemKey": []}),
    )));
    assert!(!validator.is_valid(&component(
        "ForEach",
        json!({"items": [], "as": "todo", "trackBy": ["uuid"]}),
    )));
}

#[test]
fn declares_row_context_only_for_data_table_row_actions() {
    let schema = parse_schema(COMPONENT_SCHEMA_SOURCE);
    let data_table_context =
        &schema["$defs"]["dataTableProps"]["properties"]["rowAction"]["x-datapath-action-context"];
    assert_eq!(data_table_context["properties"]["row"]["type"], "object");
    assert_eq!(
        data_table_context["properties"]["row"]["additionalProperties"],
        true
    );
    assert_eq!(
        data_table_context["properties"]["rowIndex"]["type"],
        "integer"
    );

    let navigation_context = &schema["$defs"]["navigationItemProps"]["properties"]["action"]
        ["x-datapath-action-context"];
    assert!(navigation_context["properties"].get("row").is_none());
}

#[test]
fn ui_schema_uses_the_registered_component_contract() {
    let validator = ui_validator();
    let valid = json!({
        "root": "main",
        "elements": {
            "main": {"type": "Main", "props": {}, "children": ["table"]},
            "table": {
                "type": "DataTable",
                "props": {
                    "source": "graphql",
                    "queryId": "tasks",
                    "endpoint": "/graphql",
                    "resultPath": ["data", "tasks"],
                    "columns": [{"field": "title", "label": "Title"}]
                },
                "children": []
            }
        }
    });
    assert!(validator.is_valid(&valid));

    let invalid = json!({
        "root": "main",
        "elements": {
            "main": {"type": "Main", "props": {"title": "Not supported"}, "children": []}
        }
    });
    assert!(!validator.is_valid(&invalid));
}
