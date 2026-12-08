use jsonschema::error::ValidationErrorKind;
use lopdf::{content::Content, Dictionary, Document, Encoding, Object, ObjectId};
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::fmt::{self, Write as _};

const EXTRACTION_FORMAT_V0_SCHEMA: &str =
    include_str!("../schemas/extraction-format-v0.schema.json");

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExtractionFormat {
    pub version: u32,
    pub id: String,
    #[serde(rename = "formatVersion")]
    pub format_version: String,
    pub input: FormatInput,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub r#match: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub layout: Option<Value>,
    pub records: Value,
    pub output: FormatOutput,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub validate: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub accept: Option<Value>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FormatInput {
    pub accepts: Vec<InputKind>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub providers: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fusion: Option<Value>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum InputKind {
    #[serde(rename = "pdf")]
    Pdf,
    #[serde(rename = "image")]
    Image,
    #[serde(rename = "html")]
    Html,
    #[serde(rename = "xlsx")]
    Xlsx,
    #[serde(rename = "csv")]
    Csv,
    #[serde(rename = "table-ir")]
    TableIr,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FormatOutput {
    pub mode: OutputMode,
    pub schema: OutputSchema,
    #[serde(rename = "includeEvidence", skip_serializing_if = "Option::is_none")]
    pub include_evidence: Option<bool>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum OutputMode {
    #[serde(rename = "records")]
    Records,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum OutputSchema {
    File { file: String },
    Inline { inline: Value },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FormatDiagnostic {
    pub code: String,
    pub path: String,
    pub message: String,
}

pub fn parse_format_yaml(source: &str) -> Result<ExtractionFormat, Vec<FormatDiagnostic>> {
    let value = serde_yaml::from_str::<Value>(source).map_err(|error| {
        vec![FormatDiagnostic {
            code: "FORMAT_PARSE_INVALID".into(),
            path: "/".into(),
            message: error.to_string(),
        }]
    })?;
    validate_and_deserialize(value)
}

pub fn parse_format_json(source: &str) -> Result<ExtractionFormat, Vec<FormatDiagnostic>> {
    let value = serde_json::from_str::<Value>(source).map_err(|error| {
        vec![FormatDiagnostic {
            code: "FORMAT_PARSE_INVALID".into(),
            path: "/".into(),
            message: error.to_string(),
        }]
    })?;
    validate_and_deserialize(value)
}

fn validate_and_deserialize(value: Value) -> Result<ExtractionFormat, Vec<FormatDiagnostic>> {
    let schema: Value = serde_json::from_str(EXTRACTION_FORMAT_V0_SCHEMA)
        .expect("embedded extraction format schema must be valid JSON");
    let validator =
        jsonschema::validator_for(&schema).expect("embedded extraction format schema must compile");
    let diagnostics = validator
        .iter_errors(&value)
        .map(|error| FormatDiagnostic {
            code: "FORMAT_SCHEMA_INVALID".into(),
            path: diagnostic_path(&error),
            message: error.to_string(),
        })
        .collect::<Vec<_>>();
    if !diagnostics.is_empty() {
        return Err(diagnostics);
    }
    serde_json::from_value(value).map_err(|error| {
        vec![FormatDiagnostic {
            code: "FORMAT_SCHEMA_INVALID".into(),
            path: "/".into(),
            message: error.to_string(),
        }]
    })
}

fn diagnostic_path(error: &jsonschema::ValidationError<'_>) -> String {
    let base = error.instance_path().as_str();
    match error.kind() {
        ValidationErrorKind::Required { property } => join_path(base, property.as_str()),
        ValidationErrorKind::AdditionalProperties { unexpected }
        | ValidationErrorKind::UnevaluatedProperties { unexpected } => {
            unexpected.first().map_or_else(
                || normalized_path(base),
                |property| join_path(base, Some(property)),
            )
        }
        _ => normalized_path(base),
    }
}

fn join_path(base: &str, property: Option<&str>) -> String {
    let base = base.trim_end_matches('/');
    match property {
        Some(property) if base.is_empty() => format!("/{property}"),
        Some(property) => format!("{base}/{property}"),
        None => normalized_path(base),
    }
}

fn normalized_path(path: &str) -> String {
    if path.is_empty() {
        "/".into()
    } else {
        path.into()
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TableInput {
    #[serde(rename = "physicalRows")]
    pub physical_rows: Vec<Vec<Value>>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct TableExtractionResult {
    pub status: String,
    pub records: Vec<Value>,
    pub quality: ExtractionQuality,
    pub evidence: HashMap<String, Value>,
    pub trace: ExtractionTrace,
    pub diagnostics: Vec<ExtractionDiagnostic>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub layout: Option<LayoutExtractionSummary>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct LayoutExtractionSummary {
    #[serde(rename = "physicalRowCount")]
    pub physical_row_count: usize,
    #[serde(rename = "observationIds")]
    pub observation_ids: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LayoutDocument {
    pub version: u32,
    pub source: Value,
    pub pages: Vec<LayoutPage>,
    pub observations: Vec<LayoutObservation>,
    #[serde(default)]
    pub tables: Vec<Value>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LayoutPage {
    pub number: u32,
    pub width: f64,
    pub height: f64,
    pub rotation: Option<u16>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LayoutObservation {
    pub id: String,
    pub source: String,
    pub provider: Value,
    pub kind: String,
    pub page: u32,
    pub bbox: [f64; 4],
    pub text: Option<String>,
    pub confidence: Option<f64>,
    #[serde(rename = "derivedFrom")]
    pub derived_from: Option<Vec<String>>,
    pub attributes: Option<Value>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PdfProviderError {
    code: &'static str,
    message: String,
}

impl PdfProviderError {
    pub fn code(&self) -> &'static str {
        self.code
    }
}

impl fmt::Display for PdfProviderError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{}: {}", self.code, self.message)
    }
}

impl std::error::Error for PdfProviderError {}

pub fn extract_native_pdf(
    bytes: &[u8],
    name: Option<&str>,
) -> Result<LayoutDocument, PdfProviderError> {
    const MAX_PDF_SIZE: usize = 64 * 1024 * 1024;
    if bytes.len() > MAX_PDF_SIZE {
        return Err(pdf_error("PDF_TOO_LARGE", "PDF exceeds 64 MiB."));
    }
    let document =
        Document::load_mem(bytes).map_err(|error| pdf_error("PDF_INVALID", error.to_string()))?;
    let mut pages = Vec::new();
    let mut observations = Vec::new();
    let mut page_contents = Vec::new();
    let mut remaining_content_bytes = MAX_PDF_SIZE;
    for (page_number, page_id) in document.get_pages() {
        let media_box = inherited_page_attribute(&document, page_id, b"MediaBox")?
            .ok_or_else(|| pdf_error("PDF_UNSUPPORTED", "Page has no MediaBox."))?;
        let media_box = media_box
            .as_array()
            .map_err(|error| pdf_error("PDF_UNSUPPORTED", error.to_string()))?;
        let [left, bottom, right, top] = media_box_numbers(media_box)?;
        let width = right - left;
        let height = top - bottom;
        if width <= 0.0 || height <= 0.0 {
            return Err(pdf_error("PDF_INVALID", "Page has an invalid MediaBox."));
        }
        let rotation = inherited_page_attribute(&document, page_id, b"Rotate")?
            .as_ref()
            .and_then(|value| value.as_i64().ok())
            .unwrap_or(0)
            .rem_euclid(360) as u16;
        pages.push(LayoutPage {
            number: page_number,
            width,
            height,
            rotation: Some(rotation),
        });
        let mut content_bytes = Vec::new();
        let mut streams = Vec::new();
        for stream_id in document.get_page_contents(page_id) {
            let stream = document
                .get_object(stream_id)
                .and_then(Object::as_stream)
                .map_err(|error| pdf_error("PDF_UNSUPPORTED", error.to_string()))?;
            let bytes = stream
                .decompressed_content_with_limit(remaining_content_bytes)
                .map_err(|error| match error {
                    lopdf::Error::Decompress(lopdf::DecompressError::MemoryLimitExceeded {
                        ..
                    }) => pdf_error("PDF_TOO_LARGE", "Decoded PDF page content exceeds 64 MiB."),
                    _ => pdf_error("PDF_UNSUPPORTED", error.to_string()),
                })?;
            remaining_content_bytes -= bytes.len();
            content_bytes.extend_from_slice(&bytes);
            content_bytes.push(b'\n');
            let mut hex = String::with_capacity(bytes.len() * 2);
            for byte in bytes {
                write!(&mut hex, "{byte:02x}").expect("writing to a string cannot fail");
            }
            streams.push(hex);
        }
        let content = Content::decode(&content_bytes)
            .map_err(|error| pdf_error("PDF_UNSUPPORTED", error.to_string()))?;
        page_contents.push(serde_json::json!({
            "page": page_number, "encoding": "hex", "streams": streams
        }));
        let fonts = document
            .get_page_fonts(page_id)
            .map_err(|error| pdf_error("PDF_UNSUPPORTED", error.to_string()))?
            .into_iter()
            .map(|(name, font)| pdf_font_encoding(font, &document).map(|encoding| (name, encoding)))
            .collect::<Result<std::collections::BTreeMap<_, _>, _>>()
            .map_err(|error| pdf_error("PDF_UNSUPPORTED", error.to_string()))?;
        observations.extend(extract_page_tokens(
            page_number,
            width,
            height,
            &content.operations,
            &fonts,
        ));
    }
    let mut source = serde_json::Map::from_iter([
        ("kind".into(), Value::String("pdf".into())),
        ("pageContents".into(), Value::Array(page_contents)),
        (
            "sha256".into(),
            Value::String(format!("{:x}", Sha256::digest(bytes))),
        ),
    ]);
    if let Some(name) = name {
        source.insert("name".into(), Value::String(name.into()));
    }
    Ok(LayoutDocument {
        version: 0,
        source: Value::Object(source),
        pages,
        observations,
        tables: Vec::new(),
    })
}

fn pdf_error(code: &'static str, message: impl Into<String>) -> PdfProviderError {
    PdfProviderError {
        code,
        message: message.into(),
    }
}

fn inherited_page_attribute(
    document: &Document,
    page_id: ObjectId,
    key: &[u8],
) -> Result<Option<Object>, PdfProviderError> {
    let mut current = page_id;
    let mut visited = HashSet::new();
    loop {
        if !visited.insert(current) {
            return Err(pdf_error("PDF_INVALID", "Page tree contains a cycle."));
        }
        let node = document
            .get_dictionary(current)
            .map_err(|error| pdf_error("PDF_INVALID", error.to_string()))?;
        if let Ok(value) = node.get(key) {
            let (_, resolved) = document
                .dereference(value)
                .map_err(|error| pdf_error("PDF_INVALID", error.to_string()))?;
            if !matches!(resolved, Object::Null) {
                return Ok(Some(resolved.clone()));
            }
        }
        match node.get(b"Parent") {
            Ok(parent) if !matches!(parent, Object::Null) => {
                current = parent
                    .as_reference()
                    .map_err(|error| pdf_error("PDF_INVALID", error.to_string()))?;
            }
            _ => return Ok(None),
        }
    }
}

fn media_box_numbers(values: &[Object]) -> Result<[f64; 4], PdfProviderError> {
    if values.len() != 4 {
        return Err(pdf_error(
            "PDF_INVALID",
            "MediaBox must contain four numbers.",
        ));
    }
    let mut numbers = [0.0; 4];
    for (index, value) in values.iter().enumerate() {
        numbers[index] = value
            .as_float()
            .map(f64::from)
            .map_err(|error| pdf_error("PDF_INVALID", error.to_string()))?;
    }
    Ok(numbers)
}

#[derive(Clone, Copy)]
struct PdfMatrix([f64; 6]);

impl PdfMatrix {
    const IDENTITY: Self = Self([1.0, 0.0, 0.0, 1.0, 0.0, 0.0]);

    fn from_operands(values: &[Object]) -> Option<Self> {
        let mut matrix = [0.0; 6];
        for (number, value) in matrix.iter_mut().zip(values.get(..6)?) {
            *number = object_number(value)?;
        }
        Some(Self(matrix))
    }

    fn point(self, x: f64, y: f64) -> (f64, f64) {
        let [a, b, c, d, e, f] = self.0;
        (a * x + c * y + e, b * x + d * y + f)
    }

    fn compose(self, other: Self) -> Self {
        let [a, b, c, d, e, f] = other.0;
        let (x, y) = self.point(e, f);
        let [aa, bb, cc, dd, _, _] = self.0;
        Self([
            aa * a + cc * b,
            bb * a + dd * b,
            aa * c + cc * d,
            bb * c + dd * d,
            x,
            y,
        ])
    }

    fn translated(self, x: f64, y: f64) -> Self {
        self.compose(Self([1.0, 0.0, 0.0, 1.0, x, y]))
    }
}

fn extract_page_tokens(
    page: u32,
    width: f64,
    height: f64,
    operations: &[lopdf::content::Operation],
    fonts: &std::collections::BTreeMap<Vec<u8>, lopdf::Encoding<'_>>,
) -> Vec<LayoutObservation> {
    let page_geometry = PageGeometry {
        number: page,
        width,
        height,
    };
    let mut tokens = Vec::new();
    let mut x = 0.0;
    let mut graphics = PdfMatrix::IDENTITY;
    let mut line = PdfMatrix::IDENTITY;
    let mut stack = Vec::new();
    let mut font_size = 12.0;
    let mut leading = 0.0;
    let mut encoding = None;
    for operation in operations {
        match operation.operator.as_str() {
            "q" => stack.push((graphics, font_size, leading, encoding)),
            "Q" => {
                if let Some(saved) = stack.pop() {
                    (graphics, font_size, leading, encoding) = saved;
                }
            }
            "cm" => {
                if let Some(matrix) = PdfMatrix::from_operands(&operation.operands) {
                    graphics = graphics.compose(matrix);
                }
            }
            "BT" => {
                line = PdfMatrix::IDENTITY;
                x = 0.0;
            }
            "Tf" => {
                encoding = operation
                    .operands
                    .first()
                    .and_then(|value| value.as_name().ok())
                    .and_then(|name| fonts.get(name));
                font_size = operation
                    .operands
                    .get(1)
                    .and_then(object_number)
                    .unwrap_or(12.0);
            }
            "Tm" => {
                if let Some(matrix) = PdfMatrix::from_operands(&operation.operands) {
                    line = matrix;
                    x = 0.0;
                }
            }
            "Td" | "TD" if operation.operands.len() >= 2 => {
                let tx = object_number(&operation.operands[0]).unwrap_or(0.0);
                let ty = object_number(&operation.operands[1]).unwrap_or(0.0);
                line = line.translated(tx, ty);
                x = 0.0;
                if operation.operator == "TD" {
                    leading = -ty;
                }
            }
            "TL" => {
                leading = operation
                    .operands
                    .first()
                    .and_then(object_number)
                    .unwrap_or(leading);
            }
            "T*" => {
                line = line.translated(0.0, -leading);
                x = 0.0;
            }
            "Tj" | "'" | "\"" => {
                if operation.operator != "Tj" {
                    line = line.translated(0.0, -leading);
                    x = 0.0;
                }
                if let Some(text) = operation
                    .operands
                    .last()
                    .and_then(|value| decode_pdf_string(value, encoding))
                {
                    push_pdf_token(
                        &mut tokens,
                        &page_geometry,
                        graphics.compose(line).translated(x, 0.0),
                        font_size,
                        &text,
                    );
                    x += approximate_text_width(&text, font_size);
                }
            }
            "TJ" => {
                if let Some(items) = operation
                    .operands
                    .first()
                    .and_then(|value| value.as_array().ok())
                {
                    let start = x;
                    let mut text = String::new();
                    let mut has_text = false;
                    for item in items {
                        if let Some(fragment) = decode_pdf_string(item, encoding) {
                            x += approximate_text_width(&fragment, font_size);
                            text.push_str(&fragment);
                            has_text = true;
                        } else if let Some(adjustment) = object_number(item) {
                            x -= adjustment / 1000.0 * font_size;
                        }
                    }
                    if has_text {
                        push_pdf_token(
                            &mut tokens,
                            &page_geometry,
                            graphics.compose(line).translated(start, 0.0),
                            font_size,
                            &text,
                        );
                    }
                }
            }
            _ => {}
        }
    }
    tokens
}

fn object_number(value: &Object) -> Option<f64> {
    value.as_float().ok().map(f64::from)
}

fn pdf_font_encoding<'a>(
    font: &'a Dictionary,
    document: &'a Document,
) -> lopdf::Result<Encoding<'a>> {
    const MAX_CMAP_SIZE: usize = 4 * 1024 * 1024;

    if let Ok(to_unicode) = font.get(b"ToUnicode") {
        // lopdf normally reads Encoding first. For text extraction, the explicit
        // ToUnicode map takes precedence over the font's drawing encoding.
        let mut unicode_font = Dictionary::new();
        unicode_font.set(b"Type", Object::Name(b"Font".to_vec()));
        unicode_font.set(b"ToUnicode", to_unicode.clone());
        if let Encoding::UnicodeMapEncoding(map) =
            unicode_font.get_font_encoding_with_limit(document, MAX_CMAP_SIZE)?
        {
            return Ok(Encoding::UnicodeMapEncoding(map));
        }
    }
    font.get_font_encoding_with_limit(document, MAX_CMAP_SIZE)
}

fn decode_pdf_string(value: &Object, encoding: Option<&lopdf::Encoding<'_>>) -> Option<String> {
    let bytes = value.as_str().ok()?;
    match encoding {
        Some(encoding) => Document::decode_text(encoding, bytes).ok(),
        None => Some(
            String::from_utf8(bytes.to_vec())
                .unwrap_or_else(|_| bytes.iter().map(|byte| char::from(*byte)).collect()),
        ),
    }
}

fn approximate_text_width(text: &str, font_size: f64) -> f64 {
    text.chars().count() as f64 * font_size * 0.5
}

struct PageGeometry {
    number: u32,
    width: f64,
    height: f64,
}

fn push_pdf_token(
    tokens: &mut Vec<LayoutObservation>,
    page: &PageGeometry,
    matrix: PdfMatrix,
    font_size: f64,
    text: &str,
) {
    let token_width = approximate_text_width(text, font_size);
    let normalize = |value: f64, extent: f64| (value / extent).clamp(0.0, 1.0);
    let corners = [
        matrix.point(0.0, 0.0),
        matrix.point(token_width, 0.0),
        matrix.point(0.0, font_size),
        matrix.point(token_width, font_size),
    ];
    let (mut left, mut right, mut top, mut bottom) = (
        f64::INFINITY,
        f64::NEG_INFINITY,
        f64::INFINITY,
        f64::NEG_INFINITY,
    );
    for (x, y) in corners {
        left = left.min(x);
        right = right.max(x);
        top = top.min(page.height - y);
        bottom = bottom.max(page.height - y);
    }
    tokens.push(LayoutObservation {
        id: format!("native-p{}-t{}", page.number, tokens.len() + 1),
        source: "native".into(),
        provider: serde_json::json!({"id": "lopdf", "version": "0.47.0"}),
        kind: "token".into(),
        page: page.number,
        bbox: [
            normalize(left, page.width),
            normalize(top, page.height),
            normalize(right, page.width),
            normalize(bottom, page.height),
        ],
        text: Some(text.into()),
        confidence: None,
        derived_from: None,
        attributes: None,
    });
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct ExtractionQuality {
    pub score: f64,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct FieldEvidence {
    #[serde(rename = "physicalRow")]
    pub physical_row: usize,
    pub column: String,
    pub raw: Value,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub capture: Option<String>,
    pub parser: String,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct ExtractionTrace {
    pub groups: Vec<GroupTrace>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct GroupTrace {
    #[serde(rename = "recordIndex")]
    pub record_index: usize,
    #[serde(rename = "physicalRows")]
    pub physical_rows: Vec<usize>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct ExtractionDiagnostic {
    pub code: String,
    pub severity: String,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub physical_row: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub field: Option<String>,
}

#[derive(Clone, Debug)]
pub struct CompiledFormat {
    format: ExtractionFormat,
    column_indices: HashMap<String, usize>,
}

#[derive(Clone, Debug)]
struct ClassifiedRow {
    row_index: usize,
    class: Option<String>,
    captures: HashMap<String, String>,
}

pub fn compile_format_yaml(source: &str) -> Result<CompiledFormat, Vec<FormatDiagnostic>> {
    let format = parse_format_yaml(source)?;
    compile_format(format)
}

pub fn compile_format(format: ExtractionFormat) -> Result<CompiledFormat, Vec<FormatDiagnostic>> {
    let columns = format
        .layout
        .as_ref()
        .and_then(|layout| layout.get("columns"))
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut diagnostics = Vec::new();
    let mut column_indices = HashMap::new();
    for (index, column) in columns.iter().enumerate() {
        let Some(id) = column.get("id").and_then(Value::as_str) else {
            continue;
        };
        let source_index = column
            .get("index")
            .and_then(Value::as_u64)
            .map_or(index, |value| value as usize);
        if column_indices.insert(id.to_owned(), source_index).is_some() {
            diagnostics.push(semantic_diagnostic(
                "FORMAT_DUPLICATE_COLUMN",
                format!("/layout/columns/{index}/id"),
                format!("Column {id} is declared more than once."),
            ));
        }
    }

    visit_semantics(
        &format.records,
        "/records",
        &column_indices,
        &mut diagnostics,
    );
    if diagnostics.is_empty() {
        Ok(CompiledFormat {
            format,
            column_indices,
        })
    } else {
        Err(diagnostics)
    }
}

fn semantic_diagnostic(code: &str, path: String, message: String) -> FormatDiagnostic {
    FormatDiagnostic {
        code: code.into(),
        path,
        message,
    }
}

fn visit_semantics(
    value: &Value,
    path: &str,
    columns: &HashMap<String, usize>,
    diagnostics: &mut Vec<FormatDiagnostic>,
) {
    match value {
        Value::Object(object) => {
            if let Some(column) = object.get("column").and_then(Value::as_str) {
                if !columns.contains_key(column) {
                    diagnostics.push(semantic_diagnostic(
                        "FORMAT_UNKNOWN_COLUMN",
                        format!("{path}/column"),
                        format!("Column {column} is not declared in layout.columns."),
                    ));
                }
            }
            if let Some(pattern) = object.get("regex").and_then(Value::as_str) {
                if compile_regex(pattern).is_err() {
                    diagnostics.push(semantic_diagnostic(
                        "FORMAT_INVALID_REGEX",
                        format!("{path}/regex"),
                        format!("Invalid regular expression: {pattern}"),
                    ));
                }
            }
            for (key, child) in object {
                visit_semantics(child, &format!("{path}/{key}"), columns, diagnostics);
            }
        }
        Value::Array(items) => {
            for (index, child) in items.iter().enumerate() {
                visit_semantics(child, &format!("{path}/{index}"), columns, diagnostics);
            }
        }
        _ => {}
    }
}

fn compile_regex(pattern: &str) -> Result<Regex, regex::Error> {
    Regex::new(&pattern.replace("(?<", "(?P<"))
}

impl CompiledFormat {
    pub fn extract(&self, input: &TableInput) -> TableExtractionResult {
        let records = self
            .format
            .records
            .as_object()
            .expect("validated records object");
        let group = records.get("group").and_then(Value::as_object);
        let ignore_when = group
            .and_then(|value| value.get("ignoreWhen"))
            .and_then(Value::as_array);
        let start_when = group.and_then(|value| value.get("startWhen"));
        let continue_while = group.and_then(|value| value.get("continueWhile"));
        let (groups, grouping_diagnostics) = group_rows(
            &input.physical_rows,
            ignore_when,
            start_when,
            continue_while,
            &self.column_indices,
        );
        let mut output_records = Vec::new();
        let mut evidence = HashMap::new();
        let mut diagnostics = grouping_diagnostics;
        let mut trace = Vec::new();

        for (record_index, physical_rows) in groups.into_iter().enumerate() {
            let (classified, classification_diagnostics) = classify_rows(
                &input.physical_rows,
                &physical_rows,
                records.get("classify"),
                &self.column_indices,
            );
            diagnostics.extend(classification_diagnostics);
            let (record, record_evidence, record_diagnostics) = extract_record(
                record_index,
                &input.physical_rows,
                &classified,
                records,
                &self.column_indices,
            );
            diagnostics.extend(record_diagnostics);
            evidence.extend(record_evidence);
            if let Some(record) = record {
                output_records.push(record);
            }
            trace.push(GroupTrace {
                record_index,
                physical_rows,
            });
        }

        apply_dataset_assertions(
            self.format.validate.as_ref(),
            output_records.len(),
            &mut diagnostics,
        );

        let rejected = diagnostics.iter().any(|item| item.severity == "error");
        if rejected {
            output_records.clear();
            evidence.clear();
        }
        TableExtractionResult {
            status: if rejected { "rejected" } else { "accepted" }.into(),
            records: output_records,
            quality: ExtractionQuality {
                score: if rejected { 0.0 } else { 1.0 },
            },
            evidence,
            trace: ExtractionTrace { groups: trace },
            diagnostics,
            layout: None,
        }
    }

    pub fn extract_validated(
        &self,
        input: &TableInput,
        output_schema: &Value,
    ) -> TableExtractionResult {
        validate_extraction_result(self.extract(input), output_schema)
    }

    pub fn extract_layout_validated(
        &self,
        document: &LayoutDocument,
        output_schema: &Value,
    ) -> TableExtractionResult {
        validate_extraction_result(self.extract_layout(document), output_schema)
    }

    pub fn format_id(&self) -> &str {
        &self.format.id
    }

    pub fn format_version(&self) -> &str {
        &self.format.format_version
    }
}

fn validate_extraction_result(
    mut result: TableExtractionResult,
    output_schema: &Value,
) -> TableExtractionResult {
    if result.status != "accepted" {
        return result;
    }
    let validator = match jsonschema::validator_for(output_schema) {
        Ok(validator) => validator,
        Err(error) => {
            result.status = "invalid_output".into();
            result.quality.score = 0.0;
            result.diagnostics.push(ExtractionDiagnostic {
                code: "OUTPUT_SCHEMA_INVALID".into(),
                severity: "error".into(),
                message: error.to_string(),
                physical_row: None,
                field: None,
            });
            return result;
        }
    };
    let records = Value::Array(result.records.clone());
    for error in validator.iter_errors(&records) {
        result.diagnostics.push(ExtractionDiagnostic {
            code: "OUTPUT_SCHEMA_INVALID".into(),
            severity: "error".into(),
            message: error.to_string(),
            physical_row: None,
            field: None,
        });
    }
    if !result.diagnostics.is_empty() {
        result.status = "invalid_output".into();
        result.quality.score = 0.0;
    }
    result
}

impl CompiledFormat {
    pub fn extract_layout(&self, document: &LayoutDocument) -> TableExtractionResult {
        let Some(layout) = self.format.layout.as_ref().and_then(Value::as_object) else {
            return layout_error("LAYOUT_NOT_CONFIGURED", "layout is required.");
        };
        let columns = layout
            .get("columns")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter(|column| column.get("header").is_some())
            .collect::<Vec<_>>();
        let Some(physical_rows) = layout.get("physicalRows").and_then(Value::as_object) else {
            return layout_error("LAYOUT_NOT_CONFIGURED", "layout.physicalRows is required.");
        };
        if columns.is_empty() {
            return layout_error("LAYOUT_NOT_CONFIGURED", "Column headers are required.");
        }
        let region = physical_rows
            .get("source")
            .and_then(Value::as_str)
            .and_then(|source| layout.get("regions").and_then(|value| value.get(source)));
        let pages = document
            .observations
            .iter()
            .map(|item| item.page)
            .collect::<BTreeSet<_>>();
        let mut table_rows = Vec::new();
        let mut observation_ids = Vec::new();
        let mut found_table = false;

        for page in pages {
            if region
                .and_then(|value| value.get("page"))
                .and_then(Value::as_u64)
                .is_some_and(|number| number != u64::from(page))
            {
                continue;
            }
            let page_observations = document
                .observations
                .iter()
                .filter(|item| item.page == page)
                .collect::<Vec<_>>();
            let headers = columns
                .iter()
                .filter_map(|column| {
                    let matcher = column.get("header")?.get("text")?;
                    page_observations
                        .iter()
                        .find(|item| observation_matches(item, matcher))
                        .copied()
                        .map(|observation| (*column, observation))
                })
                .collect::<Vec<_>>();
            if headers.is_empty() {
                continue;
            }
            if headers.len() != columns.len() {
                return layout_error(
                    "LAYOUT_HEADER_MISSING",
                    "One or more configured column headers were not found.",
                );
            }
            found_table = true;
            let header_bottom = headers
                .iter()
                .map(|(_, observation)| observation.bbox[3])
                .fold(0.0, f64::max);
            let top = region
                .and_then(|value| value.get("below"))
                .and_then(|matcher| resolve_boundary(&page_observations, matcher))
                .map_or(header_bottom, |item| item.bbox[3])
                .max(region_bound(region, "top", 0.0));
            let bottom = region
                .and_then(|value| value.get("above").or_else(|| value.get("until")))
                .and_then(|matcher| resolve_boundary(&page_observations, matcher))
                .map_or(1.0, |item| item.bbox[1])
                .min(region_bound(region, "bottom", 1.0));
            let left = region_bound(region, "left", 0.0);
            let right = region_bound(region, "right", 1.0);
            let mut body = page_observations
                .iter()
                .copied()
                .filter(|item| {
                    let center = (item.bbox[0] + item.bbox[2]) / 2.0;
                    item.bbox[1] >= top
                        && item.bbox[3] <= bottom
                        && center >= left
                        && center <= right
                })
                .collect::<Vec<_>>();
            if let Some(maximum) = physical_rows.get("maxLineHeight") {
                let maximum = relative_tolerance(maximum, &body);
                body.retain(|item| item.bbox[3] - item.bbox[1] <= maximum);
            }
            let tolerance = physical_rows.get("tolerance").map_or_else(
                || default_tolerance(&body),
                |value| relative_tolerance(value, &body),
            );
            let materialized = materialize_page(&headers, &body, tolerance);
            table_rows.extend(materialized.0);
            observation_ids.extend(materialized.1);
        }

        if !found_table {
            return layout_error(
                "LAYOUT_HEADER_MISSING",
                "One or more configured column headers were not found.",
            );
        }
        let mut result = self.extract(&TableInput {
            physical_rows: table_rows,
        });
        result.layout = Some(LayoutExtractionSummary {
            physical_row_count: result
                .trace
                .groups
                .iter()
                .map(|item| item.physical_rows.len())
                .sum(),
            observation_ids,
        });
        result
    }
}

#[derive(Clone, Debug)]
struct RegisteredFormat {
    compiled: CompiledFormat,
    output_schema: Option<Value>,
}

#[derive(Clone, Debug, Default)]
pub struct FormatRegistry {
    formats: Vec<RegisteredFormat>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct CompiledRegistryDocument {
    version: u32,
    formats: Vec<CompiledRegistryEntry>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct CompiledRegistryEntry {
    #[serde(rename = "resourceId")]
    resource_id: String,
    id: String,
    format: String,
    #[serde(rename = "outputSchema")]
    output_schema: Value,
    digest: String,
    #[serde(default)]
    metadata: Option<CompiledFormatMetadata>,
    #[serde(default)]
    fixtures: Vec<CompiledFormatFixture>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct CompiledFormatMetadata {
    version: u32,
    status: String,
    runtime: CompiledProviderIdentity,
    providers: Vec<CompiledProviderIdentity>,
    source_file_sha256: String,
    quality: CompiledQualityGate,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct CompiledProviderIdentity {
    id: String,
    version: String,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct CompiledQualityGate {
    minimum_score: f64,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct CompiledFormatFixture {
    id: String,
    input: LayoutDocument,
    expected: Value,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RegistryStatus {
    Matched,
    UnknownFormat,
    AmbiguousFormat,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct FormatMatch {
    pub id: String,
    pub version: String,
    pub score: f64,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct FormatResolution {
    pub status: RegistryStatus,
    pub selected: Option<FormatMatch>,
    pub candidates: Vec<FormatMatch>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct RegistryExtractionResult {
    pub resolution: FormatResolution,
    pub extraction: Option<TableExtractionResult>,
}

impl FormatRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn from_compiled_json(source: &str) -> Result<Self, Vec<FormatDiagnostic>> {
        let document =
            serde_json::from_str::<CompiledRegistryDocument>(source).map_err(|error| {
                vec![semantic_diagnostic(
                    "FORMAT_REGISTRY_INVALID",
                    "/".into(),
                    error.to_string(),
                )]
            })?;
        if document.version != 1 {
            return Err(vec![semantic_diagnostic(
                "FORMAT_REGISTRY_INVALID",
                "/version".into(),
                format!(
                    "Unsupported compiled format registry version {}.",
                    document.version
                ),
            )]);
        }
        let mut registry = Self::new();
        for (index, entry) in document.formats.into_iter().enumerate() {
            if entry.resource_id.is_empty()
                || entry.id.is_empty()
                || entry.digest.len() != 64
                || !entry.digest.bytes().all(|byte| byte.is_ascii_hexdigit())
            {
                return Err(vec![semantic_diagnostic(
                    "FORMAT_REGISTRY_INVALID",
                    format!("/formats/{index}"),
                    "Compiled format metadata is invalid.".into(),
                )]);
            }
            let minimum_score = match &entry.metadata {
                Some(metadata)
                    if metadata.version == 1
                        && metadata.status == "active"
                        && !metadata.runtime.id.is_empty()
                        && !metadata.runtime.version.is_empty()
                        && !metadata.providers.is_empty()
                        && metadata.providers.iter().all(|provider| {
                            !provider.id.is_empty() && !provider.version.is_empty()
                        })
                        && metadata.source_file_sha256.len() == 64
                        && metadata
                            .source_file_sha256
                            .bytes()
                            .all(|byte| byte.is_ascii_hexdigit())
                        && metadata.quality.minimum_score.is_finite()
                        && (0.0..=1.0).contains(&metadata.quality.minimum_score) =>
                {
                    metadata.quality.minimum_score
                }
                Some(_) => {
                    return Err(vec![semantic_diagnostic(
                        "FORMAT_REGISTRY_INVALID",
                        format!("/formats/{index}/metadata"),
                        "Compiled extraction metadata is invalid.".into(),
                    )]);
                }
                None => 0.0,
            };
            if entry.metadata.is_some() && entry.fixtures.is_empty() {
                return Err(vec![semantic_diagnostic(
                    "FORMAT_REGISTRY_INVALID",
                    format!("/formats/{index}/fixtures"),
                    "An active extraction format requires at least one replay fixture.".into(),
                )]);
            }
            if !entry.fixtures.is_empty() {
                let mut fixture_ids = HashSet::new();
                let mut candidate = Self::new();
                candidate.register_yaml(&entry.format, Some(entry.output_schema.clone()))?;
                for (fixture_index, fixture) in entry.fixtures.iter().enumerate() {
                    if fixture.id.is_empty() || !fixture_ids.insert(fixture.id.clone()) {
                        return Err(vec![semantic_diagnostic(
                            "FORMAT_REGISTRY_INVALID",
                            format!("/formats/{index}/fixtures/{fixture_index}"),
                            "Compiled extraction fixture identity is invalid.".into(),
                        )]);
                    }
                    let result = candidate.extract_layout(&fixture.input);
                    let extraction = result.extraction.as_ref();
                    let actual = extraction
                        .map(|extraction| fixture_projection(extraction, &fixture.expected))
                        .unwrap_or(Value::Null);
                    if result.resolution.status != RegistryStatus::Matched
                        || extraction.is_none_or(|extraction| {
                            extraction.status != "accepted"
                                || extraction.quality.score < minimum_score
                        })
                        || actual != fixture.expected
                    {
                        return Err(vec![semantic_diagnostic(
                            "FORMAT_FIXTURE_MISMATCH",
                            format!("/formats/{index}/fixtures/{fixture_index}"),
                            format!("Extraction fixture {} did not replay exactly.", fixture.id),
                        )]);
                    }
                }
            }
            registry.register_yaml(&entry.format, Some(entry.output_schema))?;
        }
        Ok(registry)
    }

    pub fn register_yaml(
        &mut self,
        source: &str,
        output_schema: Option<Value>,
    ) -> Result<(), Vec<FormatDiagnostic>> {
        let compiled = compile_format_yaml(source)?;
        if self.formats.iter().any(|entry| {
            entry.compiled.format_id() == compiled.format_id()
                && entry.compiled.format_version() == compiled.format_version()
        }) {
            return Err(vec![semantic_diagnostic(
                "FORMAT_DUPLICATE_ID_VERSION",
                "/id".into(),
                format!(
                    "Format {} version {} is already registered.",
                    compiled.format_id(),
                    compiled.format_version()
                ),
            )]);
        }
        self.formats.push(RegisteredFormat {
            compiled,
            output_schema,
        });
        Ok(())
    }

    pub fn resolve(&self, document: &LayoutDocument) -> FormatResolution {
        let texts = document
            .observations
            .iter()
            .filter_map(|item| item.text.as_deref())
            .map(normalized_match_text)
            .collect::<HashSet<_>>();
        self.resolve_texts(&texts, &[InputKind::Pdf])
    }

    pub fn resolve_table(&self, columns: &[String]) -> FormatResolution {
        let texts = columns
            .iter()
            .map(|column| normalized_match_text(column))
            .collect::<HashSet<_>>();
        self.resolve_texts(
            &texts,
            &[InputKind::TableIr, InputKind::Xlsx, InputKind::Csv],
        )
    }

    fn resolve_texts(
        &self,
        texts: &HashSet<String>,
        accepted_inputs: &[InputKind],
    ) -> FormatResolution {
        let mut candidates = self
            .formats
            .iter()
            .filter_map(|entry| {
                format_score(&entry.compiled.format, texts, accepted_inputs).map(|score| {
                    FormatMatch {
                        id: entry.compiled.format_id().into(),
                        version: entry.compiled.format_version().into(),
                        score,
                    }
                })
            })
            .collect::<Vec<_>>();
        candidates.sort_by(|left, right| {
            right
                .score
                .total_cmp(&left.score)
                .then_with(|| left.id.cmp(&right.id))
                .then_with(|| left.version.cmp(&right.version))
        });
        let Some(best) = candidates.first().cloned() else {
            return FormatResolution {
                status: RegistryStatus::UnknownFormat,
                selected: None,
                candidates,
            };
        };
        let ambiguous = candidates
            .get(1)
            .is_some_and(|candidate| (candidate.score - best.score).abs() <= f64::EPSILON);
        FormatResolution {
            status: if ambiguous {
                RegistryStatus::AmbiguousFormat
            } else {
                RegistryStatus::Matched
            },
            selected: (!ambiguous).then_some(best),
            candidates,
        }
    }

    pub fn extract_layout(&self, document: &LayoutDocument) -> RegistryExtractionResult {
        let resolution = self.resolve(document);
        let extraction = resolution.selected.as_ref().and_then(|selected| {
            self.formats
                .iter()
                .find(|entry| {
                    entry.compiled.format_id() == selected.id
                        && entry.compiled.format_version() == selected.version
                })
                .map(|entry| match entry.output_schema.as_ref() {
                    Some(schema) => entry.compiled.extract_layout_validated(document, schema),
                    None => entry.compiled.extract_layout(document),
                })
        });
        RegistryExtractionResult {
            resolution,
            extraction,
        }
    }

    pub fn extract_table(
        &self,
        columns: &[String],
        table: &TableInput,
    ) -> RegistryExtractionResult {
        let resolution = self.resolve_table(columns);
        let extraction = resolution.selected.as_ref().and_then(|selected| {
            self.formats
                .iter()
                .find(|entry| {
                    entry.compiled.format_id() == selected.id
                        && entry.compiled.format_version() == selected.version
                })
                .map(|entry| match entry.output_schema.as_ref() {
                    Some(schema) => entry.compiled.extract_validated(table, schema),
                    None => entry.compiled.extract(table),
                })
        });
        RegistryExtractionResult {
            resolution,
            extraction,
        }
    }
}

fn fixture_projection(result: &TableExtractionResult, expected: &Value) -> Value {
    if expected.is_array() {
        return Value::Array(result.records.clone());
    }
    let Some(expected) = expected.as_object() else {
        return Value::Null;
    };
    let complete = serde_json::json!({
        "status": result.status,
        "records": result.records,
        "quality": result.quality,
        "evidence": result.evidence,
        "trace": result.trace,
        "diagnostics": result.diagnostics,
    });
    let complete = complete.as_object().expect("fixture result is an object");
    Value::Object(
        expected
            .keys()
            .filter_map(|key| complete.get(key).cloned().map(|value| (key.clone(), value)))
            .collect(),
    )
}

fn normalized_match_text(text: &str) -> String {
    text.split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase()
}

fn format_score(
    format: &ExtractionFormat,
    texts: &HashSet<String>,
    accepted_inputs: &[InputKind],
) -> Option<f64> {
    if !format
        .input
        .accepts
        .iter()
        .any(|input| accepted_inputs.contains(input))
    {
        return None;
    }
    if let Some(matcher) = format.r#match.as_ref() {
        let required = matcher
            .get("required")
            .and_then(Value::as_array)
            .map(Vec::as_slice)
            .unwrap_or_default();
        let optional = matcher
            .get("optional")
            .and_then(Value::as_array)
            .map(Vec::as_slice)
            .unwrap_or_default();
        let prohibited = matcher
            .get("prohibited")
            .and_then(Value::as_array)
            .map(Vec::as_slice)
            .unwrap_or_default();
        if required.iter().any(|item| !weighted_match(item, texts).0)
            || prohibited.iter().any(|item| weighted_match(item, texts).0)
        {
            return None;
        }
        let total = required
            .iter()
            .chain(optional)
            .map(weighted_match_weight)
            .sum::<f64>();
        let matched = required
            .iter()
            .chain(optional)
            .filter_map(|item| {
                let (matched, weight) = weighted_match(item, texts);
                matched.then_some(weight)
            })
            .sum::<f64>();
        let score = if total > 0.0 { matched / total } else { 1.0 };
        let minimum = matcher
            .get("minimumScore")
            .and_then(Value::as_f64)
            .unwrap_or(0.0);
        return (score >= minimum).then_some(score);
    }
    let headers = format
        .layout
        .as_ref()
        .and_then(|layout| layout.get("columns"))
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(|column| column.get("header").and_then(|header| header.get("text")))
        .collect::<Vec<_>>();
    (!headers.is_empty()
        && headers
            .iter()
            .all(|matcher| text_matcher_matches(matcher, texts)))
    .then_some(1.0)
}

fn weighted_match(value: &Value, texts: &HashSet<String>) -> (bool, f64) {
    let weight = weighted_match_weight(value);
    let matched = value
        .get("text")
        .is_some_and(|matcher| text_matcher_matches(matcher, texts));
    (matched, weight)
}

fn weighted_match_weight(value: &Value) -> f64 {
    value.get("weight").and_then(Value::as_f64).unwrap_or(1.0)
}

fn text_matcher_matches(value: &Value, texts: &HashSet<String>) -> bool {
    if let Some(text) = value.as_str() {
        return texts.contains(&normalized_match_text(text));
    }
    value
        .get("anyOf")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .any(|text| texts.contains(&normalized_match_text(text)))
}

fn layout_error(code: &str, message: &str) -> TableExtractionResult {
    TableExtractionResult {
        status: "rejected".into(),
        records: Vec::new(),
        quality: ExtractionQuality { score: 0.0 },
        evidence: HashMap::new(),
        trace: ExtractionTrace { groups: Vec::new() },
        diagnostics: vec![ExtractionDiagnostic {
            code: code.into(),
            severity: "error".into(),
            message: message.into(),
            physical_row: None,
            field: None,
        }],
        layout: None,
    }
}

fn region_bound(region: Option<&Value>, key: &str, default: f64) -> f64 {
    region
        .and_then(|value| value.get(key))
        .and_then(Value::as_f64)
        .unwrap_or(default)
}

fn observation_matches(observation: &LayoutObservation, matcher: &Value) -> bool {
    let Some(text) = observation.text.as_deref() else {
        return false;
    };
    let normalized = text.trim().to_lowercase();
    if let Some(expected) = matcher.as_str() {
        return normalized == expected.trim().to_lowercase();
    }
    matcher
        .get("anyOf")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .any(|expected| normalized == expected.trim().to_lowercase())
}

fn resolve_boundary<'a>(
    observations: &[&'a LayoutObservation],
    boundary: &Value,
) -> Option<&'a LayoutObservation> {
    let matcher = boundary.get("text")?;
    observations
        .iter()
        .find(|item| observation_matches(item, matcher))
        .copied()
}

fn default_tolerance(observations: &[&LayoutObservation]) -> f64 {
    median_line_height(observations) * 0.35
}

fn relative_tolerance(value: &Value, observations: &[&LayoutObservation]) -> f64 {
    if let Some(number) = value.as_f64() {
        return number;
    }
    let Some(text) = value.as_str() else {
        return default_tolerance(observations);
    };
    text.strip_suffix("medianLineHeight")
        .and_then(|factor| factor.parse::<f64>().ok())
        .map_or_else(
            || default_tolerance(observations),
            |factor| factor * median_line_height(observations),
        )
}

fn median_line_height(observations: &[&LayoutObservation]) -> f64 {
    let mut heights = observations
        .iter()
        .map(|item| item.bbox[3] - item.bbox[1])
        .filter(|height| *height > 0.0)
        .collect::<Vec<_>>();
    heights.sort_by(f64::total_cmp);
    heights.get(heights.len() / 2).copied().unwrap_or(0.01)
}

fn materialize_page(
    headers: &[(&Value, &LayoutObservation)],
    body: &[&LayoutObservation],
    tolerance: f64,
) -> (Vec<Vec<Value>>, Vec<String>) {
    let mut centers = headers
        .iter()
        .map(|(column, observation)| {
            (
                column.get("id").and_then(Value::as_str).unwrap_or_default(),
                column
                    .get("center")
                    .and_then(Value::as_f64)
                    .unwrap_or((observation.bbox[0] + observation.bbox[2]) / 2.0),
            )
        })
        .collect::<Vec<_>>();
    centers.sort_by(|left, right| left.1.total_cmp(&right.1));
    let boundaries = centers
        .iter()
        .enumerate()
        .map(|(index, (_, center))| {
            let left = if index == 0 {
                0.0
            } else {
                (centers[index - 1].1 + center) / 2.0
            };
            let right = if index + 1 == centers.len() {
                1.0
            } else {
                (center + centers[index + 1].1) / 2.0
            };
            (left, right)
        })
        .collect::<Vec<_>>();
    let mut sorted = body
        .iter()
        .copied()
        .filter(|item| item.kind == "token" && item.text.is_some())
        .collect::<Vec<_>>();
    sorted.sort_by(|left, right| {
        vertical_center(left)
            .total_cmp(&vertical_center(right))
            .then_with(|| left.bbox[0].total_cmp(&right.bbox[0]))
    });
    let mut rows: Vec<Vec<&LayoutObservation>> = Vec::new();
    let mut row_centers: Vec<f64> = Vec::new();
    for observation in sorted {
        let center = vertical_center(observation);
        let row_index = row_centers
            .iter()
            .position(|candidate| (candidate - center).abs() <= tolerance);
        if let Some(index) = row_index {
            rows[index].push(observation);
            row_centers[index] = rows[index]
                .iter()
                .map(|item| vertical_center(item))
                .sum::<f64>()
                / rows[index].len() as f64;
        } else {
            rows.push(vec![observation]);
            row_centers.push(center);
        }
    }
    let physical_rows = rows
        .iter()
        .map(|row| {
            boundaries
                .iter()
                .map(|(left, right)| {
                    Value::String(
                        row.iter()
                            .filter(|item| {
                                let center = (item.bbox[0] + item.bbox[2]) / 2.0;
                                center >= *left && center <= *right
                            })
                            .filter_map(|item| item.text.as_deref())
                            .collect::<Vec<_>>()
                            .join(" ")
                            .trim()
                            .into(),
                    )
                })
                .collect()
        })
        .collect();
    let observation_ids = headers
        .iter()
        .map(|(_, item)| item.id.clone())
        .chain(body.iter().map(|item| item.id.clone()))
        .collect();
    (physical_rows, observation_ids)
}

fn vertical_center(item: &LayoutObservation) -> f64 {
    (item.bbox[1] + item.bbox[3]) / 2.0
}

fn group_rows(
    rows: &[Vec<Value>],
    ignore_when: Option<&Vec<Value>>,
    start_when: Option<&Value>,
    continue_while: Option<&Value>,
    columns: &HashMap<String, usize>,
) -> (Vec<Vec<usize>>, Vec<ExtractionDiagnostic>) {
    if start_when.is_none() || continue_while.is_none() {
        return (
            (0..rows.len()).map(|index| vec![index]).collect(),
            Vec::new(),
        );
    }
    let mut groups: Vec<Vec<usize>> = Vec::new();
    let mut diagnostics = Vec::new();
    for (index, row) in rows.iter().enumerate() {
        if ignore_when.is_some_and(|conditions| {
            conditions
                .iter()
                .any(|condition| condition_matches(condition, row, "ignored", columns).0)
        }) {
            continue;
        } else if condition_matches(start_when.unwrap(), row, "primary", columns).0 {
            groups.push(vec![index]);
        } else if condition_matches(continue_while.unwrap(), row, "continuation", columns).0 {
            if let Some(group) = groups.last_mut() {
                group.push(index);
            } else {
                diagnostics.push(ExtractionDiagnostic {
                    code: "ORPHAN_CONTINUATION_ROW".into(),
                    severity: "error".into(),
                    message: "A continuation row appeared before the first record.".into(),
                    physical_row: Some(index),
                    field: None,
                });
            }
        } else {
            diagnostics.push(ExtractionDiagnostic {
                code: "UNMATCHED_PHYSICAL_ROW".into(),
                severity: "error".into(),
                message: "The physical row neither starts nor continues a logical record.".into(),
                physical_row: Some(index),
                field: None,
            });
        }
    }
    (groups, diagnostics)
}

fn classify_rows(
    rows: &[Vec<Value>],
    group: &[usize],
    declarations: Option<&Value>,
    columns: &HashMap<String, usize>,
) -> (Vec<ClassifiedRow>, Vec<ExtractionDiagnostic>) {
    let mut diagnostics = Vec::new();
    let classified = group
        .iter()
        .enumerate()
        .map(|(position, row_index)| {
            let item = if position == 0 {
                "primary"
            } else {
                "continuation"
            };
            let mut matches = Vec::new();
            if let Some(declarations) = declarations.and_then(Value::as_object) {
                for (name, declaration) in declarations {
                    let Some(condition) = declaration.get("when") else {
                        continue;
                    };
                    let (matched, found) =
                        condition_matches(condition, &rows[*row_index], item, columns);
                    if matched {
                        matches.push((name.clone(), found));
                    }
                }
            }
            if matches.len() > 1 {
                diagnostics.push(ExtractionDiagnostic {
                    code: "AMBIGUOUS_ITEM_CLASS".into(),
                    severity: "error".into(),
                    message: format!(
                        "A grouped physical row matched multiple classes: {}.",
                        matches
                            .iter()
                            .map(|(name, _)| name.as_str())
                            .collect::<Vec<_>>()
                            .join(", ")
                    ),
                    physical_row: Some(*row_index),
                    field: None,
                });
            }
            let (class, captures) = matches
                .into_iter()
                .next()
                .map_or((None, HashMap::new()), |(name, captures)| {
                    (Some(name), captures)
                });
            ClassifiedRow {
                row_index: *row_index,
                class,
                captures,
            }
        })
        .collect();
    (classified, diagnostics)
}

fn condition_matches(
    condition: &Value,
    row: &[Value],
    item: &str,
    columns: &HashMap<String, usize>,
) -> (bool, HashMap<String, String>) {
    let Some(value) = condition.as_object() else {
        return (false, HashMap::new());
    };
    if let Some(expected) = value.get("item").and_then(Value::as_str) {
        return (expected == "all" || expected == item, HashMap::new());
    }
    if let Some(conditions) = value.get("all").and_then(Value::as_array) {
        let mut captures = HashMap::new();
        for child in conditions {
            let (matches, found) = condition_matches(child, row, item, columns);
            if !matches {
                return (false, HashMap::new());
            }
            captures.extend(found);
        }
        return (true, captures);
    }
    if let Some(conditions) = value.get("any").and_then(Value::as_array) {
        for child in conditions {
            let (matches, captures) = condition_matches(child, row, item, columns);
            if matches {
                return (true, captures);
            }
        }
        return (false, HashMap::new());
    }
    let Some(column) = value.get("column").and_then(Value::as_str) else {
        return (false, HashMap::new());
    };
    let cell = columns
        .get(column)
        .and_then(|index| row.get(*index))
        .unwrap_or(&Value::Null);
    if value.get("empty").and_then(Value::as_bool) == Some(true) {
        return (is_empty(cell), HashMap::new());
    }
    if value.get("notEmpty").and_then(Value::as_bool) == Some(true) {
        return (!is_empty(cell), HashMap::new());
    }
    let Some(matches) = value.get("matches").and_then(Value::as_object) else {
        return (false, HashMap::new());
    };
    if let Some(kind) = matches.get("type").and_then(Value::as_str) {
        let valid = match kind {
            "integer" => cell_text(cell).parse::<i64>().is_ok(),
            "decimal" => cell_text(cell).parse::<f64>().is_ok(),
            _ => !is_empty(cell),
        };
        return (valid, HashMap::new());
    }
    if let Some(pattern) = matches.get("regex").and_then(Value::as_str) {
        if let Ok(regex) = compile_regex(pattern) {
            if let Some(found) = regex.captures(&cell_text(cell)) {
                let captures = regex
                    .capture_names()
                    .flatten()
                    .filter_map(|name| {
                        found
                            .name(name)
                            .map(|value| (name.to_owned(), value.as_str().to_owned()))
                    })
                    .collect();
                return (true, captures);
            }
        }
    }
    (false, HashMap::new())
}

fn extract_record(
    record_index: usize,
    rows: &[Vec<Value>],
    classified: &[ClassifiedRow],
    records: &serde_json::Map<String, Value>,
    columns: &HashMap<String, usize>,
) -> (
    Option<Value>,
    HashMap<String, Value>,
    Vec<ExtractionDiagnostic>,
) {
    let mut record = serde_json::Map::new();
    let mut evidence = HashMap::new();
    let mut diagnostics = Vec::new();
    let fields = records
        .get("fields")
        .and_then(Value::as_object)
        .expect("validated fields");
    let mut consumed_rows = HashSet::new();

    for (field, declaration) in fields {
        let select = declaration
            .get("select")
            .and_then(Value::as_object)
            .unwrap();
        let selected = select_rows(select, classified);
        let required = declaration.get("required").and_then(Value::as_bool) == Some(true);
        let cardinality = declaration
            .get("cardinality")
            .and_then(Value::as_str)
            .unwrap_or(if required { "one" } else { "optional" });
        if selected.is_empty() {
            if required {
                diagnostics.push(field_required(field, None));
            }
            continue;
        }
        if cardinality != "many" && selected.len() > 1 {
            diagnostics.push(ExtractionDiagnostic {
                code: "FIELD_AMBIGUOUS".into(),
                severity: "error".into(),
                message: format!("Field {field} has {} candidates.", selected.len()),
                physical_row: None,
                field: Some(field.clone()),
            });
            continue;
        }
        let capture = select.get("capture").and_then(Value::as_str);
        let column = select
            .get("column")
            .and_then(Value::as_str)
            .or_else(|| {
                let class = select.get("class").and_then(Value::as_str)?;
                let capture = capture?;
                records
                    .get("classify")?
                    .get(class)?
                    .get("when")
                    .and_then(|condition| capture_source_column(condition, capture))
            })
            .unwrap_or_default();
        let default_parser = Value::String("text".into());
        let parser = declaration.get("parse").unwrap_or(&default_parser);
        let mut parsed_values = Vec::new();
        let mut field_evidence = Vec::new();
        for selected in if cardinality == "many" {
            selected
        } else {
            selected.into_iter().take(1).collect()
        } {
            let raw = columns
                .get(column)
                .and_then(|index| rows[selected.row_index].get(*index))
                .cloned()
                .unwrap_or(Value::Null);
            let selected_value = capture
                .and_then(|name| selected.captures.get(name).cloned().map(Value::String))
                .unwrap_or_else(|| raw.clone());
            if is_empty(&selected_value) {
                continue;
            }
            match parse_value(&selected_value, parser) {
                Ok(value) => {
                    parsed_values.push(value);
                    field_evidence.push(FieldEvidence {
                        physical_row: selected.row_index,
                        column: column.into(),
                        raw,
                        capture: capture.map(str::to_owned),
                        parser: parser_name(parser),
                    });
                    consumed_rows.insert(selected.row_index);
                }
                Err(message) => diagnostics.push(ExtractionDiagnostic {
                    code: "FIELD_PARSE_FAILED".into(),
                    severity: "error".into(),
                    message,
                    physical_row: Some(selected.row_index),
                    field: Some(field.clone()),
                }),
            }
        }
        if parsed_values.is_empty() {
            if required {
                diagnostics.push(field_required(field, None));
            }
        } else if cardinality == "many" {
            record.insert(field.clone(), Value::Array(parsed_values));
            evidence.insert(
                format!("records.{record_index}.{field}"),
                serde_json::to_value(field_evidence).expect("evidence is serializable"),
            );
        } else {
            record.insert(field.clone(), parsed_values.remove(0));
            evidence.insert(
                format!("records.{record_index}.{field}"),
                serde_json::to_value(field_evidence.remove(0)).expect("evidence is serializable"),
            );
        }
    }

    if records
        .get("unconsumed")
        .and_then(|value| value.get("behavior"))
        .and_then(Value::as_str)
        == Some("error")
    {
        for row in classified {
            if row.row_index != classified[0].row_index && !consumed_rows.contains(&row.row_index) {
                diagnostics.push(ExtractionDiagnostic {
                    code: "ROW_UNCONSUMED".into(),
                    severity: "error".into(),
                    message: "Continuation row was not consumed by any field.".into(),
                    physical_row: Some(row.row_index),
                    field: None,
                });
            }
        }
    }

    if diagnostics.iter().any(|item| item.severity == "error") {
        (None, evidence, diagnostics)
    } else {
        (Some(Value::Object(record)), evidence, diagnostics)
    }
}

fn capture_source_column<'a>(condition: &'a Value, capture: &str) -> Option<&'a str> {
    let object = condition.as_object()?;
    if object
        .get("matches")
        .and_then(|matches| matches.get("regex"))
        .and_then(Value::as_str)
        .is_some_and(|pattern| {
            pattern.contains(&format!("(?<{capture}>"))
                || pattern.contains(&format!("(?P<{capture}>"))
        })
    {
        return object.get("column").and_then(Value::as_str);
    }
    ["all", "any"]
        .into_iter()
        .filter_map(|key| object.get(key).and_then(Value::as_array))
        .flatten()
        .find_map(|child| capture_source_column(child, capture))
}

fn select_rows<'a>(
    select: &serde_json::Map<String, Value>,
    classified: &'a [ClassifiedRow],
) -> Vec<&'a ClassifiedRow> {
    if let Some(class) = select.get("class").and_then(Value::as_str) {
        return classified
            .iter()
            .filter(|row| row.class.as_deref() == Some(class))
            .collect();
    }
    match select
        .get("item")
        .and_then(Value::as_str)
        .unwrap_or("primary")
    {
        "primary" => classified.first().into_iter().collect(),
        "continuation" => classified.iter().skip(1).collect(),
        "all" => classified.iter().collect(),
        _ => Vec::new(),
    }
}

fn field_required(field: &str, physical_row: Option<usize>) -> ExtractionDiagnostic {
    ExtractionDiagnostic {
        code: "FIELD_REQUIRED".into(),
        severity: "error".into(),
        message: format!("Required field {field} is missing."),
        physical_row,
        field: Some(field.into()),
    }
}

fn parser_name(parser: &Value) -> String {
    if let Some(name) = parser.as_str() {
        return name.into();
    }
    ["regex", "date", "money"]
        .into_iter()
        .find(|name| parser.get(*name).is_some())
        .unwrap_or("text")
        .into()
}

fn parse_value(value: &Value, parser: &Value) -> Result<Value, String> {
    let mut text = cell_text(value).trim().to_owned();
    if let Some(regex_parser) = parser.get("regex") {
        let pattern = regex_parser
            .get("pattern")
            .and_then(Value::as_str)
            .ok_or("regex parser has no pattern")?;
        let regex = compile_regex(pattern).map_err(|error| error.to_string())?;
        let captures = regex
            .captures(&text)
            .ok_or("value does not match the configured expression")?;
        let selected = match regex_parser.get("group") {
            Some(Value::Number(group)) => group
                .as_u64()
                .and_then(|index| captures.get(index as usize)),
            Some(Value::String(group)) => captures.name(group),
            _ => captures.get(0),
        }
        .ok_or("configured regex group was not captured")?;
        return Ok(Value::String(selected.as_str().into()));
    }
    if parser.get("date").is_some() {
        let captures = Regex::new(r"^(\d{2})-(\d{2})-(\d{4})$")
            .unwrap()
            .captures(&text)
            .ok_or("expected a DD-MM-YYYY date")?;
        return Ok(Value::String(format!(
            "{}-{}-{}",
            &captures[3], &captures[2], &captures[1]
        )));
    }
    if let Some(money) = parser.get("money") {
        if let Some(separator) = money.get("thousandsSeparator").and_then(Value::as_str) {
            text = text.replace(separator, "");
        }
        if money.get("decimalSeparator").and_then(Value::as_str) == Some(",") {
            text = text.replace(',', ".");
        }
        return parse_decimal(&text);
    }
    match parser.as_str().unwrap_or("text") {
        "integer" => text
            .parse::<i64>()
            .map(Value::from)
            .map_err(|error| error.to_string()),
        "decimal" | "money" => parse_decimal(&text),
        "boolean" if Regex::new(r"(?i)^(true|yes|1)$").unwrap().is_match(&text) => {
            Ok(Value::Bool(true))
        }
        "boolean" if Regex::new(r"(?i)^(false|no|0)$").unwrap().is_match(&text) => {
            Ok(Value::Bool(false))
        }
        "boolean" => Err("expected a boolean".into()),
        "date" if Regex::new(r"^\d{4}-\d{2}-\d{2}$").unwrap().is_match(&text) => {
            Ok(Value::String(text))
        }
        "date" => Err("expected an ISO date".into()),
        "text" | "datetime" => Ok(Value::String(text)),
        _ => Ok(value.clone()),
    }
}

fn parse_decimal(text: &str) -> Result<Value, String> {
    let number = text
        .replace(',', ".")
        .parse::<f64>()
        .map_err(|_| "expected a decimal number".to_owned())?;
    if number.fract() == 0.0 && number >= i64::MIN as f64 && number <= i64::MAX as f64 {
        Ok(Value::from(number as i64))
    } else {
        Ok(Value::from(number))
    }
}

fn apply_dataset_assertions(
    validation: Option<&Value>,
    record_count: usize,
    diagnostics: &mut Vec<ExtractionDiagnostic>,
) {
    let assertions = validation
        .and_then(|value| value.get("dataset"))
        .and_then(Value::as_array)
        .into_iter()
        .flatten();
    for declaration in assertions {
        let Some(assertion) = declaration.get("assert") else {
            continue;
        };
        let left = assertion
            .get("left")
            .and_then(|operand| operand.get("aggregate"))
            .and_then(Value::as_str)
            .filter(|aggregate| *aggregate == "count")
            .map(|_| Value::from(record_count));
        let right = assertion
            .get("right")
            .and_then(|operand| operand.get("value"))
            .cloned();
        let passes = match assertion.get("op").and_then(Value::as_str) {
            Some("eq") => left == right,
            _ => true,
        };
        if !passes {
            diagnostics.push(ExtractionDiagnostic {
                code: declaration
                    .get("code")
                    .and_then(Value::as_str)
                    .unwrap_or("DATASET_ASSERTION_FAILED")
                    .into(),
                severity: declaration
                    .get("severity")
                    .and_then(Value::as_str)
                    .unwrap_or("error")
                    .into(),
                message: "Dataset invariant failed.".into(),
                physical_row: None,
                field: None,
            });
        }
    }
}

fn is_empty(value: &Value) -> bool {
    value.is_null() || value.as_str().is_some_and(|text| text.is_empty())
}

fn cell_text(value: &Value) -> String {
    value
        .as_str()
        .map(str::to_owned)
        .unwrap_or_else(|| value.to_string())
}
