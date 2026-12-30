/**
 * Medical Deep Research — Cloudflare Pages Edge Worker + D1 SaaS Backend ($0/mo free tier).
 *
 * Serves:
 *  - Edge-cached static terminal & 91 programmatic SEO pages from GitHub main/docs
 *  - POST /api/watchlist                -> Saves leads/watchlists in Cloudflare D1 (DB binding)
 *  - GET  /api/watchlist/cancel?token=  -> Instant 1-click self-serve cancellation
 *  - POST /api/webhooks/stripe          -> Stripe-Signature (t,v1) verified Pro upgrade/downgrade webhook
 *  - POST /api/webhooks/lemonsqueezy    -> HMAC-SHA256 verified Pro upgrade/downgrade webhook
 *  - GET  /api/internal/subscribers     -> Bearer-protected Pro subscriber list for GitHub Actions alerts
 */

const ORIGIN = "https://raw.githubusercontent.com/Tontan46/trialdiff/main/docs";

const MIME_MAP = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".ico": "image/x-icon",
};

function mimeFor(path) {
  const lower = path.toLowerCase();
  for (const [ext, mime] of Object.entries(MIME_MAP)) {
    if (lower.endsWith(ext)) return mime;
  }
  return "application/octet-stream";
}

function jsonResp(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}

function escHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function verifyHmacHex(secret, rawBody, signatureHex) {
  if (!secret || !signatureHex) return false;
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sigBuf = await crypto.subtle.sign("HMAC", key, enc.encode(rawBody));
  const computed = Array.from(new Uint8Array(sigBuf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  if (computed.length !== signatureHex.length) return false;
  let diff = 0;
  for (let i = 0; i < computed.length; i++) {
    diff |= computed.charCodeAt(i) ^ signatureHex.charCodeAt(i);
  }
  return diff === 0;
}

async function handleWatchlistPost(request, env) {
  if (!env.DB) return jsonResp({ error: "Database binding unavailable" }, 503);
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResp({ error: "Invalid JSON body" }, 400);
  }

  const email = String(body.email || "").trim().toLowerCase();
  if (!email || !email.includes("@") || !email.includes(".") || email.length > 200) {
    return jsonResp({ error: "Please enter a valid email address." }, 400);
  }
  const rawTickers = Array.isArray(body.tickers) ? body.tickers : [];
  const cleanTickers = Array.from(
    new Set(
      rawTickers
        .map((t) => String(t || "").trim().toUpperCase())
        .filter((t) => t === "*" || /^[A-Z0-9.-]{1,10}$/.test(t))
    )
  ).slice(0, 100);
  if (!cleanTickers.length) {
    return jsonResp({ error: "Select at least one ticker to watch." }, 400);
  }

  const tgRaw = String(body.telegram_chat_id || "").trim();
  const tgChatId = tgRaw && /^-?[0-9A-Za-z_@]{3,64}$/.test(tgRaw) ? tgRaw : null;
  const now = new Date().toISOString();

  const existing = await env.DB.prepare(
    "SELECT id, plan, cancel_token FROM watchlists WHERE email = ?"
  ).bind(email).first();

  let cancelToken;
  let effectivePlan = "free";
  if (existing) {
    cancelToken = existing.cancel_token;
    effectivePlan = existing.plan || "free";
    await env.DB.prepare(
      `UPDATE watchlists
       SET tickers_json = ?, telegram_chat_id = COALESCE(?, telegram_chat_id),
           active = 1, updated_at = ?
       WHERE id = ?`
    )
      .bind(JSON.stringify(cleanTickers), tgChatId, now, existing.id)
      .run();
  } else {
    cancelToken = crypto.randomUUID().replace(/-/g, "");
    await env.DB.prepare(
      `INSERT INTO watchlists (
         email, telegram_chat_id, tickers_json, plan,
         cancel_token, active, created_at, updated_at
       ) VALUES (?, ?, ?, 'free', ?, 1, ?, ?)`
    )
      .bind(email, tgChatId, JSON.stringify(cleanTickers), cancelToken, now, now)
      .run();
  }

  return jsonResp(
    {
      email,
      tickers: cleanTickers,
      plan: effectivePlan,
      active: true,
      cancel_url: `/api/watchlist/cancel?token=${cancelToken}`,
    },
    201
  );
}

async function handleWatchlistCancel(url, env) {
  if (!env.DB) return new Response("Database unavailable", { status: 503 });
  const token = (url.searchParams.get("token") || "").trim();
  let ok = false;
  if (token && /^[A-Za-z0-9_-]{12,64}$/.test(token)) {
    const res = await env.DB.prepare(
      "UPDATE watchlists SET active = 0, plan = 'free', updated_at = ? WHERE cancel_token = ? AND active = 1"
    )
      .bind(new Date().toISOString(), token)
      .run();
    ok = (res.meta?.changes || 0) > 0;
  }

  const msg = ok
    ? "Your Medical Deep Research watchlist subscription has been cancelled immediately (zero hassle, no further alerts or charges)."
    : "Cancellation token was invalid or already cancelled.";

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <title>1-Click Cancellation | Medical Deep Research</title>
  <link rel="stylesheet" href="/static/styles.css">
</head>
<body>
  <main class="container" style="padding:64px 20px;max-width:560px">
    <div class="panel">
      <h2>1-Click Self-Serve Cancellation</h2>
      <p>${escHtml(msg)}</p>
      <p style="margin-top:18px"><a class="btn btn-primary" href="/">Return to Medical Deep Research</a></p>
    </div>
  </main>
</body>
</html>`;
  return new Response(html, {
    status: 200,
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  });
}

async function verifyStripeSignature(secret, rawBody, header) {
  if (!secret || !header) return false;
  const parts = header.split(",").map((s) => s.trim());
  let timestamp = "";
  const v1Sigs = [];
  for (const part of parts) {
    const [k, v] = part.split("=", 2);
    if (k === "t") timestamp = v;
    else if (k === "v1" && v) v1Sigs.push(v.toLowerCase());
  }
  if (!timestamp || !v1Sigs.length) return false;
  const tsNum = Number(timestamp);
  if (!Number.isFinite(tsNum) || Math.abs(Math.floor(Date.now() / 1000) - tsNum) > 300) {
    return false;
  }
  const signedPayload = `${timestamp}.${rawBody}`;
  for (const candidate of v1Sigs) {
    if (await verifyHmacHex(secret, signedPayload, candidate)) return true;
  }
  return false;
}

async function handleStripeWebhook(request, env) {
  if (!env.DB) return jsonResp({ error: "Database unavailable" }, 503);
  if (!env.STRIPE_WEBHOOK_SECRET) {
    return jsonResp({ error: "STRIPE_WEBHOOK_SECRET not configured yet in Cloudflare Pages settings." }, 503);
  }
  const rawBody = await request.text();
  const sigHeader = request.headers.get("Stripe-Signature") || "";
  const valid = await verifyStripeSignature(env.STRIPE_WEBHOOK_SECRET, rawBody, sigHeader);
  if (!valid) return jsonResp({ error: "Invalid Stripe signature" }, 401);

  const event = JSON.parse(rawBody || "{}");
  const eventType = String(event?.type || "");
  const obj = event?.data?.object || {};
  const email = String(
    obj?.customer_details?.email || obj?.customer_email || obj?.metadata?.email || ""
  )
    .trim()
    .toLowerCase();
  const customerId = String(obj?.customer || (eventType.startsWith("customer.") ? obj?.id : "") || "");
  const subId = String(obj?.subscription || (eventType.startsWith("customer.subscription.") ? obj?.id : "") || "");
  const now = new Date().toISOString();

  await env.DB.prepare(
    "INSERT INTO webhook_events (provider, event_name, email, payload_json, received_at) VALUES ('stripe', ?, ?, ?, ?)"
  )
    .bind(eventType, email || null, rawBody.slice(0, 12000), now)
    .run();

  if (eventType === "checkout.session.completed" && email) {
    const existing = await env.DB.prepare("SELECT id FROM watchlists WHERE email = ?").bind(email).first();
    if (existing) {
      await env.DB.prepare(
        "UPDATE watchlists SET plan = 'pro', active = 1, provider_customer_id = COALESCE(NULLIF(?, ''), provider_customer_id), provider_subscription_id = COALESCE(NULLIF(?, ''), provider_subscription_id), updated_at = ? WHERE id = ?"
      )
        .bind(customerId, subId, now, existing.id)
        .run();
    } else {
      const token = crypto.randomUUID().replace(/-/g, "");
      await env.DB.prepare(
        "INSERT INTO watchlists (email, tickers_json, plan, provider_customer_id, provider_subscription_id, cancel_token, active, created_at, updated_at) VALUES (?, '[\"*\"]', 'pro', ?, ?, ?, 1, ?, ?)"
      )
        .bind(email, customerId, subId, token, now, now)
        .run();
    }
  } else if (eventType === "customer.subscription.created" || eventType === "customer.subscription.updated") {
    const status = String(obj?.status || "");
    const targetPlan = status === "active" || status === "trialing" ? "pro" : "free";
    if (customerId) {
      await env.DB.prepare(
        "UPDATE watchlists SET plan = ?, provider_subscription_id = COALESCE(NULLIF(?, ''), provider_subscription_id), updated_at = ? WHERE provider_customer_id = ?"
      )
        .bind(targetPlan, subId, now, customerId)
        .run();
    } else if (email) {
      await env.DB.prepare("UPDATE watchlists SET plan = ?, updated_at = ? WHERE email = ?")
        .bind(targetPlan, now, email)
        .run();
    }
  } else if (eventType === "customer.subscription.deleted" || eventType === "invoice.payment_failed") {
    if (customerId) {
      await env.DB.prepare("UPDATE watchlists SET plan = 'free', updated_at = ? WHERE provider_customer_id = ?")
        .bind(now, customerId)
        .run();
    } else if (email) {
      await env.DB.prepare("UPDATE watchlists SET plan = 'free', updated_at = ? WHERE email = ?")
        .bind(now, email)
        .run();
    }
  }

  return jsonResp({ received: true, type: eventType });
}

async function handleLemonSqueezyWebhook(request, env) {
  if (!env.DB) return jsonResp({ error: "Database unavailable" }, 503);
  if (!env.LEMONSQUEEZY_WEBHOOK_SECRET) {
    return jsonResp({ error: "Webhook secret not configured yet in Cloudflare Pages settings." }, 503);
  }
  const rawBody = await request.text();
  const sig = (request.headers.get("X-Signature") || "").trim().toLowerCase();
  const valid = await verifyHmacHex(env.LEMONSQUEEZY_WEBHOOK_SECRET, rawBody, sig);
  if (!valid) return jsonResp({ error: "Invalid webhook signature" }, 401);

  const payload = JSON.parse(rawBody || "{}");
  const eventName = String(payload?.meta?.event_name || "");
  const attrs = payload?.data?.attributes || {};
  const email = String(attrs.user_email || "").trim().toLowerCase();
  const customerId = String(attrs.customer_id || "");
  const subId = String(payload?.data?.id || "");
  const now = new Date().toISOString();

  await env.DB.prepare(
    "INSERT INTO webhook_events (provider, event_name, email, payload_json, received_at) VALUES ('lemonsqueezy', ?, ?, ?, ?)"
  )
    .bind(eventName, email || null, rawBody.slice(0, 12000), now)
    .run();

  if (email) {
    const upgradeEvents = new Set(["subscription_created", "subscription_resumed", "subscription_payment_success", "order_created"]);
    const downgradeEvents = new Set(["subscription_cancelled", "subscription_expired", "subscription_payment_failed"]);

    if (upgradeEvents.has(eventName)) {
      const existing = await env.DB.prepare("SELECT id FROM watchlists WHERE email = ?").bind(email).first();
      if (existing) {
        await env.DB.prepare(
          "UPDATE watchlists SET plan = 'pro', active = 1, provider_customer_id = ?, provider_subscription_id = ?, updated_at = ? WHERE id = ?"
        )
          .bind(customerId, subId, now, existing.id)
          .run();
      } else {
        const token = crypto.randomUUID().replace(/-/g, "");
        await env.DB.prepare(
          `INSERT INTO watchlists (email, tickers_json, plan, provider_customer_id, provider_subscription_id, cancel_token, active, created_at, updated_at)
           VALUES (?, '["*"]', 'pro', ?, ?, ?, 1, ?, ?)`
        )
          .bind(email, customerId, subId, token, now, now)
          .run();
      }
    } else if (downgradeEvents.has(eventName)) {
      await env.DB.prepare("UPDATE watchlists SET plan = 'free', updated_at = ? WHERE email = ?")
        .bind(now, email)
        .run();
    }
  }

  return jsonResp({ received: true, event: eventName });
}

async function handleInternalSubscribers(request, env) {
  if (!env.DB) return jsonResp({ error: "Database unavailable" }, 503);
  if (!env.MDR_INTERNAL_API_SECRET) {
    return jsonResp({ error: "Internal bridge secret not configured" }, 503);
  }
  const auth = request.headers.get("Authorization") || "";
  if (auth !== `Bearer ${env.MDR_INTERNAL_API_SECRET}`) {
    return jsonResp({ error: "Unauthorized" }, 401);
  }
  const rows = await env.DB.prepare(
    "SELECT email, telegram_chat_id, tickers_json, plan FROM watchlists WHERE active = 1 AND plan = 'pro'"
  ).all();
  const subscribers = (rows.results || []).map((r) => ({
    email: r.email,
    telegram_chat_id: r.telegram_chat_id,
    tickers: JSON.parse(r.tickers_json || "[]"),
    plan: r.plan,
  }));
  return jsonResp({ subscribers });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const pathname = decodeURIComponent(url.pathname);

    if (pathname.includes("..") || pathname.includes("\\")) {
      return new Response("Bad Request", { status: 400 });
    }

    // Dynamic Cloudflare D1 SaaS API Routes
    if (pathname === "/api/watchlist" && request.method === "POST") {
      return handleWatchlistPost(request, env);
    }
    if (pathname === "/api/watchlist/cancel" && request.method === "GET") {
      return handleWatchlistCancel(url, env);
    }
    if (pathname === "/api/webhooks/stripe" && request.method === "POST") {
      return handleStripeWebhook(request, env);
    }
    if (pathname === "/api/webhooks/lemonsqueezy" && request.method === "POST") {
      return handleLemonSqueezyWebhook(request, env);
    }
    if (pathname === "/api/internal/subscribers" && request.method === "GET") {
      return handleInternalSubscribers(request, env);
    }
    if (pathname === "/api/health" && request.method === "GET") {
      const counts = env.DB
        ? await env.DB.prepare(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN plan='pro' THEN 1 ELSE 0 END) AS pro FROM watchlists WHERE active = 1"
          ).first()
        : null;
      return jsonResp({
        ok: true,
        service: "Medical Deep Research Edge + D1",
        d1_connected: Boolean(env.DB),
        active_watchlists: Number(counts?.total || 0),
        pro_subscribers: Number(counts?.pro || 0),
      });
    }

    if (request.method !== "GET" && request.method !== "HEAD") {
      return jsonResp({ error: "Method not allowed" }, 405);
    }

    if (/^\/ticker\/[A-Za-z0-9.-]+$/.test(pathname)) {
      return Response.redirect(url.origin + pathname + "/", 301);
    }

    let assetPath = pathname;
    if (assetPath === "/" || assetPath === "") {
      assetPath = "/index.html";
    } else if (assetPath.endsWith("/")) {
      assetPath = assetPath + "index.html";
    }

    const upstreamUrl = ORIGIN + assetPath;
    try {
      const upstream = await fetch(upstreamUrl, {
        headers: { "User-Agent": "MedicalDeepResearch-Edge/1.1" },
        cf: { cacheTtl: 180, cacheEverything: true },
      });

      if (!upstream.ok) {
        return new Response("Not Found", {
          status: upstream.status === 404 ? 404 : 502,
          headers: { "Content-Type": "text/plain; charset=utf-8" },
        });
      }

      const headers = new Headers();
      headers.set("Content-Type", mimeFor(assetPath));
      headers.set("Cache-Control", assetPath.endsWith(".json") ? "public, max-age=120" : "public, max-age=300");
      headers.set("X-Content-Type-Options", "nosniff");
      headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
      headers.set("X-Powered-By", "Medical Deep Research");

      return new Response(request.method === "HEAD" ? null : upstream.body, {
        status: 200,
        headers,
      });
    } catch (err) {
      console.error(JSON.stringify({ event: "edge_fetch_error", assetPath, error: String(err) }));
      return new Response("Upstream temporarily unavailable", { status: 502 });
    }
  },
};
