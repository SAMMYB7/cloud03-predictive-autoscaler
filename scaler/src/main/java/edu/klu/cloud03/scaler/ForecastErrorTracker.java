package edu.klu.cloud03.scaler;

import java.time.LocalDateTime;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.HashMap;
import java.util.Map;
import java.util.OptionalDouble;

public class ForecastErrorTracker {
    private final int window;
    private final int minCount;
    private final Map<LocalDateTime, Double> pending = new HashMap<>();
    private final Deque<Double> errors = new ArrayDeque<>();

    public ForecastErrorTracker(int window, int minCount) {
        this.window = window;
        this.minCount = minCount;
    }

    public synchronized void predicted(LocalDateTime target, double value) {
        pending.put(target, value);
    }

    public synchronized void observed(LocalDateTime minute, double actual) {
        Double p = pending.remove(minute);
        pending.keySet().removeIf(t -> t.isBefore(minute.minusHours(1)));
        if (p == null) return;
        double d = Math.abs(p) + Math.abs(actual);
        errors.addLast(d == 0 ? 0 : 200 * Math.abs(p - actual) / d);
        if (errors.size() > window) errors.removeFirst();
    }

    public synchronized OptionalDouble recentSmape() {
        if (errors.size() < minCount) return OptionalDouble.empty();
        return errors.stream().mapToDouble(Double::doubleValue).average();
    }

    public synchronized int count() {
        return errors.size();
    }

    public synchronized void clear() {
        pending.clear();
        errors.clear();
    }
}
