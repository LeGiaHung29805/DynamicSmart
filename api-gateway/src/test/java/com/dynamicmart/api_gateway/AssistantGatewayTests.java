package com.dynamicmart.api_gateway;

import static org.assertj.core.api.Assertions.assertThat;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "app.security.internal-api-key=assistant-test-only",
        "app.security.jwt.hmac-secret-base64=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        "app.cors.frontend-origins=http://127.0.0.1:3000"
})
class AssistantGatewayTests {
    private static final String CHAT = "/api/v1/assistant/chat";
    private static final String STOREFRONT = "http://127.0.0.1:3000";
    private static final HttpServer UPSTREAM = startUpstream();
    private final HttpClient client = HttpClient.newHttpClient();

    @LocalServerPort
    private int port;

    @DynamicPropertySource
    static void assistantUrl(DynamicPropertyRegistry registry) {
        registry.add("app.routes.ai-assistant-service-url", () -> "http://127.0.0.1:" + UPSTREAM.getAddress().getPort());
    }

    @AfterAll
    static void stopUpstream() {
        UPSTREAM.stop(0);
    }

    @Test
    void guestCanUseBothRoutesAndReadCheckedNdjson() throws Exception {
        var json = post(CHAT, "{\"message\":\"Guest FAQ\"}", STOREFRONT);
        assertThat(json.statusCode()).isEqualTo(200);
        assertThat(json.body()).contains("\"reply\":\"verified\"");

        var stream = post(CHAT + "/stream", "{\"message\":\"Guest FAQ\"}", STOREFRONT);
        assertThat(stream.statusCode()).isEqualTo(200);
        assertThat(stream.headers().firstValue("Content-Type")).contains("application/x-ndjson");
        assertThat(stream.headers().firstValue("Access-Control-Allow-Origin")).contains(STOREFRONT);
        assertThat(stream.body()).isEqualTo("{\"type\":\"result\",\"data\":{\"reply\":\"verified\"}}\n");
    }

    @Test
    void keepsCorsRestrictionsAndPropagatesUpstreamOverload() throws Exception {
        assertThat(post(CHAT + "/stream", "{}", "https://unexpected.invalid").statusCode()).isEqualTo(403);
        var overload = post(CHAT + "/stream", "{\"message\":\"overload\"}", STOREFRONT);
        assertThat(overload.statusCode()).isEqualTo(429);
        assertThat(overload.headers().firstValue("Retry-After")).contains("2");

        var privateRoute = client.send(
                HttpRequest.newBuilder(uri("/api/v1/profile/me")).GET().build(),
                HttpResponse.BodyHandlers.discarding()
        );
        assertThat(privateRoute.statusCode()).isIn(401, 403);
    }

    @Test
    void doesNotForwardAnOversizedBody() throws Exception {
        assertThat(post(CHAT, "x".repeat(65_537), STOREFRONT).statusCode()).isEqualTo(413);
    }

    private HttpResponse<String> post(String path, String body, String origin) throws Exception {
        return client.send(HttpRequest.newBuilder(uri(path))
                .header("Content-Type", "application/json")
                .header("Origin", origin)
                .POST(HttpRequest.BodyPublishers.ofString(body))
                .build(), HttpResponse.BodyHandlers.ofString());
    }

    private URI uri(String path) {
        return URI.create("http://127.0.0.1:" + port + path);
    }

    private static HttpServer startUpstream() {
        try {
            var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext(CHAT, exchange -> {
                try (exchange) {
                    String request = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
                    boolean overload = request.contains("overload");
                    boolean stream = exchange.getRequestURI().getPath().endsWith("/stream");
                    String json = "{\"reply\":\"verified\"}";
                    String content = stream ? "{\"type\":\"result\",\"data\":" + json + "}\n" : json;
                    byte[] body = content.getBytes(StandardCharsets.UTF_8);
                    exchange.getResponseHeaders().set("Content-Type", stream ? "application/x-ndjson" : "application/json");
                    if (overload) exchange.getResponseHeaders().set("Retry-After", "2");
                    exchange.sendResponseHeaders(overload ? 429 : 200, body.length);
                    exchange.getResponseBody().write(body);
                }
            });
            server.start();
            return server;
        } catch (IOException error) {
            throw new IllegalStateException("Cannot start assistant test server", error);
        }
    }
}
