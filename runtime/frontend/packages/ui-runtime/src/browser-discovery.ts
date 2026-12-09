interface BrowserOwner {
  id: string;
  scope: string;
}

export interface BrowserProvider extends BrowserOwner {
  field: string;
  document: string;
  rowCellsDocument?: string;
  catalogDocument: string;
  catalogHasParent: boolean;
}

interface TypeRef {
  kind: string;
  name?: string | null;
  ofType?: TypeRef | null;
}

interface NamedType {
  name: string;
  type: TypeRef;
  defaultValue?: string | null;
}

interface Field extends NamedType {
  args?: NamedType[];
}

interface SchemaType {
  name: string;
  fields?: Field[] | null;
  inputFields?: NamedType[] | null;
  enumValues?: { name: string }[] | null;
}

const outputFields = {
  kind: "String",
  table_name: "String",
  relation_type: "String",
  relation_sql: "String",
  row_count: "Int",
  column_name: "String",
  column_ordinal: "Int",
  declared_type: "String",
  row_key: "String",
  row_ordinal: "Int",
  cell_type: "String",
  cell_value: "String",
};
const orderFields = ["kind", "table_name", "row_ordinal", "column_ordinal"];
const filterFields = ["kind", "table_name", "row_key", "column_name", "cell_value"];
const browserField = /^([_A-Za-z][_0-9A-Za-z]*?)__([_A-Za-z][_0-9A-Za-z]*)__browse_table$/;
const gqlName = /^[_A-Za-z][_0-9A-Za-z]*$/;

const introspection = `
  query DiscoverTableBrowserProviders {
    __schema {
      queryType { fields { name args { ...Input } type { ...Type } } }
      types {
        name
        fields { name args { ...Input } type { ...Type } }
        inputFields { ...Input }
        enumValues { name }
      }
    }
  }
  fragment Input on __InputValue { name defaultValue type { ...Type } }
  fragment Type on __Type {
    kind name ofType { kind name ofType { kind name ofType { kind name } } }
  }
`;

function unwrap(type?: TypeRef | null) {
  return type?.kind === "NON_NULL" ? type.ofType : type;
}

function isScalar(type: TypeRef | null | undefined, name: string) {
  return type?.kind === "SCALAR" && type.name === name;
}

function requiredWithoutDefault(field: NamedType) {
  return field.type?.kind === "NON_NULL" && field.defaultValue == null;
}

function typeDocument(type?: TypeRef | null): string | undefined {
  if (type?.kind === "NON_NULL" || type?.kind === "LIST") {
    const inner = typeDocument(type.ofType);
    if (!inner) return undefined;
    return type.kind === "NON_NULL" ? `${inner}!` : `[${inner}]`;
  }
  if (type?.name && gqlName.test(type.name)) return type.name;
  return undefined;
}

function inputFields(types: Map<string, SchemaType>, ref?: TypeRef | null) {
  const type = unwrap(ref);
  return type?.kind === "INPUT_OBJECT" && type.name ? types.get(type.name)?.inputFields : undefined;
}

function acceptsInputs(fields: NamedType[], names: string[]) {
  return fields.every(field => names.includes(field.name) || !requiredWithoutDefault(field));
}

