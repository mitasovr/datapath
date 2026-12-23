//! Private ABI for adapter.cpp. Plan lives through bind, Scan through execution.
//! Borrowed text is valid until the owner is mutated or destroyed.
use super::*;
use std::ffi::{c_char, CString};
use std::panic::{catch_unwind, AssertUnwindSafe};

#[repr(C)]
pub struct Text {
    ptr: *const u8,
    len: usize,
}

impl Text {
    fn new(text: &str) -> Self {
        Self {
            ptr: text.as_ptr(),
            len: text.len(),
        }
    }
    unsafe fn read(&self) -> Result<&str> {
        if self.len == 0 {
            return Ok("");
        }
        Ok(std::str::from_utf8(std::slice::from_raw_parts(
            self.ptr, self.len,
        ))?)
    }
}

#[repr(C)]
pub struct Predicate {
    column: usize,
    value: Text,
}

// All fallible entry points return a caller-owned error string or null.
fn guard(f: impl FnOnce() -> Result<()>) -> *mut c_char {
    let msg = match catch_unwind(AssertUnwindSafe(f)) {
        Ok(Ok(())) => return std::ptr::null_mut(),
        Ok(Err(err)) => format!("{err:#}"),
        Err(_) => "REST execution failed".to_owned(),
    };
    CString::new(msg.replace('\0', "?")).unwrap().into_raw()
}

#[no_mangle]
pub unsafe extern "C" fn rest_error_free(msg: *mut c_char) {
    drop(CString::from_raw(msg));
}

#[no_mangle]
pub unsafe extern "C" fn rest_bind(
    name: Text,
    out: *mut *mut Plan,
    count: *mut usize,
) -> *mut c_char {
    guard(|| {
        let plan = Plan::load(name.read()?)?;
        *count = plan.table.columns.len();
        *out = Box::into_raw(Box::new(plan));
        Ok(())
    })
}

#[no_mangle]
pub unsafe extern "C" fn rest_column(
    plan: &Plan,
    index: usize,
    name: *mut Text,
    kind: *mut Text,
) -> *mut c_char {
    guard(|| {
        let (key, col) = plan
            .table
            .columns
            .get_index(index)
            .context("invalid column")?;
        *name = Text::new(key);
        *kind = Text::new(match col.kind() {
            Kind::Bigint => "BIGINT",
            Kind::Varchar => "VARCHAR",
            Kind::Double => "DOUBLE",
            Kind::Boolean => "BOOLEAN",
        });
        Ok(())
    })
}

#[no_mangle]
pub unsafe extern "C" fn rest_start(
    plan: &Plan,
    filters: *const Predicate,
    count: usize,
    out: *mut *mut Scan,
) -> *mut c_char {
    guard(|| {
        let mut predicates = Vec::new();
        for i in 0..count {
            let item = &*filters.add(i);
            predicates.push((item.column, item.value.read()?.to_owned()));
        }
        *out = Box::into_raw(Box::new(Scan::new(plan, &predicates)?));
        Ok(())
    })
}

#[no_mangle]
pub unsafe extern "C" fn rest_next(
    scan: &mut Scan,
    capacity: usize,
    size: *mut usize,
) -> *mut c_char {
    guard(|| {
        *size = scan.next(capacity)?;
        Ok(())
    })
}

#[no_mangle]
pub extern "C" fn rest_cell(scan: &Scan, index: usize) -> Text {
    scan.cells
        .get(index)
        .and_then(Option::as_deref)
        .map(Text::new)
        .unwrap_or(Text {
            ptr: std::ptr::null(),
            len: 0,
        })
}

#[no_mangle]
pub unsafe extern "C" fn rest_plan_free(plan: *mut Plan) {
    if !plan.is_null() {
        drop(Box::from_raw(plan));
    }
}

#[no_mangle]
pub unsafe extern "C" fn rest_scan_free(scan: *mut Scan) {
    drop(Box::from_raw(scan));
}
