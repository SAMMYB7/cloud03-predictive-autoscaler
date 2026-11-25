package com.capstone.lagtest;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public class Warmup {
    private static final Logger log = LoggerFactory.getLogger(Warmup.class);

    public Warmup(@Value("${warmup.seconds:0}") int seconds) throws InterruptedException {
        if (seconds > 0) {
            log.info("Simulated warm-up: {} s before the web server starts", seconds);
            Thread.sleep(seconds * 1000L);
        }
    }
}
