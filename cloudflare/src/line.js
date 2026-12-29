// Each player's open line: while GD Quiet is open (or GD Quiet Watcher, with its messages on), it keeps
// one WebSocket to a Durable Object of the player's own, so what comes for them is there at once.
//
//   GET /v1/inbox/live   (a WebSocket; the same sign-in or Watcher's key as /v1/inbox)
//
// All that's ever sent down it is "new": GD Quiet then asks /v1/inbox like it always did, so what it may see
// is checked there every time, and nothing is lost when a line was gone for a moment (it also asks as a line
// opens, and now and then without one). GD Quiet sends "ping" and gets "pong".
//
// A line that waits costs nothing: the object sleeps (WebSocket Hibernation) and Cloudflare answers the
// pings by itself. It keeps nothing.

export const MAX_LINES = 12;   // a player: GD Quiet and the Watcher on a few PCs (the oldest is closed)

export class InboxLine {
  constructor(state) {
    this.state = state;
    if (typeof WebSocketRequestResponsePair !== "undefined") state.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  async fetch(request) {
    const open = this.state.getWebSockets();
    if (request.headers.get("Upgrade") !== "websocket") {
      let told = 0;
      for (const ws of open) {
        try { ws.send("new"); told++; } catch { /* (it's closing) */ }
      }
      return Response.json({ told });
    }
    const since = (ws) => Number(ws.deserializeAttachment()) || 0;
    for (const ws of [...open].sort((a, b) => since(a) - since(b)).slice(0, Math.max(0, open.length - MAX_LINES + 1))) {
      try { ws.close(1000, "too many"); } catch { /* (it's closing) */ }
    }
    const { 0: theirs, 1: mine } = new WebSocketPair();
    this.state.acceptWebSocket(mine);
    mine.serializeAttachment(Date.now());
    return new Response(null, { status: 101, webSocket: theirs });
  }

  webSocketMessage() {}   // (nothing is asked for this way)

  webSocketClose(ws, code) {
    try { ws.close(code === 1005 || code === 1006 ? 1000 : code); } catch { /* (closed already) */ }
  }

  webSocketError() {}
}

const lineOf = (env, id) => env.LINES.get(env.LINES.idFromName(String(id)));

/** Something is waiting for this player: their GD Quiet asks for it now. Never fails what it's called from:
 *  without the line GD Quiet still asks by itself, only later. */
export async function tellLine(env, id) {
  if (!env.LINES) return;
  try {
    await lineOf(env, id).fetch("https://line/new", { method: "POST" });
  } catch (err) {
    console.error("line:", String((err && err.message) || err));
  }
}

/** `me`: who asks, once that's checked. */
export function openLine(request, env, me) {
  if (request.headers.get("Upgrade") !== "websocket") return Response.json({ error: "a WebSocket" }, { status: 426 });
  if (!env.LINES) return Response.json({ error: "not now" }, { status: 503 });
  return lineOf(env, me.id).fetch(request);
}
