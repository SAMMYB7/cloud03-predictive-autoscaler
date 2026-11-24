package edu.klu.cloud03.scaler;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class GoldenExampleTest {

    @Test
    void javaMatchesPython() throws Exception {
        JsonNode g = new ObjectMapper().readTree(getClass().getClassLoader().getResourceAsStream("golden_example.json"));
        JsonNode w = g.get("requests_per_min");
        double[] window = new double[w.size()];
        for (int i = 0; i < window.length; i++) window[i] = w.get(i).asDouble();
        LocalDateTime end = LocalDateTime.parse(g.get("window_end").asText(), DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"));
        Forecaster f = new Forecaster();
        double[] got = f.forecast(window, end);
        List<Integer> horizons = f.meta().horizonsMin();
        for (int j = 0; j < got.length; j++) {
            double want = g.get("expected_forecast_req_per_min").get(String.valueOf(horizons.get(j))).asDouble();
            System.out.printf("GOLDEN h=%2d min  python %.4f  java %.4f  diff %.2e%n", horizons.get(j), want, got[j], Math.abs(want - got[j]));
            assertEquals(want, got[j], 0.01);
        }
        f.close();
    }

    @Test
    void rejectsWrongLength() throws Exception {
        Forecaster f = new Forecaster();
        assertThrows(IllegalArgumentException.class, () -> f.forecast(new double[5], LocalDateTime.now()));
        f.close();
    }
}
