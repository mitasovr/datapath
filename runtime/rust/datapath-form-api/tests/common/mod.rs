use std::{
    fs,
    path::{Path, PathBuf},
};

use rusqlite::Connection;

pub fn provision_database(root: &Path, resource: &str, file: &str, sql: &str) -> Connection {
    let directory = root.join(resource);
    fs::create_dir_all(&directory).unwrap();
    let db = Connection::open(directory.join(file)).unwrap();
    db.execute_batch(sql).unwrap();
    db
}

pub fn create_view(db: &Connection, name: &str, query: &str) {
    db.execute_batch(&format!("CREATE VIEW {name} AS {query}"))
        .unwrap();
}

pub fn banking_model(name: &str) -> String {
    let models = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../../examples/ui-vega/.datapath/resources/banking/dbt/models");
    let template = fs::read_to_string(models.join(format!("{name}.sql"))).unwrap();
    let mut fragments = template.split("{{");
    let mut query = fragments.next().unwrap().to_owned();
    for fragment in fragments {
        let (template, sql) = fragment.split_once("}}").unwrap();
        let expression = template.trim();
        // Fixtures use the same SQLite relation names as dbt.
        let parts = expression.split('\'').collect::<Vec<_>>();
        let relation = match parts.as_slice() {
            ["ref(", relation, ")"] => relation,
            ["source(", _, ", ", relation, ")"] => relation,
            _ if expression.starts_with("config(") => &"",
            _ => panic!("Unsupported dbt expression: {expression}"),
        };
        query.push_str(relation);
        query.push_str(sql);
    }
    query
}
