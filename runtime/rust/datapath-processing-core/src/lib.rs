use calamine::{
    open_workbook_auto_from_rs, open_workbook_from_rs, Data, Reader, SheetType, SheetVisible, Xlsx,
};
use datapath_extract::{extract_native_pdf, LayoutDocument};
use serde::Serialize;
use serde_json::{json, Value};
use std::io::{Cursor, Read, Seek};
use thiserror::Error;
use uuid::Uuid;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Delimiter {
    Comma,
    Tab,
}

impl Delimiter {
    fn byte(self) -> u8 {
        match self {
            Self::Comma => b',',
            Self::Tab => b'\t',
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ExtractedTable {
    pub name: Option<String>,
    pub columns: Vec<String>,
    pub rows: Vec<Vec<Value>>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct WorkbookSheet {
    pub name: String,
    pub kind: &'static str,
    pub visibility: &'static str,
    pub origin: Option<(u32, u32)>,
    pub rows: Vec<Vec<Value>>,
    pub formulas: Vec<WorkbookFormula>,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
pub struct WorkbookFormula {
    pub row: u32,
    pub column: u32,
    pub text: String,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct FieldEvent {
    pub table_uuid: Uuid,
    pub row_uuid: Uuid,
    pub field: String,
    pub value: String,
}

impl FieldEvent {
    pub fn new(
        table_uuid: Uuid,
        row_uuid: Uuid,
        field: impl Into<String>,
        value: impl Into<String>,
    ) -> Self {
        Self {
            table_uuid,
            row_uuid,
            field: field.into(),
            value: value.into(),
        }
    }
}

#[derive(Debug, Error)]
#[error("{message}")]
pub struct ExtractionError {
    code: &'static str,
    message: String,
}

impl ExtractionError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            code: "extraction_failed",
            message: message.into(),
        }
    }

    fn coded(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
        }
    }

    pub fn code(&self) -> &'static str {
        self.code
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct FileDescriptor<'a> {
    pub name: &'a str,
    pub media_type: &'a str,
}

#[derive(Clone, Debug, PartialEq)]
pub enum ParsedFile {
    Spreadsheet(Vec<ExtractedTable>),
    Workbook(Vec<WorkbookSheet>),
    Pdf(LayoutDocument),
}

/// Resolve delimited uploads consistently for file parsing.
pub fn delimited_extension(
    descriptor: FileDescriptor<'_>,
) -> Result<Option<&'static str>, ExtractionError> {
    let name = descriptor.name.to_ascii_lowercase();
    let suffix = name.rsplit_once('.').map(|(_, suffix)| suffix);
    let media = descriptor.media_type.split(';').next().unwrap_or("").trim();
    let mime = if media.eq_ignore_ascii_case("text/csv") {
        Some("csv")
    } else if media.eq_ignore_ascii_case("text/tab-separated-values") {
        Some("tsv")
    } else {
        None
    };
    let extension = match suffix {
        Some("csv") => Some("csv"),
        Some("tsv") => Some("tsv"),
        _ => None,
    };
    if mime.is_some() && suffix.is_some() && extension != mime
        || extension.is_some()
            && mime.is_none()
            && !["", "application/octet-stream", "text/plain"]
                .iter()
                .any(|generic| media.eq_ignore_ascii_case(generic))
    {
        return Err(ExtractionError::coded(
            "file_type_conflict",
            "Delimited file extension and media type disagree",
        ));
    }
    Ok(extension.or(mime))
}

pub fn extract_file(
    input: &[u8],
    descriptor: FileDescriptor<'_>,
    max_bytes: usize,
) -> Result<ParsedFile, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::coded(
            "input_too_large",
            "Input exceeds the size limit",
        ));
    }
    if let Some(extension) = delimited_extension(descriptor)? {
        let delimiter = if extension == "csv" {
            Delimiter::Comma
        } else {
            Delimiter::Tab
        };
        return extract_delimited(input, delimiter, max_bytes).map(ParsedFile::Spreadsheet);
    }
    let lower_name = descriptor.name.to_ascii_lowercase();
    let media_type = descriptor
        .media_type
        .split(';')
        .next()
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    let excel_mime = matches!(
        media_type.as_str(),
        "application/vnd.ms-excel"
            | "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    );
    let excel_extension = lower_name.ends_with(".xls") || lower_name.ends_with(".xlsx");
    let pdf_mime = media_type == "application/pdf";
    let pdf_extension = lower_name.ends_with(".pdf");
    if (excel_extension && pdf_mime) || (pdf_extension && excel_mime) {
        return Err(ExtractionError::coded(
            "file_type_conflict",
            "File extension and media type disagree",
        ));
    }
    if excel_extension || excel_mime {
        return extract_workbook(input, max_bytes).map(ParsedFile::Workbook);
    }
    if pdf_extension || pdf_mime {
        return extract_native_pdf(input, Some(descriptor.name))
            .map(ParsedFile::Pdf)
            .map_err(|error| {
                let code = match error.code() {
                    "PDF_INVALID" => "pdf_invalid",
                    "PDF_TOO_LARGE" => "input_too_large",
                    _ => "pdf_unsupported",
                };
                ExtractionError::coded(code, error.to_string())
            });
    }
    Err(ExtractionError::coded(
        "unsupported_input",
        format!("No parser is available for file: {}", descriptor.name),
    ))
}