function browserDocument(field: Field, types: Map<string, SchemaType>) {
  const result = unwrap(field.type);
  const record = result?.kind === "LIST" ? unwrap(result.ofType) : undefined;
  const fields = record?.kind === "OBJECT" && record.name ? types.get(record.name)?.fields : undefined;
  if (!fields || !Object.entries(outputFields).every(([name, scalar]) => {
    const item = fields.find(entry => entry.name === name);
    return isScalar(unwrap(item?.type), scalar) && !item?.args?.some(requiredWithoutDefault);
  })) return undefined;

  const args = field.args ?? [];
  if (!acceptsInputs(args, ["where", "order_by", "limit", "offset"])) return undefined;
  const readArg = (name: string) => args.find(arg => arg.name === name)?.type;
  const where = readArg("where");
  const order = readArg("order_by");
  const limit = readArg("limit");
  const offset = readArg("offset");
  if (!isScalar(unwrap(limit), "Int") || !isScalar(unwrap(offset), "Int")) return undefined;

  const filters = inputFields(types, where);
  if (!filters || !filterFields.every(name => {
    const compare = inputFields(types, filters.find(entry => entry.name === name)?.type);
    return compare && isScalar(unwrap(compare.find(entry => entry.name === "_eq")?.type), "String")
      && acceptsInputs(compare, ["_eq"]);
  }) || !acceptsInputs(filters, [])) return undefined;

  const orderList = unwrap(order);
  const orderInputs = orderList?.kind === "LIST" ? inputFields(types, orderList.ofType) : undefined;
  if (!orderInputs || !orderFields.every(name => {
    const direction = unwrap(orderInputs.find(entry => entry.name === name)?.type);
    return direction?.kind === "ENUM" && direction.name
      && types.get(direction.name)?.enumValues?.some(value => value.name === "asc")
      && acceptsInputs(orderInputs, [name]);
  })) return undefined;

  const whereType = typeDocument(where);
  const orderType = typeDocument(order);
  if (!whereType || !orderType) return undefined;
  const query = (selection: string) => `query BrowsePhysicalTable(
  $where: ${whereType},
  $order_by: ${orderType} = [${orderFields.map(name => `{${name}: asc}`).join(", ")}],
  $limit: ${typeDocument(limit)} = 1000,
  $offset: ${typeDocument(offset)} = 0
) {
  records: ${field.name}(where: $where, order_by: $order_by, limit: $limit, offset: $offset) {
    ${selection}
  }
}`;
  const relation = fields.find(item => item.name === "row_cells");
  const listType = unwrap(relation?.type);
  const target = listType?.kind === "LIST" ? unwrap(listType.ofType) : undefined;
  const rowCellsDocument = target?.kind === "OBJECT" && target.name === record?.name
    && !relation?.args?.some(requiredWithoutDefault)
    ? query("row_key row_ordinal row_cells { column_name column_ordinal row_key row_ordinal cell_type cell_value }")
    : undefined;
  const parent = inputFields(types, filters.find(entry => entry.name === "parent_table")?.type);
  const catalogHasParent = Boolean(parent
    && isScalar(unwrap(parent.find(entry => entry.name === "_eq")?.type), "String")
    && acceptsInputs(parent, ["_eq"]));
  return {
    document: query(Object.keys(outputFields).join("\n    ")),
    catalogDocument: query("table_name relation_type"),
    catalogHasParent,
    rowCellsDocument,
  };
}

export async function discoverBrowserProviders(
  signal: AbortSignal,
  endpoint = "/graphql",
  graphqlResources?: Readonly<Record<string, BrowserOwner>>,
): Promise<BrowserProvider[]> {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query: introspection }),
    signal,
  });
  if (!response.ok) throw new Error(`GraphQL introspection failed with status ${response.status}`);
  const result = await response.json() as {
    errors?: { message?: string }[];
    data?: { __schema?: { queryType?: { fields?: Field[] }; types?: SchemaType[] } };
  };
  if (result.errors?.length) throw new Error(result.errors[0]?.message ?? "GraphQL introspection failed");
  const schema = result.data?.__schema;
  const fields = schema?.queryType?.fields;
  if (!Array.isArray(fields) || !Array.isArray(schema?.types)) {
    throw new Error("GraphQL introspection did not return a query schema");
  }

  const types = new Map(schema.types.map(type => [type.name, type]));
  const owners = new Map(Object.entries(graphqlResources ?? {})
    .map(([prefix, owner]) => [`${prefix}browse_table`, owner]));
  return fields.flatMap(field => {
    const [, id, scope] = browserField.exec(field.name) ?? [];
    if (!id || !scope) return [];
    const owner = owners.size ? owners.get(field.name) : { id, scope };
    if (!owner) return [];
    const documents = browserDocument(field, types);
    return documents ? [{ ...owner, field: field.name, ...documents }] : [];
  });
}

export function selectBrowserProvider(providers: BrowserProvider[], id?: string): BrowserProvider | undefined {
  if (id === undefined) return providers.length === 1 ? providers[0] : undefined;
  const matches = providers.filter(provider => provider.id === id);
  if (matches.length) return matches.length === 1 ? matches[0] : undefined;
  const aliases = providers.filter(provider => provider.scope === id);
  return aliases.length === 1 ? aliases[0] : undefined;
}
