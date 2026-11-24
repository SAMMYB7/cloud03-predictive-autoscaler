package edu.klu.cloud03.scaler;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class HorizonWindowTest {

    @Test
    void emptyHasNoMedian() {
        assertTrue(new HorizonWindow(20).median().isEmpty());
    }

    @Test
    void medianOddAndEven() {
        HorizonWindow w = new HorizonWindow(20);
        for (double v : new double[]{90, 20, 104}) w.add(v);
        assertEquals(90, w.median().getAsDouble());
        w.add(100);
        assertEquals(95, w.median().getAsDouble());
    }

    @Test
    void keepsOnlyLastN() {
        HorizonWindow w = new HorizonWindow(3);
        for (double v : new double[]{1000, 90, 91, 92}) w.add(v);
        assertEquals(3, w.size());
        assertTrue(w.full());
        assertEquals(91, w.median().getAsDouble());
    }
}
