package com.capstone.lagtest;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.security.MessageDigest;
import java.util.HexFormat;

@SpringBootApplication
@RestController
public class LagTestApplication {

    @Value("${work.iterations:20000}")
    private int workIterations;

    public static void main(String[] args) {
        SpringApplication.run(LagTestApplication.class, args);
    }

    @GetMapping("/")
    public String health() {
        return "OK";
    }

    @GetMapping("/work")
    public String work(@RequestParam(defaultValue = "0") int n) throws Exception {
        int iters = n > 0 ? n : workIterations;
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        byte[] buf = new byte[32];
        for (int i = 0; i < iters; i++) buf = md.digest(buf);
        return HexFormat.of().formatHex(buf, 0, 4);
    }
}
