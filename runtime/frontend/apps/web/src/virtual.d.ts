declare module "virtual:datapath-resource" {
  import type { CompiledResource } from "@datapath/contracts";
  const resource: CompiledResource;
  export default resource;
}
