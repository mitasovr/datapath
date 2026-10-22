import { execFile } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import type { ParsedTable } from "./uploads.js";

const execFileAsync = promisify(execFile);
const DEFAULT_PARSER_PATH = "/app/docling_parser.py";
const DEFAULT_TIMEOUT_MS = 300_000;
const MAX_OUTPUT_BYTES = 50 * 1024 * 1024;

function isParsedTable(value: unknown): value is ParsedTable {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const table = value as Record<string, unknown>;
  return typeof table.name === "string"
    && Array.isArray(table.columns)
    && table.columns.every((column) => typeof column === "string")
    && Array.isArray(table.rows)
    && table.rows.every((row) => Array.isArray(row));
}

export async function parsePdfWithDocling(contents: Buffer): Promise<ParsedTable[]> {
  const directory = await mkdtemp(join(tmpdir(), "datapath-docling-"));
  const inputPath = join(directory, "upload.pdf");
  const startedAt = Date.now();
  try {
    await writeFile(inputPath, contents, { flag: "wx" });
    const parserPath = process.env.DOCLING_PARSER_PATH ?? DEFAULT_PARSER_PATH;
    const timeout = Number(process.env.DOCLING_TIMEOUT_MS ?? DEFAULT_TIMEOUT_MS);
    const { stdout } = await execFileAsync("python3", [parserPath, inputPath], {
      encoding: "utf8",
      maxBuffer: MAX_OUTPUT_BYTES,
      timeout: Number.isFinite(timeout) && timeout > 0 ? timeout : DEFAULT_TIMEOUT_MS,
    });
    const result: unknown = JSON.parse(stdout);
    if (!Array.isArray(result) || !result.every(isParsedTable)) {
      throw new Error("Docling returned an invalid table payload");
    }
    console.info(`[docling] Parsed PDF in ${Date.now() - startedAt} ms; tables=${result.length}`);
    return result;
  } catch (error) {
    const message = error instanceof Error ? error.message : "Unknown parser error";
    console.error(`[docling] PDF parsing failed after ${Date.now() - startedAt} ms: ${message}`);
    throw new Error(`Invalid PDF file: ${message}`);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}
