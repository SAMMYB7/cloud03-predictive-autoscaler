package edu.klu.cloud03.scaler;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtException;
import ai.onnxruntime.OrtSession;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.io.InputStream;
import java.time.LocalDateTime;
import java.util.Map;

@Component
public class Forecaster {
    private final OrtEnvironment env = OrtEnvironment.getEnvironment();
    private final OrtSession session;
    private final ModelMeta meta;

    public Forecaster() throws IOException, OrtException {
        try (InputStream m = resource("model/lstm_meta.json"); InputStream o = resource("model/lstm_final.onnx")) {
            meta = new ObjectMapper().readValue(m, ModelMeta.class);
            session = env.createSession(o.readAllBytes(), new OrtSession.SessionOptions());
        }
    }

    private static InputStream resource(String path) throws IOException {
        InputStream in = Forecaster.class.getClassLoader().getResourceAsStream(path);
        if (in == null) throw new IOException("missing resource " + path);
        return in;
    }

    public ModelMeta meta() {
        return meta;
    }

    public double[] forecast(double[] reqPerMin, LocalDateTime windowEnd) throws OrtException {
        int look = meta.lookBackMin();
        if (reqPerMin == null || windowEnd == null) throw new IllegalArgumentException("windowEnd and requestsPerMin are required");
        if (reqPerMin.length != look) throw new IllegalArgumentException("need exactly " + look + " values, got " + reqPerMin.length);
        float[][][] x = new float[1][look][3];
        for (int k = 0; k < look; k++) {
            double v = reqPerMin[k];
            if (Double.isNaN(v) || v < 0) throw new IllegalArgumentException("value " + k + " is missing or negative");
            LocalDateTime t = windowEnd.minusMinutes(look - 1 - k);
            double tod = 2 * Math.PI * (t.getHour() * 60 + t.getMinute()) / 1440.0;
            x[0][k][0] = (float) ((Math.log1p(v) - meta.log1pMean()) / meta.log1pStd());
            x[0][k][1] = (float) Math.sin(tod);
            x[0][k][2] = (float) Math.cos(tod);
        }
        try (OnnxTensor in = OnnxTensor.createTensor(env, x);
             OrtSession.Result r = session.run(Map.of("window", in))) {
            float[] p = ((float[][]) r.get(0).getValue())[0];
            double[] out = new double[p.length];
            for (int j = 0; j < p.length; j++) out[j] = Math.max(0, Math.expm1(p[j] * meta.log1pStd() + meta.log1pMean()));
            return out;
        }
    }

    @PreDestroy
    public void close() throws OrtException {
        session.close();
    }
}
