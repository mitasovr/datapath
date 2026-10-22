import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { extname, join } from "node:path";
import type { IncomingMessage } from "node:http";
import Busboy from "busboy";
import ExcelJS from "exceljs";
import { parsePdfWithDocling } from "./pdf-parser.js";

const MAX_FILE_BYTES = 20 * 1024 * 1024;
const MAX_FILES = 10;

export interface UploadedFile {
  fieldName: string;
  fileName: string;
  mediaType: string;
  contents: Buffer;
}

export interface MultipartBody {
  fields: Record<string, string>;
  files: UploadedFile[];
}

export interface ParsedTable {
  name: string;
  columns: string[];
  rows: unknown[][];
}

export interface ParsedUpload {
  file: UploadedFile;
  extension: string;
  tables: ParsedTable[];
}

interface PreparedUpload extends ParsedUpload {
  storedName: string;
}

export class UploadInputError extends Error {}

export interface FileParsers {
  pdf: (contents: Buffer) => Promise<ParsedTable[]>;
}

export const defaultFileParsers: FileParsers = {
  pdf: parsePdfWithDocling,
};

export function readMultipart(request: IncomingMessage): Promise<MultipartBody> {
  return new Promise((resolve, reject) => {
    let parser: ReturnType<typeof Busboy>;
    try {
      parser = Busboy({
        headers: request.headers,
        limits: { fileSize: MAX_FILE_BYTES, files: MAX_FILES, fields: 100, parts: MAX_FILES + 100 },
      });
    } catch (error) {
      reject(new UploadInputError(error instanceof Error ? error.message : "Invalid multipart request"));
      return;
    }

    const fields: Record<string, string> = {};
    const files: UploadedFile[] = [];
    const pending: Promise<void>[] = [];
    let failed: Error | undefined;

    parser.on("field", (name, value) => {
      fields[name] = value;
    });
    parser.on("file", (fieldName, stream, info) => {
      const task = new Promise<void>((resolveFile) => {
        const chunks: Buffer[] = [];
        let limited = false;
        stream.on("limit", () => {
          limited = true;
          failed ??= new UploadInputError(`File exceeds ${MAX_FILE_BYTES / 1024 / 1024} MiB: ${info.filename}`);
        });
        stream.on("data", (chunk: Buffer) => chunks.push(Buffer.from(chunk)));
        stream.on("end", () => {
          if (!limited) {
            files.push({
              fieldName,
              fileName: info.filename,
              mediaType: info.mimeType,
              contents: Buffer.concat(chunks),
            });
          }
          resolveFile();
        });
      });
      pending.push(task);
    });
    parser.on("filesLimit", () => {
      failed ??= new UploadInputError(`A form may contain at most ${MAX_FILES} files`);
    });
    parser.on("fieldsLimit", () => {
      failed ??= new UploadInputError("A form contains too many fields");
    });
    parser.on("partsLimit", () => {
      failed ??= new UploadInputError("A form contains too many parts");
    });
    parser.on("error", (error) => reject(new UploadInputError(
      error instanceof Error ? error.message : "Invalid multipart request",
    )));
    parser.on("close", () => {
      void Promise.all(pending).then(() => {
        if (failed) reject(failed);
        else resolve({ fields, files });
      }, reject);
    });
    request.pipe(parser);
  });
}

function normalizeCell(value: ExcelJS.CellValue): unknown {
  if (value === null || value === undefined) return null;
  if (value instanceof Date) return value.toISOString();
  if (typeof value !== "object") return value;
  if ("result" in value) return normalizeCell(value.result as ExcelJS.CellValue);
  if ("richText" in value) return value.richText.map((part) => part.text).join("");
  if ("text" in value) return value.text;
  if ("error" in value) return value.error;
  return String(value);
}

