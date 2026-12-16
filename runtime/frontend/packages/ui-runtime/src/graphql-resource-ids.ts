import { createContext } from "react";

export const ResourceScopeContext = createContext<{id: string; prefix: string; linkPrefixes: readonly string[]} | undefined>(undefined);

/** Maps composed GraphQL field prefixes to the owning project resource IDs. */
export const GraphqlResourceIdsContext = createContext<Readonly<Record<string, { id: string; scope: string }>> | undefined>(undefined);
