package edu.klu.cloud03.scaler;

import com.fasterxml.jackson.databind.JsonNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

@Component
public class PrometheusLoadSource {
    private static final Logger log = LoggerFactory.getLogger(PrometheusLoadSource.class);

    private final ScaleService svc;
    private final LoadClock clock;
    private final RestClient http = RestClient.create();
    private final boolean enabled;
    private final String baseUrl;
    private final String query;
    private volatile String lastStatus = "idle";
    private volatile Double lastValue;

    public PrometheusLoadSource(ScaleService svc, LoadClock clock,
                                @Value("${scaler.load.source}") String source,
                                @Value("${scaler.load.prometheus-url}") String baseUrl,
                                @Value("${scaler.load.query}") String query) {
        this.svc = svc;
        this.clock = clock;
        this.enabled = "prometheus".equalsIgnoreCase(source);
        this.baseUrl = baseUrl;
        this.query = query;
        if (!enabled) lastStatus = "disabled (scaler.load.source=" + source + ")";
    }

    @Scheduled(cron = "10 * * * * *", zone = "UTC")
    public void poll() {
        if (!enabled) return;
        LocalDateTime minuteEnd = LocalDateTime.now(ZoneOffset.UTC).truncatedTo(ChronoUnit.MINUTES);
        LocalDateTime minute = minuteEnd.minusMinutes(1);
        Optional<LocalDateTime> trace = clock.toTrace(minute);
        if (trace.isEmpty()) {
            lastStatus = "waiting for POST /api/clock";
            return;
        }
        try {
            URI uri = URI.create(baseUrl + "/api/v1/query?query=" + URLEncoder.encode(query, StandardCharsets.UTF_8)
                    + "&time=" + minuteEnd.toEpochSecond(ZoneOffset.UTC));
            double v = parse(http.get().uri(uri).retrieve().body(JsonNode.class));
            svc.recordLoad(trace.get(), v);
            lastValue = v;
            lastStatus = "ok: real " + minute + " -> trace " + trace.get();
            log.info("load {} req/min for real minute {} (trace {})", String.format("%.1f", v), minute, trace.get());
        } catch (Exception e) {
            lastStatus = "prometheus error: " + e.getMessage();
            log.warn("Prometheus query failed: {}", e.getMessage());
        }
    }

    static double parse(JsonNode body) {
        JsonNode result = body == null ? null : body.path("data").path("result");
        if (result == null || !result.isArray() || result.isEmpty()) return 0;
        return result.get(0).path("value").get(1).asDouble();
    }

    public Map<String, Object> status() {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("enabled", enabled);
        m.put("lastStatus", lastStatus);
        m.put("lastValue", lastValue);
        return m;
    }
}