function worksheetRows(worksheet: ExcelJS.Worksheet): unknown[][] {
  const rows: unknown[][] = [];
  for (let rowNumber = 1; rowNumber <= worksheet.rowCount; rowNumber += 1) {
    const row: unknown[] = [];
    for (let columnNumber = 1; columnNumber <= worksheet.columnCount; columnNumber += 1) {
      row.push(normalizeCell(worksheet.getRow(rowNumber).getCell(columnNumber).value));
    }
    while (row.length > 0 && row.at(-1) === null) row.pop();
    rows.push(row);
  }
  while (rows.length > 0 && rows.at(-1)?.length === 0) rows.pop();
  return rows;
}

function isEmptyCell(value: unknown) {
  return value === null || value === undefined || (typeof value === "string" && value.trim() === "");
}

function tableFromWorksheet(worksheet: ExcelJS.Worksheet): ParsedTable | undefined {
  const rows = worksheetRows(worksheet);
  while (rows.length > 0 && rows[0]!.every(isEmptyCell)) rows.shift();
  while (rows.length > 0 && rows.every((row) => isEmptyCell(row[0]))) {
    for (const row of rows) row.shift();
  }
  if (rows.length === 0 || rows[0]!.every(isEmptyCell)) return undefined;

  const header = rows.shift()!;
  const width = Math.max(header.length, ...rows.map((row) => row.length));
  const columns = Array.from({ length: width }, (_, index) => (
    isEmptyCell(header[index]) ? `Column ${index + 1}` : String(header[index])
  ));
  return { name: worksheet.name, columns, rows };
}

async function parseXlsx(contents: Buffer): Promise<ParsedTable[]> {
  const workbook = new ExcelJS.Workbook();
  try {
    const arrayBuffer = contents.buffer.slice(
      contents.byteOffset,
      contents.byteOffset + contents.byteLength,
    ) as ArrayBuffer;
    await workbook.xlsx.load(arrayBuffer);
  } catch (error) {
    throw new UploadInputError(error instanceof Error ? `Invalid XLSX file: ${error.message}` : "Invalid XLSX file");
  }
  return workbook.worksheets.flatMap((worksheet) => {
    const table = tableFromWorksheet(worksheet);
    return table ? [table] : [];
  });
}

export async function parseUploads(
  files: UploadedFile[],
  parsers: FileParsers = defaultFileParsers,
): Promise<ParsedUpload[]> {
  const parsed: ParsedUpload[] = [];
  for (const file of files) {
    const extension = extname(file.fileName).toLowerCase();
    if (extension === ".xlsx") {
      parsed.push({ file, extension, tables: await parseXlsx(file.contents) });
      continue;
    }
    if (extension === ".pdf") {
      try {
        parsed.push({ file, extension, tables: await parsers.pdf(file.contents) });
      } catch (error) {
        throw new UploadInputError(error instanceof Error ? error.message : "Invalid PDF file");
      }
      continue;
    }
    throw new UploadInputError(`No parser is available for file: ${file.fileName}`);
  }
  return parsed;
}

export function replaceUploads(
  fields: Record<string, unknown>,
  uploads: ParsedUpload[],
) {
  const prepared: PreparedUpload[] = [];
  const tablesByField = new Map<string, unknown[]>();
  for (const upload of uploads) {
    const storedName = `${randomUUID()}${upload.extension}`;
    const source = {
      fileName: upload.file.fileName,
      storedAs: `uploads/${storedName}`,
      mediaType: upload.file.mediaType,
    };
    const tables = tablesByField.get(upload.file.fieldName) ?? [];
    tables.push(...upload.tables.map((table) => ({ ...table, source })));
    tablesByField.set(upload.file.fieldName, tables);
    prepared.push({ ...upload, storedName });
  }
  for (const [fieldName, tables] of tablesByField) fields[fieldName] = tables;
  return prepared;
}

export async function storeUploads(
  uploads: PreparedUpload[],
  storageRoot: string,
  resourceId: string,
) {
  if (uploads.length === 0) return;
  const uploadRoot = join(storageRoot, resourceId, "uploads");
  await mkdir(uploadRoot, { recursive: true });
  for (const upload of uploads) {
    await writeFile(join(uploadRoot, upload.storedName), upload.file.contents, { flag: "wx" });
  }
}
