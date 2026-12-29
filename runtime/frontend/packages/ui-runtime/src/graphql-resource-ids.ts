import { createContext } from "react";
import type { CompiledResource } from "@datapath/contracts";
import type { SlotRegistry } from "./resource-session";
import type { ApplicationRoutes } from "./resource-location";

export const ResourceScopeContext = createContext<{
  id: string;
  prefix: string;
  routes?: ApplicationRoutes;
  slotRegistry?: SlotRegistry;
  resources?: Record<string, CompiledResource>;
} | undefined>(undefined);

/** Maps composed GraphQL field prefixes to the owning project resource IDs. */
export const GraphqlResourceIdsContext = createContext<Readonly<Record<string, { id: string; scope: string }>> | undefined>(undefined);
