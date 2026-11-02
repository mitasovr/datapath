use jsonschema::Validator;
use serde_json::{json, Value};

const ACTION_SCHEMA_SOURCE: &str = include_str!("../../../contracts/schemas/action.schema.json");

fn action_validator() -> Validator {
    let schema: Value =
        serde_json::from_str(ACTION_SCHEMA_SOURCE).expect("valid action schema JSON");
    jsonschema::validator_for(&schema).expect("valid action JSON Schema")
}

fn assert_valid(value: Value) {
    let validator = action_validator();
    assert!(
        validator.is_valid(&value),
        "expected declaration to be valid: {value}"
    );
}

fn assert_invalid(value: Value) {
    let validator = action_validator();
    assert!(
        !validator.is_valid(&value),
        "expected declaration to be invalid: {value}"
    );
}

#[test]
fn accepts_navigate_with_literal_and_reference_values() {
    assert_valid(json!({
        "type": "navigate",
        "to": {
            "route": "details",
            "params": {
                "todoId": {"$context": ["row", "uuid"]}
            },
            "search": {
                "page": 2,
                "filters": ["open", {"owner": {"$context": ["row", "owner_uuid"]}}]
            },
            "history": "replace"
        }
    }));
}

#[test]
fn accepts_resource_navigation_and_rejects_legacy_dependency_mounts() {
    let validator = action_validator();
    let external = json!({
        "type": "navigate",
        "to": {
            "resource": "todos",
            "route": "todoDetails",
            "params": {"todoId": {"$context": ["row", "uuid"]}}
        }
    });
    assert!(validator.is_valid(&external));

    let legacy_dependency = json!({
        "type": "navigate",
        "to": {
            "dependency": "todos",
            "route": "todoDetails",
            "mount": "primaryTodos"
        }
    });
    assert!(!validator.is_valid(&legacy_dependency));
}

#[test]
fn accepts_all_json_literal_value_shapes() {
    assert_valid(json!({
        "type": "navigate",
        "to": {
            "route": "search",
            "search": {
                "empty": null,
                "enabled": true,
                "score": 1.5,
                "query": "milk",
                "tags": ["open", "urgent"],
                "options": {"sort": "created_at", "descending": false}
            }
        }
    }));
}

#[test]
fn rejects_malformed_references() {
    for reference in [
        json!({"$context": []}),
        json!({"$context": ["row", 1]}),
        json!({"$context": ["row", ""]}),
        json!({"$context": ["row", "uuid"], "fallback": null}),
    ] {
        assert_invalid(json!({
            "type": "navigate",
            "to": {
                "route": "details",
                "params": {"todoId": reference}
            }
        }));
    }
}

#[test]
fn rejects_unknown_expression_operators() {
    for expression in [
        json!({"$eval": "row.uuid"}),
        json!({"$ref": ["row", "uuid"]}),
    ] {
        assert_invalid(json!({
            "type": "navigate",
            "to": {
                "route": "details",
                "params": {
                    "todoId": expression
                }
            }
        }));
    }
}

#[test]
fn rejects_unknown_actions_and_incomplete_route_targets() {
    assert_invalid(json!({"type": "reload"}));
    assert_invalid(json!({"type": "navigate"}));
    assert_invalid(json!({"type": "navigate", "to": {"route": ""}}));
    assert_invalid(json!({
        "type": "navigate",
        "to": {"route": "details"},
        "unexpected": true
    }));
    assert_invalid(json!({
        "type": "navigate",
        "to": {"route": "details", "history": "reload"}
    }));
}
