package edu.klu.cloud03.scaler;

import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

@Component
public class LoadClock {
    private volatile Duration offset;

    public void set(LocalDateTime traceStart, LocalDateTime realStart) {
        offset = Duration.between(realStart, traceStart);
    }

    public void clear() {
        offset = null;
    }

    public Optional<LocalDateTime> toTrace(LocalDateTime realMinute) {
        Duration o = offset;
        return o == null ? Optional.empty() : Optional.of(realMinute.plus(o));
    }

    public Map<String, Object> status() {
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC).truncatedTo(ChronoUnit.MINUTES);
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("realNowUtc", now.toString());
        m.put("traceNow", toTrace(now).map(LocalDateTime::toString).orElse(null));
        m.put("offsetMinutes", offset == null ? null : offset.toMinutes());
        return m;
    }
}
