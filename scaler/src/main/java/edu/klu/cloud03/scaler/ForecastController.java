package edu.klu.cloud03.scaler;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api")
public class ForecastController {
    private final Forecaster forecaster;

    public ForecastController(Forecaster forecaster) {
        this.forecaster = forecaster;
    }

    public record ForecastRequest(LocalDateTime windowEnd, double[] requestsPerMin) {}

    public record ForecastResponse(List<Integer> horizonsMin, double[] forecastReqPerMin, double latencyMs) {}

    @PostMapping("/forecast")
    public ForecastResponse forecast(@RequestBody ForecastRequest req) throws Exception {
        long t = System.nanoTime();
        double[] f = forecaster.forecast(req.requestsPerMin(), req.windowEnd());
        return new ForecastResponse(forecaster.meta().horizonsMin(), f, (System.nanoTime() - t) / 1e6);
    }

    @GetMapping("/model")
    public ModelMeta model() {
        return forecaster.meta();
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String, String>> badRequest(IllegalArgumentException e) {
        return ResponseEntity.badRequest().body(Map.of("error", e.getMessage()));
    }
}
