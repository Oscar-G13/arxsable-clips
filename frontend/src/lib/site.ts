export const SITE_NAME = "Arx Clips";
export const COMPANY_NAME = "Shiori LLC";
export const COMPANY_REGISTRATION_NUMBER = "10603065";
export const COMPANY_REGISTERED_ADDRESS = "8 The Green, Suite B, Dover, DE 19901, United States";
export const DEFAULT_SITE_URL = "https://clips.arxsable.ai";
export const HOSTED_APP_URL = DEFAULT_SITE_URL;
export const GITHUB_URL = "https://github.com/Oscar-G13/arxsable-clips";
// Kept as an internal billing/admin compatibility identifier. It is not linked
// from customer-facing Arx Clips surfaces while the legacy iOS listing remains.
export const DISCORD_COMMUNITY_URL = "https://discord.gg/Sz9ZD5REXg";
/** The hosted MCP server's Streamable HTTP endpoint (legacy SSE clients use `/sse`). */
export const HOSTED_MCP_URL = "https://clips-api.arxsable.ai/mcp";

/** MCP endpoint shown in setup snippets; self-hosters set NEXT_PUBLIC_MCP_URL. */
export function getMcpUrl() {
  const value = process.env.NEXT_PUBLIC_MCP_URL?.trim();
  if (!value) return HOSTED_MCP_URL;
  try {
    return new URL(value).toString().replace(/\/$/, "");
  } catch {
    return HOSTED_MCP_URL;
  }
}
export const APP_STORE_ID = "6784760040";

export function getSiteUrl() {
  try {
    return new URL(process.env.NEXT_PUBLIC_APP_URL || DEFAULT_SITE_URL).origin;
  } catch {
    return DEFAULT_SITE_URL;
  }
}
