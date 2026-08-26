const TELEGRAM_API = "https://api.telegram.org";

function unauthorized() {
    return new Response(
        JSON.stringify({
            ok: false,
            error_code: 401,
            description: "Unauthorized relay request."
        }),
        {
            status: 401,
            headers: {
                "content-type": "application/json; charset=utf-8"
            }
        }
    );
}

export default {
    async fetch(request, env) {
        if (request.method === "OPTIONS") {
            return new Response(null, {
                status: 204,
                headers: {
                    "access-control-allow-origin": "*",
                    "access-control-allow-methods": "GET,POST,OPTIONS",
                    "access-control-allow-headers": "content-type,x-relay-key"
                }
            });
        }

        const relayKey = request.headers.get("x-relay-key");

        if (!env.RELAY_KEY || relayKey !== env.RELAY_KEY) {
            return unauthorized();
        }

        const incomingUrl = new URL(request.url);

        if (!incomingUrl.pathname.startsWith("/bot")) {
            return new Response("Not Found", { status: 404 });
        }

        const targetUrl =
            TELEGRAM_API +
            incomingUrl.pathname +
            incomingUrl.search;

        const headers = new Headers(request.headers);

        headers.delete("host");
        headers.delete("x-relay-key");

        const upstream = await fetch(
            new Request(targetUrl, {
                method: request.method,
                headers,
                body:
                    request.method === "GET" ||
                    request.method === "HEAD"
                        ? undefined
                        : request.body
            })
        );

        return new Response(upstream.body, {
            status: upstream.status,
            statusText: upstream.statusText,
            headers: upstream.headers
        });
    }
};
