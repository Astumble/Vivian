// Generated from contracts/api/v1/openapi.json
const prefix = "/api/v1";
const rules = [
  "GET /api/workspace",
  "GET /api/notes",
  "POST /api/notes",
  "GET /api/notes/{id}",
  "PATCH /api/notes/{id}",
  "DELETE /api/notes/{id}",
  "POST /api/notes/{id}/duplicate",
  "POST /api/notes/{id}/assign",
  "GET /api/notes/{id}/outgoing",
  "POST /api/notes/{id}/model",
  "POST /api/notes/{id}/run",
  "GET /api/edges",
  "POST /api/edges",
  "PATCH /api/edges/{id}",
  "DELETE /api/edges/{id}",
  "GET /api/zones",
  "POST /api/zones",
  "PATCH /api/zones/{id}",
  "POST /api/zones/{id}/members",
  "POST /api/zones/{id}/workspace",
  "POST /api/capability/check",
  "POST /api/capability/approve",
  "GET /api/files",
  "GET /api/files/content",
  "POST /api/files/folders",
  "POST /api/files/rename",
  "POST /api/areas/preview",
  "POST /api/areas/apply",
  "GET /api/graph",
  "POST /api/graph/rebuild",
  "GET /api/flows",
  "GET /api/flows/deliveries",
  "GET /api/flows/{id}",
  "POST /api/flows/plan",
  "POST /api/flows/run",
  "POST /api/flows/stop",
  "GET /api/activity",
  "GET /api/ui/edge-visibility",
  "POST /api/ui/edge-visibility",
  "GET /api/ui/flow-layout",
  "POST /api/ui/flow-layout",
  "GET /api/ui/sidebars",
  "POST /api/ui/sidebars",
  "GET /api/providers",
  "GET /api/usage"
].map(rule => rule.split("/"));

export function resourceURL(method, path) {
  if (!path.startsWith("/api/") || path.startsWith(prefix + "/")) return null;
  const parts = (method.toUpperCase() + " " + path.split("?", 1)[0]).split("/");
  const matched = rules.some(rule => rule.length === parts.length &&
    rule.every((part, i) => part === "{id}" ? parts[i].length > 0 : part === parts[i]));
  return matched ? prefix + path.slice(4) : null;
}
