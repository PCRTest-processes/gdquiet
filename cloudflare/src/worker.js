// What Cloudflare runs (wrangler.toml's main): the Worker itself, and the Durable Object of each player's open
// line. A file of its own: everything a Worker's main file exports has to be one of those two, and index.js
// exports a few numbers for its tests.
export { default } from "./index.js";
export { InboxLine } from "./line.js";
