package edu.klu.cloud03.scaler;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

@Service
public class ScaleService {
    private final Forecaster forecaster;
    private final HorizonTracker tracker;
    private volatile ScaleDecider decider;
    private final LoadHistory history = new LoadHistory(1440);
    private final ForecastErrorTracker errors = new ForecastErrorTracker(10, 5);
    private int lastReplicas = 0;
    private ScaleDecider.Decision last;

    public ScaleService(Forecaster forecaster, HorizonTracker tracker,
                        @Value("${scaler.mode}") String mode,
                        @Value("${scaler.capacity.per-pod-rpm}") double capacity,
                        @Value("${scaler.replicas.min}") int min,
                        @Value("${scaler.replicas.max}") int max,
                        @Value("${scaler.replicas.max-step}") int step,
                        @Value("${scaler.guard.g1}") boolean g1,
                        @Value("${scaler.guard.g2.max-recent-smape}") double maxSmape,
                        @Value("${scaler.forecast.timeout-ms}") long timeoutMs) {
        this.forecaster = forecaster;
        this.tracker = tracker;
        ScaleDecider.Settings s = new ScaleDecider.Settings(capacity, min, max, step, g1, "predictive".equalsIgnoreCase(mode), timeoutMs, maxSmape);
        this.decider = new ScaleDecider(forecaster::forecast, forecaster.meta().horizonsMin(), s);
    }

    public synchronized ScaleDecider.Decision decide() {
        Optional<LocalDateTime> end = history.latest();
        double loadNow = end.map(history::value).orElse(0.0);
        double[] w = end.map(e -> history.window(e, forecaster.meta().lookBackMin())).orElse(null);
        ScaleDecider.Inputs in = new ScaleDecider.Inputs(w, end.orElse(null), loadNow, tracker.medianSeconds(),
                tracker.enoughSamples(), errors.recentSmape(), lastReplicas);
        ScaleDecider.Decision d = decider.decide(in);
        if (d.rawForecast() != null) errors.predicted(end.get().plusMinutes(1), d.rawForecast()[0]);
        lastReplicas = d.desiredReplicas();
        last = d;
        return d;
    }

    public void recordLoad(LocalDateTime minute, double requests) {
        history.put(minute, requests);
        errors.observed(minute.truncatedTo(ChronoUnit.MINUTES), requests);
    }

    public Map<String, Object> status() {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("settings", decider.settings());
        m.put("historyMinutes", history.size());
        m.put("latestMinute", history.latest().map(LocalDateTime::toString).orElse(null));
        m.put("checkedForecasts", errors.count());
        m.put("recentSmape", errors.recentSmape().isPresent() ? errors.recentSmape().getAsDouble() : null);
        m.put("lastDecision", last);
        return m;
    }

    public synchronized void reset() {
        history.clear();
        errors.clear();
        last = null;
    }

    public synchronized ScaleDecider.Settings updateSettings(String mode, Boolean g1) {
        if (mode != null && !mode.equalsIgnoreCase("predictive") && !mode.equalsIgnoreCase("reactive"))
            throw new IllegalArgumentException("mode must be predictive or reactive");
        ScaleDecider.Settings o = decider.settings();
        ScaleDecider.Settings n = new ScaleDecider.Settings(o.capacityPerPod(), o.minReplicas(), o.maxReplicas(), o.maxStep(),
                g1 != null ? g1 : o.g1Enabled(), mode != null ? mode.equalsIgnoreCase("predictive") : o.predictive(),
                o.forecastTimeoutMs(), o.maxRecentSmape());
        ScaleDecider old = decider;
        decider = new ScaleDecider(forecaster::forecast, forecaster.meta().horizonsMin(), n);
        old.close();
        return n;
    }

    public ScaleDecider.Settings settings() {
        return decider.settings();
    }
}
