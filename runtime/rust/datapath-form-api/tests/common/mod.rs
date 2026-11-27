use std::{fs, path::Path};

use rusqlite::Connection;

pub fn provision_database(root: &Path, resource: &str, file: &str, sql: &str) -> Connection {
    let directory = root.join(resource);
    fs::create_dir_all(&directory).unwrap();
    let db = Connection::open(directory.join(file)).unwrap();
    db.execute_batch(sql).unwrap();
    db
}
