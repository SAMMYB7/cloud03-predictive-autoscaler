package edu.klu.cloud03.scaler;

import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.*;

class TrackersTest {
    static final LocalDateTime T0 = LocalDateTime.of(1995, 8, 31, 9, 0);

    @Test
    void historyWindowNeedsEveryMinute() {
        LoadHistory h = new LoadHistory(1440);
        for (int i = 0; i < 5; i++) h.put(T0.plusMinutes(i), i);
        assertArrayEquals(new double[]{2, 3, 4}, h.window(T0.plusMinutes(4), 3));
        h.put(T0.plusMinutes(7), 9);
        assertNull(h.window(T0.plusMinutes(7), 3));
    }

    @Test
    void errorTrackerNeedsMinimumAndAverages() {
        ForecastErrorTracker e = new ForecastErrorTracker(10, 2);
        e.predicted(T0, 100);
        e.observed(T0, 100);
        assertTrue(e.recentSmape().isEmpty());
        e.predicted(T0.plusMinutes(1), 100);
        e.observed(T0.plusMinutes(1), 300);
        assertEquals(50, e.recentSmape().getAsDouble(), 1e-9);
    }
}
