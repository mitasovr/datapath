use std::collections::BTreeMap;
use std::env;
use std::error::Error;
use std::fs;
use std::io;
use std::path::Path;

use datapath_extract::{
    compile_format_yaml, extract_native_pdf, FormatRegistry, LayoutDocument, TableExtractionResult,
};
use serde::Deserialize;
use serde_json::{json, Value};

fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), Box<dyn Error>> {
    let arguments = env::args().skip(1).collect::<Vec<_>>();
    match arguments.as_slice() {
        [command, input] if command == "inspect" => {
            let layout = inspect_pdf(input)?;
            println!("{}", serde_json::to_string_pretty(&layout)?);
        }
        [command, format, schema] if command == "validate" => {
            let format = fs::read_to_string(format)?;
            let schema = read_json(schema)?;
            jsonschema::options().build(&schema)?;
            compile_format_yaml(&format).map_err(diagnostics_error)?;
            println!("{}", json!({"status": "valid"}));
        }
        [command, format, schema, input] if command == "extract" => {
            let result = extract(format, schema, input)?;
            println!("{}", serde_json::to_string_pretty(&result)?);
        }
        [command, format, schema, input] if command == "extract-layout" => {
            let layout = serde_json::from_slice(&fs::read(input)?)?;
            let result =
                extract_document(&fs::read_to_string(format)?, &read_json(schema)?, &layout)?;
            println!("{}", serde_json::to_string_pretty(&result)?);
        }
        [command] if command == "extract-blocks" => {
            let job: BlockJob = serde_json::from_reader(io::stdin().lock())?;
            if job.formats.is_empty() {
                return Err(io::Error::other("At least one block format is required").into());
            }
            let mut blocks = BTreeMap::new();
            for (name, format) in job.formats {
                let result = extract_document(&format.dsl, &format.schema, &job.layout)?;
                if serde_json::to_value(&result.status)? != "accepted" {
                    let codes = result
                        .diagnostics
                        .iter()
                        .map(|item| item.code.as_str())
                        .collect::<Vec<_>>()
                        .join(", ");
                    return Err(
                        io::Error::other(format!("PDF block {name} rejected: {codes}")).into(),
                    );
                }
                blocks.insert(name, result.records);
            }
            println!("{}", serde_json::to_string(&blocks)?);
        }
        [command, format, schema, input] if command == "explain" => {
            let result = extract(format, schema, input)?;
            println!(
                "{}",
                serde_json::to_string_pretty(&json!({
                    "status": result.status,
                    "quality": result.quality,
                    "diagnostics": result.diagnostics,
                    "evidenceCount": result.evidence.len(),
                    "trace": result.trace,
                }))?
            );
        }
        [command, input, output] if command == "render-debug" => {
            let layout = inspect_pdf(input)?;
            fs::write(output, debug_svg(&layout))?;
            println!("{}", json!({"status": "written", "output": output}));
        }
        [command, actual, expected] if command == "compare" => {
            let actual = read_json(actual)?;
            let expected = read_json(expected)?;
            if actual != expected {
                return Err(io::Error::other("actual JSON does not match expected JSON").into());
            }
            println!("{}", json!({"status": "matched"}));
        }
        [command, registry] if command == "test" => {
            let registry = fs::read_to_string(registry)?;
            FormatRegistry::from_compiled_json(&registry).map_err(diagnostics_error)?;
            println!("{}", json!({"status": "passed"}));
        }
        _ => {
            return Err(io::Error::other(
                "usage: datapath-extract inspect <pdf> | validate <format.yaml> <schema.json> | extract|explain <format.yaml> <schema.json> <pdf> | extract-layout <format.yaml> <schema.json> <layout.json> | extract-blocks | render-debug <pdf> <output.svg> | compare <actual.json> <expected.json> | test <compiled-registry.json>",
            )
            .into());
        }
    }
    Ok(())
}

fn extract(
    format_path: &str,
    schema_path: &str,
    input_path: &str,
) -> Result<TableExtractionResult, Box<dyn Error>> {
    let format = fs::read_to_string(format_path)?;
    let schema = read_json(schema_path)?;
    extract_document(&format, &schema, &inspect_pdf(input_path)?)
}

#[derive(Deserialize)]
struct BlockJob {
    layout: LayoutDocument,
    formats: BTreeMap<String, BlockFormat>,
}

#[derive(Deserialize)]
struct BlockFormat {
    dsl: String,
    schema: Value,
}

fn extract_document(
    format: &str,
    schema: &Value,
    layout: &LayoutDocument,
) -> Result<TableExtractionResult, Box<dyn Error>> {
    jsonschema::options().build(schema)?;
    let compiled = compile_format_yaml(format).map_err(diagnostics_error)?;
    Ok(compiled.extract_layout_validated(layout, schema))
}

fn inspect_pdf(path: &str) -> Result<LayoutDocument, Box<dyn Error>> {
    let bytes = fs::read(path)?;
    extract_native_pdf(
        &bytes,
        Path::new(path).file_name().and_then(|name| name.to_str()),
    )
    .map_err(|error| io::Error::other(error.to_string()).into())
}

fn read_json(path: &str) -> Result<Value, Box<dyn Error>> {
    Ok(serde_json::from_slice(&fs::read(path)?)?)
}

fn diagnostics_error(diagnostics: Vec<datapath_extract::FormatDiagnostic>) -> io::Error {
    io::Error::other(
        diagnostics
            .into_iter()
            .map(|diagnostic| {
                format!(
                    "{} {}: {}",
                    diagnostic.code, diagnostic.path, diagnostic.message
                )
            })
            .collect::<Vec<_>>()
            .join("\n"),
    )
}

fn debug_svg(layout: &LayoutDocument) -> String {
    let width = layout
        .pages
        .iter()
        .map(|page| page.width)
        .fold(1.0_f64, f64::max);
    let height = layout
        .pages
        .iter()
        .map(|page| page.height)
        .sum::<f64>()
        .max(1.0);
    let mut page_offsets = std::collections::HashMap::new();
    let mut offset = 0.0;
    for page in &layout.pages {
        page_offsets.insert(page.number, offset);
        offset += page.height;
    }
    let mut svg = format!(
        "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{width}\" height=\"{height}\" viewBox=\"0 0 {width} {height}\">\n"
    );
    svg.push_str("<rect width=\"100%\" height=\"100%\" fill=\"white\"/>\n");
    for observation in &layout.observations {
        let page_offset = page_offsets
            .get(&observation.page)
            .copied()
            .unwrap_or_default();
        let [x0, y0, x1, y1] = observation.bbox;
        let id = xml_escape(&observation.id);
        svg.push_str(&format!(
            "<rect x=\"{x0}\" y=\"{}\" width=\"{}\" height=\"{}\" fill=\"none\" stroke=\"#d33\"/><text x=\"{x0}\" y=\"{}\" font-size=\"8\">{id}</text>\n",
            y0 + page_offset,
            (x1 - x0).max(0.0),
            (y1 - y0).max(0.0),
            y0 + page_offset,
        ));
    }
    svg.push_str("</svg>\n");
    svg
}

fn xml_escape(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&apos;")
}
