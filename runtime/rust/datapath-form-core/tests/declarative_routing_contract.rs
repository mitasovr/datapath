use jsonschema::Validator;
use serde_json::{json, Value};

const ROUTING_SCHEMA_SOURCE: &str = include_str!("../../../contracts/schemas/routing.schema.json");

fn routing_validator() -> Validator {
    let schema: Value =
        serde_json::from_str(ROUTING_SCHEMA_SOURCE).expect("valid routing schema JSON");
    jsonschema::validator_for(&schema).expect("valid routing JSON Schema")
}

#[test]
fn accepts_nested_index_and_dynamic_routes() {
    let routes = json!({
        "version": 1,
        "root": {
            "id": "root",
            "interface": "layout",
            "children": [
                {"id": "index", "index": true, "interface": "list"},
                {
                    "id": "details",
                    "path": ":todoId",
                    "interface": "details",
                    "children": [
                        {"id": "edit", "path": "edit", "interface": "edit"}
                    ]
                }
            ]
        }
    });

    assert!(routing_validator().is_valid(&routes));
}

#[test]
fn rejects_absolute_parent_and_malformed_dynamic_paths() {
    for route_path in ["/admin", "../admin", "./admin", ":", ":123", "task/"] {
        let routes = json!({
            "version": 1,
            "root": {"id": "root", "path": route_path, "interface": "main"}
        });
        assert!(
            !routing_validator().is_valid(&routes),
            "expected route path to be invalid: {route_path}"
        );
    }
}

#[test]
fn rejects_index_routes_with_paths_or_children() {
    for route in [
        json!({"id": "index", "index": true, "path": "home", "interface": "main"}),
        json!({"id": "index", "index": true, "children": [], "interface": "main"}),
    ] {
        let routes = json!({"version": 1, "root": route});
        assert!(!routing_validator().is_valid(&routes));
    }
}
