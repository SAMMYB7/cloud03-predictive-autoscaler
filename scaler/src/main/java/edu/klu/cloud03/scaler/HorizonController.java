package edu.klu.cloud03.scaler;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@RequestMapping("/api")
public class HorizonController {
    private final HorizonTracker tracker;

    public HorizonController(HorizonTracker tracker) {
        this.tracker = tracker;
    }

    @GetMapping("/horizon")
    public Map<String, Object> horizon() {
        return tracker.summary();
    }
}
