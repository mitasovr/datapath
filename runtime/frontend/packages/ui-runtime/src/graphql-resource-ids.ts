import { createContext } from "react";

/** Maps composed GraphQL field prefixes to the owning project resource IDs. */
export const GraphqlResourceIdsContext = createContext<Readonly<Record<string, { id: string; scope: string }>> | undefined>(undefined);
