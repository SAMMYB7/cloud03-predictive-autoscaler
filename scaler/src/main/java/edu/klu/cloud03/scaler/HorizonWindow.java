package edu.klu.cloud03.scaler;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.List;
import java.util.OptionalDouble;

public class HorizonWindow {
    private final int capacity;
    private final Deque<Double> values = new ArrayDeque<>();

    public HorizonWindow(int capacity) {
        this.capacity = capacity;
    }

    public synchronized void add(double seconds) {
        if (values.size() == capacity) values.removeFirst();
        values.addLast(seconds);
    }

    public synchronized int size() {
        return values.size();
    }

    public synchronized boolean full() {
        return values.size() == capacity;
    }

    public int capacity() {
        return capacity;
    }

    public synchronized OptionalDouble median() {
        if (values.isEmpty()) return OptionalDouble.empty();
        List<Double> s = new ArrayList<>(values);
        Collections.sort(s);
        int n = s.size();
        return OptionalDouble.of(n % 2 == 1 ? s.get(n / 2) : (s.get(n / 2 - 1) + s.get(n / 2)) / 2);
    }
}
