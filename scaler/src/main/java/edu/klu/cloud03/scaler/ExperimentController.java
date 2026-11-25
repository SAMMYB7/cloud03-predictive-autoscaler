package edu.klu.cloud03.scaler;

import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;

@RestController
@RequestMapping("/api")
public class ExperimentController {
    private final LoadClock clock;
    private final ScaleService svc;
    private final PrometheusLoadSource source;

    public ExperimentController(LoadClock clock, ScaleService svc, PrometheusLoadSource source) {
        this.clock = clock;
        this.svc = svc;
        this.source = source;
    }

    public record ClockRequest(LocalDateTime traceStart, LocalDateTime realStart) {}

    @PostMapping("/clock")
    public Map<String, Object> setClock(@RequestBody ClockRequest r) {
        if (r.traceStart() == null) throw new IllegalArgumentException("traceStart is required");
        LocalDateTime real = r.realStart() != null ? r.realStart() : LocalDateTime.now(ZoneOffset.UTC);
        clock.set(r.traceStart().truncatedTo(ChronoUnit.MINUTES), real.truncatedTo(ChronoUnit.MINUTES));
        return clock();
    }

    @GetMapping("/clock")
    public Map<String, Object> clock() {
        Map<String, Object> m = new LinkedHashMap<>(clock.status());
        m.put("loadSource", source.status());
        return m;
    }

    @PostMapping("/reset")
    public Map<String, Object> reset() {
        svc.reset();
        clock.clear();
        return clock();
    }

    public record SettingsRequest(String mode, Boolean g1) {}

    @PostMapping("/settings")
    public ScaleDecider.Settings setSettings(@RequestBody SettingsRequest r) {
        return svc.updateSettings(r.mode(), r.g1());
    }

    @GetMapping("/settings")
    public ScaleDecider.Settings settings() {
        return svc.settings();
    }
}
