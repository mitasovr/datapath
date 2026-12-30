import type {Provider} from "./browser";

export const cellFields = ["column_name", "column_ordinal", "row_key", "row_ordinal", "cell_type", "cell_value"];

function formatWords(part: string, separator = "") {
  return part.split("_").map(word => word.charAt(0).toUpperCase() + word.slice(1)).join(separator);
}

// Only project grants select providers. Introspection describes their models.
export function providersFor(fields: readonly string[]): Provider[] {
  return fields.flatMap(field => {
    const match = /^([A-Za-z]\w*?)__([A-Za-z]\w*?)__browse_table$/.exec(field);
    if (!match) return [];
    const id = match[1]!;
    const type = formatWords(id)+"__"+formatWords(match[2]!)+"__BrowseTable";
    const query = (selection:string) => `query Browse(
      $where: ${type}BoolExp, $limit: Int = 1000, $offset: Int = 0,
      $order_by: [${type}OrderBy!] = [{kind:asc},{table_name:asc},{row_ordinal:asc},{column_ordinal:asc}]
    ) {
      records: ${field}(where:$where,limit:$limit,offset:$offset,order_by:$order_by) { ${selection} }
    }`;
    const cells = cellFields.join(" ");
    return [{
      id, catalogHasParent: true,
      label: id.includes("_") ? formatWords(id, " ") : id,
      catalogDocument: query("table_name relation_type"),
      document: query("kind table_name relation_type relation_sql row_count declared_type "+cells),
      rowCells: {type, document: query(`row_key row_ordinal row_cells { ${cells} }`)},
    }];
  });
}
