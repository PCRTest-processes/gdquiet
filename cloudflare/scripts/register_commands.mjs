// Registers the Discord bot's slash commands (commands_schema.json), like the school
// status bot's script. Run by .github/workflows/register_commands.yml, or by hand:
//   node cloudflare/scripts/register_commands.mjs
// With DISCORD_BOT_TOKEN it uses the bot; without it, the app's OAuth2 client
// (DISCORD_CLIENT_ID + DISCORD_CLIENT_SECRET, its "applications.commands.update" grant).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const commands = JSON.parse(fs.readFileSync(path.join(here, "commands_schema.json"), "utf8"));
const toml = fs.readFileSync(path.join(here, "..", "wrangler.toml"), "utf8");
const appId = process.env.DISCORD_APPLICATION_ID || process.env.DISCORD_CLIENT_ID
  || (toml.match(/DISCORD_APPLICATION_ID\s*=\s*"(\d+)"/) || [])[1];
if (!appId) {
  console.error("No application id (DISCORD_APPLICATION_ID, or in wrangler.toml).");
  process.exit(1);
}

async function authorization() {
  if (process.env.DISCORD_BOT_TOKEN) return `Bot ${process.env.DISCORD_BOT_TOKEN}`;
  const id = process.env.DISCORD_CLIENT_ID || appId;
  const secret = process.env.DISCORD_CLIENT_SECRET;
  if (!secret) {
    console.error("Needs DISCORD_BOT_TOKEN, or DISCORD_CLIENT_SECRET (with DISCORD_CLIENT_ID).");
    process.exit(1);
  }
  const resp = await fetch("https://discord.com/api/v10/oauth2/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded",
               "Authorization": "Basic " + Buffer.from(`${id}:${secret}`).toString("base64") },
    body: "grant_type=client_credentials&scope=applications.commands.update",
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || !data.access_token) {
    console.error(`Discord didn't give a token (${resp.status}): ${data.error || ""}`);
    process.exit(1);
  }
  return `Bearer ${data.access_token}`;
}

const auth = await authorization();
console.log(`Registering ${commands.length} commands for application ${appId}...`);
for (let attempt = 1; attempt <= 3; attempt++) {
  const resp = await fetch(`https://discord.com/api/v10/applications/${appId}/commands`, {
    method: "PUT",
    headers: { "Authorization": auth, "Content-Type": "application/json" },
    body: JSON.stringify(commands),
  });
  if (resp.ok) {
    const done = await resp.json();
    console.log(`Registered: ${done.map((c) => "/" + c.name).join(", ")}`);
    process.exit(0);
  }
  if (resp.status === 429) {
    const wait = Math.ceil(((await resp.json().catch(() => ({}))).retry_after) || 5);
    console.warn(`Rate limited: trying again in ${wait} s (${attempt}/3)`);
    await new Promise((r) => setTimeout(r, (wait + 1) * 1000));
    continue;
  }
  console.error(`Discord said ${resp.status}: ${(await resp.text()).slice(0, 500)}`);
  process.exit(1);
}
process.exit(1);
