package com.dynamicmart.api_gateway.controller;

import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

@RestController
@RequestMapping("/api/v1/assistant")
public class AssistantController {
    private static final String CHAT = "/api/v1/assistant/chat";
    private static final String NDJSON = "application/x-ndjson";
    private static final int MAX_BODY_BYTES = 64 * 1024;

    private final RestClient assistant;

    public AssistantController(@Value("${app.routes.ai-assistant-service-url}") String assistantUrl,
                               @Value("${app.routes.ai-assistant-timeout:100s}") Duration timeout) {
        var client = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(3))
                .build();
        var factory = new JdkClientHttpRequestFactory(client);
        factory.setReadTimeout(timeout);
        this.assistant = RestClient.builder().baseUrl(assistantUrl).requestFactory(factory).build();
    }

    @PostMapping(value = "/chat", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<byte[]> chat(HttpServletRequest request) throws IOException {
        return forward(request, CHAT, MediaType.APPLICATION_JSON);
    }

    @PostMapping(value = "/chat/stream", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<byte[]> chatStream(HttpServletRequest request) throws IOException {
        return forward(request, CHAT + "/stream", MediaType.parseMediaType(NDJSON));
    }

    private ResponseEntity<byte[]> forward(HttpServletRequest request, String path, MediaType accept) throws IOException {
        byte[] body = request.getInputStream().readNBytes(MAX_BODY_BYTES + 1);
        if (body.length > MAX_BODY_BYTES) {
            return error(HttpStatus.PAYLOAD_TOO_LARGE, "ASSISTANT_REQUEST_TOO_LARGE");
        }
        try {
            return assistant.post()
                    .uri(path)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(accept)
                    .body(body)
                    .exchange((outbound, upstream) -> {
                        byte[] result = upstream.getBody().readNBytes(MAX_BODY_BYTES + 1);
                        if (result.length > MAX_BODY_BYTES) {
                            return error(HttpStatus.BAD_GATEWAY, "ASSISTANT_RESPONSE_TOO_LARGE");
                        }
                        var response = ResponseEntity.status(upstream.getStatusCode()).header(HttpHeaders.CACHE_CONTROL, "no-store");
                        MediaType type = upstream.getHeaders().getContentType();
                        response.contentType(type != null ? type : accept);
                        String retryAfter = upstream.getHeaders().getFirst(HttpHeaders.RETRY_AFTER);
                        if (retryAfter != null) {
                            response.header(HttpHeaders.RETRY_AFTER, retryAfter);
                        }
                        return response.body(result);
                    });
        } catch (RestClientException exception) {
            return error(HttpStatus.SERVICE_UNAVAILABLE, "ASSISTANT_UNAVAILABLE");
        }
    }

    private ResponseEntity<byte[]> error(HttpStatus status, String code) {
        return ResponseEntity.status(status)
                .contentType(MediaType.APPLICATION_JSON)
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .body(("{\"code\":\"" + code + "\"}").getBytes(StandardCharsets.UTF_8));
    }
}
