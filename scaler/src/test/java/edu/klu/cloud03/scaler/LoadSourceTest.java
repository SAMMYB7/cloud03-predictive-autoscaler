package edu.klu.cloud03.scaler;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.*;

class LoadSourceTest {

    @Test
    void clockMapsRealMinuteToTraceMinute() {
        LoadClock c = new LoadClock();
        assertTrue(c.toTrace(LocalDateTime.of(2026, 11, 26, 10, 5)).isEmpty());
        c.set(LocalDateTime.of(1995, 8, 31, 6, 0), LocalDateTime.of(2026, 11, 26, 10, 0));
        assertEquals(LocalDateTime.of(1995, 8, 31, 6, 5), c.toTrace(LocalDateTime.of(2026, 11, 26, 10, 5)).get());
        assertTrue(c.toTrace(LocalDateTime.of(2026, 11, 26, 9, 59)).isEmpty());
    }

    @Test
    void parsesPrometheusVector() throws Exception {
        ObjectMapper om = new ObjectMapper();
        assertEquals(30.6, PrometheusLoadSource.parse(om.readTree(
                "{\"status\":\"success\",\"data\":{\"resultType\":\"vector\",\"result\":[{\"metric\":{},\"value\":[1764096000,\"30.6\"]}]}}")), 1e-9);
        assertEquals(0, PrometheusLoadSource.parse(om.readTree("{\"status\":\"success\",\"data\":{\"resultType\":\"vector\",\"result\":[]}}")));
    }
}
