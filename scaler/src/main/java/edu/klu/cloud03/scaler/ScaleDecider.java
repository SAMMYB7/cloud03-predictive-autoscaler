package edu.klu.cloud03.scaler;

import java.time.LocalDateTime;
import java.util.List;
import java.util.OptionalDouble;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

public class ScaleDecider {

    public interface ForecastFn {
        double[] forecast(double[] window, LocalDateTime end) throws Exception;
    }

    public record Settings(double capacityPerPod, int minReplicas, int maxReplicas, int maxStep,
                           boolean g1Enabled, boolean predictive, long forecastTimeoutMs, double maxRecentSmape) {}

    public record Inputs(double[] window, LocalDateTime windowEnd, double loadNow, OptionalDouble horizonSec,
                         boolean horizonReady, OptionalDouble recentSmape, int currentReplicas) {}

    public record Decision(int desiredReplicas, String mode, String reason, double loadNow, Double forecastAtH,
                           Double horizonSec, double plannedLoad, int unclampedReplicas, double[] rawForecast) {}

    private final ForecastFn fn;
    private final List<Integer> horizonsMin;
    private final Settings s;
    private final ExecutorService pool = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "forecast");
        t.setDaemon(true);
        return t;
    });

    public ScaleDecider(ForecastFn fn, List<Integer> horizonsMin, Settings s) {
        this.fn = fn;
        this.horizonsMin = horizonsMin;
        this.s = s;
    }

    public Settings settings() {
        return s;
    }

    public Decision decide(Inputs in) {
        String reason = null;
        double[] raw = null;
        Double atH = null;
        if (!s.predictive()) reason = "reactive mode";
        else if (!in.horizonReady() || in.horizonSec().isEmpty()) reason = "G2: not enough start-up samples yet";
        else if (in.window() == null || in.windowEnd() == null) reason = "G2: load history incomplete";
        else if (in.recentSmape().isPresent() && in.recentSmape().getAsDouble() > s.maxRecentSmape())
            reason = String.format("G2: recent forecast error %.1f%% above %.1f%%", in.recentSmape().getAsDouble(), s.maxRecentSmape());
        else {
            Future<double[]> f = pool.submit(() -> fn.forecast(in.window(), in.windowEnd()));
            try {
                raw = f.get(s.forecastTimeoutMs(), TimeUnit.MILLISECONDS);
                atH = atHorizon(raw, in.horizonSec().getAsDouble());
            } catch (TimeoutException e) {
                f.cancel(true);
                reason = "G2: forecaster timed out";
            } catch (Exception e) {
                Throwable c = e.getCause() != null ? e.getCause() : e;
                reason = "G2: forecaster failed: " + c.getMessage();
                raw = null;
            }
        }

        double planned;
        String mode;
        if (atH != null) {
            mode = "predictive";
            if (s.g1Enabled() && in.loadNow() > atH) {
                planned = in.loadNow();
                reason = "G1: load now above forecast";
            } else {
                planned = atH;
                reason = "forecast";
            }
        } else {
            mode = "reactive";
            planned = in.loadNow();
        }

        int unclamped = (int) Math.ceil(planned / s.capacityPerPod());
        int r = clamp(unclamped);
        int cur = in.currentReplicas();
        if (cur > 0) r = clamp(Math.max(cur - s.maxStep(), Math.min(cur + s.maxStep(), r)));
        if (r != unclamped) reason += "; G3: " + unclamped + " -> " + r;

        Double h = in.horizonSec().isPresent() ? in.horizonSec().getAsDouble() : null;
        return new Decision(r, mode, reason, in.loadNow(), atH, h, planned, unclamped, raw);
    }

    private int clamp(int r) {
        return Math.max(s.minReplicas(), Math.min(s.maxReplicas(), r));
    }

    double atHorizon(double[] f, double horizonSec) {
        double m = horizonSec / 60.0;
        if (m <= horizonsMin.get(0)) return f[0];
        int last = horizonsMin.size() - 1;
        if (m >= horizonsMin.get(last)) return f[last];
        for (int i = 0; i < last; i++) {
            double a = horizonsMin.get(i), b = horizonsMin.get(i + 1);
            if (m <= b) return f[i] + (m - a) / (b - a) * (f[i + 1] - f[i]);
        }
        return f[last];
    }

    public void close() {
        pool.shutdownNow();
    }
}