pub fn extract_delimited(
    input: &[u8],
    delimiter: Delimiter,
    max_bytes: usize,
) -> Result<Vec<ExtractedTable>, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::new(
            "Delimited input exceeds the size limit",
        ));
    }
    let text = std::str::from_utf8(input)
        .map_err(|_| ExtractionError::new("Delimited input must be valid UTF-8"))?;
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    if text.is_empty() {
        return Ok(Vec::new());
    }
    if text.bytes().filter(|byte| *byte == b'"').count() % 2 != 0 {
        return Err(ExtractionError::new(
            "Delimited input contains an unterminated quoted field",
        ));
    }

    let mut reader = csv::ReaderBuilder::new()
        .delimiter(delimiter.byte())
        .has_headers(false)
        .flexible(true)
        .from_reader(text.as_bytes());
    let mut records = Vec::new();
    for record in reader.records() {
        let record = record.map_err(|error| ExtractionError::new(error.to_string()))?;
        records.push(
            record
                .iter()
                .map(|value| Value::String(value.to_owned()))
                .collect::<Vec<_>>(),
        );
    }
    if records.len() < 2 {
        return Ok(Vec::new());
    }

    let width = records.iter().map(Vec::len).max().unwrap_or(0);
    let mut columns = records
        .remove(0)
        .into_iter()
        .map(value_label)
        .collect::<Vec<_>>();
    for index in columns.len()..width {
        columns.push(format!("column_{}", index + 1));
    }
    for row in &mut records {
        row.resize(width, Value::String(String::new()));
    }
    Ok(vec![ExtractedTable {
        name: None,
        columns,
        rows: records,
    }])
}

pub fn extract_xlsx(input: &[u8], max_bytes: usize) -> Result<Vec<WorkbookSheet>, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::new(
            "Workbook input exceeds the size limit",
        ));
    }
    let mut workbook: Xlsx<_> = open_workbook_from_rs(Cursor::new(input))
        .map_err(|error| ExtractionError::new(format!("Invalid XLSX workbook: {error}")))?;
    extracted_sheets(&mut workbook)
}

pub fn extract_workbook(
    input: &[u8],
    max_bytes: usize,
) -> Result<Vec<WorkbookSheet>, ExtractionError> {
    if input.len() > max_bytes {
        return Err(ExtractionError::new(
            "Workbook input exceeds the size limit",
        ));
    }
    let mut workbook = open_workbook_auto_from_rs(Cursor::new(input))
        .map_err(|error| ExtractionError::new(format!("Invalid workbook: {error}")))?;
    extracted_sheets(&mut workbook)
}

