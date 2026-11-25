package edu.klu.cloud03.scaler;

import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.util.List;
import java.util.OptionalDouble;

import static org.junit.jupiter.api.Assertions.*;

class ScaleDeciderTest {
    static final List<Integer> H = List.of(1, 2, 5, 10);

    static ScaleDecider.Settings settings(boolean g1, boolean predictive) {
        return new ScaleDecider.Settings(60, 1, 10, 4, g1, predictive, 200, 70);
    }

    static ScaleDecider decider(double[] f, boolean g1) {
        return new ScaleDecider((w, e) -> f, H, settings(g1, true));
    }

    static ScaleDecider.Inputs in(double load, double hSec, boolean ready, Double smape, int cur) {
        return new ScaleDecider.Inputs(new double[120], LocalDateTime.of(1995, 8, 31, 9, 0), load, OptionalDouble.of(hSec), ready,
                smape == null ? OptionalDouble.empty() : OptionalDouble.of(smape), cur);
    }

    @Test
    void g2WhenTooFewStartupSamples() {
        var d = decider(new double[]{600, 600, 600, 600}, true).decide(in(120, 90, false, null, 0));
        assertEquals("reactive", d.mode());
        assertEquals(2, d.desiredReplicas());
        assertTrue(d.reason().startsWith("G2"));
    }

    @Test
    void usesForecastWhenAboveLoad() {
        var d = decider(new double[]{300, 300, 300, 300}, true).decide(in(120, 90, true, null, 0));
        assertEquals("predictive", d.mode());
        assertEquals(5, d.desiredReplicas());
    }

    @Test
    void g1KeepsLoadWhenForecastIsLower() {
        var d = decider(new double[]{60, 60, 60, 60}, true).decide(in(240, 90, true, null, 0));
        assertEquals(4, d.desiredReplicas());
        assertTrue(d.reason().startsWith("G1"));
    }

    @Test
    void g1OffFollowsForecast() {
        var d = decider(new double[]{60, 60, 60, 60}, false).decide(in(240, 90, true, null, 0));
        assertEquals(1, d.desiredReplicas());
    }

    @Test
    void interpolatesBetweenHorizons() {
        var dec = decider(new double[]{60, 120, 300, 600}, true);
        assertEquals(90, dec.decide(in(0, 90, true, null, 0)).forecastAtH(), 1e-9);
        assertEquals(210, dec.decide(in(0, 210, true, null, 0)).forecastAtH(), 1e-9);
        assertEquals(60, dec.decide(in(0, 17, true, null, 0)).forecastAtH(), 1e-9);
    }

    @Test
    void g3ClampsAndLimitsStep() {
        var dec = decider(new double[]{6000, 6000, 6000, 6000}, true);
        assertEquals(10, dec.decide(in(0, 90, true, null, 0)).desiredReplicas());
        var d = dec.decide(in(0, 90, true, null, 2));
        assertEquals(6, d.desiredReplicas());
        assertTrue(d.reason().contains("G3"));
    }

    @Test
    void g2WhenForecasterFails() {
        var dec = new ScaleDecider((w, e) -> { throw new RuntimeException("boom"); }, H, settings(true, true));
        var d = dec.decide(in(120, 90, true, null, 0));
        assertEquals("reactive", d.mode());
        assertTrue(d.reason().contains("failed"));
    }

    @Test
    void g2WhenForecasterTimesOut() {
        var dec = new ScaleDecider((w, e) -> { Thread.sleep(1000); return new double[]{600, 600, 600, 600}; }, H, settings(true, true));
        var d = dec.decide(in(120, 90, true, null, 0));
        assertEquals("reactive", d.mode());
        assertTrue(d.reason().contains("timed out"));
    }

    @Test
    void g2WhenRecentErrorTooHigh() {
        var d = decider(new double[]{600, 600, 600, 600}, true).decide(in(120, 90, true, 90.0, 0));
        assertEquals("reactive", d.mode());
    }

    @Test
    void g2WhenHistoryIncomplete() {
        var dec = decider(new double[]{600, 600, 600, 600}, true);
        var d = dec.decide(new ScaleDecider.Inputs(null, null, 120, OptionalDouble.of(90), true, OptionalDouble.empty(), 0));
        assertEquals("reactive", d.mode());
        assertTrue(d.reason().contains("history"));
    }

    @Test
    void reactiveModeIgnoresForecast() {
        var dec = new ScaleDecider((w, e) -> new double[]{600, 600, 600, 600}, H, settings(true, false));
        assertEquals(2, dec.decide(in(120, 90, true, null, 0)).desiredReplicas());
    }
}
