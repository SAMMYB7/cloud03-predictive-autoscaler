package edu.klu.cloud03.scaler;

import java.time.LocalDateTime;
import java.time.temporal.ChronoUnit;
import java.util.Optional;
import java.util.TreeMap;

public class LoadHistory {
    private final TreeMap<LocalDateTime, Double> counts = new TreeMap<>();
    private final int keepMinutes;

    public LoadHistory(int keepMinutes) {
        this.keepMinutes = keepMinutes;
    }

    public synchronized void put(LocalDateTime minute, double requests) {
        if (minute == null || Double.isNaN(requests) || requests < 0) throw new IllegalArgumentException("minute and a non-negative request count are required");
        counts.put(minute.truncatedTo(ChronoUnit.MINUTES), requests);
        LocalDateTime cutoff = counts.lastKey().minusMinutes(keepMinutes);
        counts.headMap(cutoff).clear();
    }

    public synchronized Optional<LocalDateTime> latest() {
        return counts.isEmpty() ? Optional.empty() : Optional.of(counts.lastKey());
    }

    public synchronized double value(LocalDateTime minute) {
        return counts.getOrDefault(minute, 0.0);
    }

    public synchronized double[] window(LocalDateTime end, int n) {
        double[] w = new double[n];
        for (int k = 0; k < n; k++) {
            Double v = counts.get(end.minusMinutes(n - 1 - k));
            if (v == null) return null;
            w[k] = v;
        }
        return w;
    }

    public synchronized int size() {
        return counts.size();
    }

    public synchronized void clear() {
        counts.clear();
    }
}
