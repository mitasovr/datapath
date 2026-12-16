import type {Provider} from "./browser";

function typeName(part: string) {
  return part.split("_").map(word => word.charAt(0).toUpperCase()+word.slice(1)).join("");
}

// Use the composed GraphQL naming convention. The project grants individual
// query roots, never introspection or access to a provider's other fields.
export function providersFor(fields: readonly string[]): Provider[] {
  return fields.flatMap(field => {
    const match = /^([A-Za-z]\w*?)__([A-Za-z]\w*?)__browse_table$/.exec(field);
    if (!match) return [];
    const id = match[1]!;
    const type = typeName(id)+"__"+typeName(match[2]!)+"__BrowseTable";
    const query = (selection:string) => `query Browse(
      $where: ${type}BoolExp, $limit: Int = 1000, $offset: Int = 0,
      $order_by: [${type}OrderBy!] = [{kind:asc},{table_name:asc},{row_ordinal:asc},{column_ordinal:asc}]
    ) {
      records: ${field}(where:$where,limit:$limit,offset:$offset,order_by:$order_by) { ${selection} }
    }`;
    const cells = "column_name column_ordinal row_key row_ordinal cell_type cell_value";
    return [{
      id, catalogHasParent: true,
      catalogDocument: query("table_name relation_type"),
      document: query("kind table_name relation_type relation_sql row_count declared_type "+cells),
      // Only this provider publishes the optional same-row relationship.
      rowCellsDocument: field === "personal_budget__budget__browse_table"
        ? query(`row_key row_ordinal row_cells { ${cells} }`) : undefined,
    }];
  });
}
