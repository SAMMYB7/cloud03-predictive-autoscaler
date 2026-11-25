package edu.klu.cloud03.scaler;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableScheduling;

@SpringBootApplication
@EnableScheduling
public class ScalerApplication {
    public static void main(String[] args) {
        SpringApplication.run(ScalerApplication.class, args);
    }
}
