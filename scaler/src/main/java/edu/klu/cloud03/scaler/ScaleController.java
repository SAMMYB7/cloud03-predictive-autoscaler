package edu.klu.cloud03.scaler;

import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.util.Map;

@RestController
@RequestMapping("/api")
public class ScaleController {
    private final ScaleService svc;

    public ScaleController(ScaleService svc) {
        this.svc = svc;
    }

    public record LoadPoint(LocalDateTime minute, Double requests) {}

    public record LoadBulk(LocalDateTime start, double[] requestsPerMin) {}

    @GetMapping("/scale")
    public ScaleDecider.Decision scale() {
        return svc.decide();
    }

    @PostMapping("/load")
    public Map<String, Object> load(@RequestBody LoadPoint p) {
        if (p.requests() == null) throw new IllegalArgumentException("requests is required");
        svc.recordLoad(p.minute(), p.requests());
        return svc.status();
    }

    @PostMapping("/load/bulk")
    public Map<String, Object> bulk(@RequestBody LoadBulk b) {
        if (b.start() == null || b.requestsPerMin() == null) throw new IllegalArgumentException("start and requestsPerMin are required");
        for (int i = 0; i < b.requestsPerMin().length; i++) svc.recordLoad(b.start().plusMinutes(i), b.requestsPerMin()[i]);
        return svc.status();
    }

    @GetMapping("/status")
    public Map<String, Object> status() {
        return svc.status();
    }
}