fn extracted_sheets<RS, R>(workbook: &mut R) -> Result<Vec<WorkbookSheet>, ExtractionError>
where
    RS: Read + Seek,
    R: Reader<RS>,
    R::Error: std::fmt::Display,
{
    workbook
        .sheets_metadata()
        .to_vec()
        .into_iter()
        .map(|sheet| {
            let kind = match sheet.typ {
                SheetType::WorkSheet => "worksheet",
                SheetType::DialogSheet => "dialog",
                SheetType::MacroSheet => "macro",
                SheetType::ChartSheet => "chart",
                SheetType::Vba => "vba",
            };
            let visibility = match sheet.visible {
                SheetVisible::Visible => "visible",
                SheetVisible::Hidden => "hidden",
                SheetVisible::VeryHidden => "veryHidden",
            };
            let mut result = WorkbookSheet {
                name: sheet.name,
                kind,
                visibility,
                origin: None,
                rows: Vec::new(),
                formulas: Vec::new(),
            };
            if matches!(sheet.typ, SheetType::ChartSheet | SheetType::Vba) {
                return Ok(result);
            }
            let range = workbook.worksheet_range(&result.name).map_err(|error| {
                ExtractionError::new(format!("Reading sheet {:?}: {error}", result.name))
            })?;
            result.origin = range.start();
            result.rows = range
                .rows()
                .map(|row| row.iter().map(workbook_cell_value).collect())
                .collect();
            let formulas = workbook.worksheet_formula(&result.name).map_err(|error| {
                ExtractionError::new(format!("Reading formulas in {:?}: {error}", result.name))
            })?;
            if let Some((first_row, first_column)) = formulas.start() {
                result.formulas = formulas
                    .used_cells()
                    .map(|(row, column, text)| WorkbookFormula {
                        row: first_row + row as u32,
                        column: first_column + column as u32,
                        text: text.clone(),
                    })
                    .collect();
            }
            Ok(result)
        })
        .collect()
}

fn workbook_cell_value(cell: &Data) -> Value {
    match cell {
        Data::DateTime(value) => json!({
            "type": if value.is_duration() { "duration" } else { "dateTime" },
            "serial": value.as_f64(),
            "components": value.to_ymd_hms_milli(),
        }),
        Data::DateTimeIso(value) => json!({"type": "dateTimeIso", "value": value}),
        Data::DurationIso(value) => json!({"type": "durationIso", "value": value}),
        Data::Error(error) => json!({"type": "error", "value": error.to_string()}),
        Data::Empty => Value::Null,
        Data::Int(value) => Value::from(*value),
        Data::Float(value) if !value.is_finite() => {
            json!({"type": "float", "value": value.to_string()})
        }
        Data::Float(value) => Value::from(*value),
        Data::String(value) => Value::from(value.clone()),
        Data::Bool(value) => Value::from(*value),
    }
}

fn value_label(value: Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::String(value) => value,
        value => value.to_string(),
    }
}

pub fn normalize_table(
    table: &ExtractedTable,
    row_ids: &[Uuid],
) -> Result<Vec<FieldEvent>, ExtractionError> {
    if table.rows.len() != row_ids.len() {
        return Err(ExtractionError::new(
            "Every extracted row must have exactly one UUID",
        ));
    }
    let Some(table_uuid) = row_ids.first().copied() else {
        return Ok(Vec::new());
    };
    let mut events = Vec::with_capacity(table.rows.len() * table.columns.len());
    for (row, row_uuid) in table.rows.iter().zip(row_ids.iter().copied()) {
        if row.len() != table.columns.len() {
            return Err(ExtractionError::new(
                "Every extracted row must match the column count",
            ));
        }
        for (field, value) in table.columns.iter().zip(row) {
            events.push(FieldEvent::new(
                table_uuid,
                row_uuid,
                field,
                value_label(value.clone()),
            ));
        }
    }
    Ok(events)
}
