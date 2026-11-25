package edu.klu.cloud03.scaler;

import io.fabric8.kubernetes.api.model.Pod;
import io.fabric8.kubernetes.api.model.discovery.v1.Endpoint;
import io.fabric8.kubernetes.api.model.discovery.v1.EndpointSlice;
import io.fabric8.kubernetes.client.KubernetesClient;
import io.fabric8.kubernetes.client.KubernetesClientBuilder;
import io.fabric8.kubernetes.client.informers.ResourceEventHandler;
import io.fabric8.kubernetes.client.informers.SharedIndexInformer;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

@Component
public class HorizonTracker {
    private static final Logger log = LoggerFactory.getLogger(HorizonTracker.class);

    public record Sample(String pod, String created, Double createdToReadySec, double createdToRoutedSec) {}

    private final String namespace;
    private final String service;
    private final HorizonWindow window;
    private final Instant startedAt = Instant.now();
    private final Set<String> seen = Collections.synchronizedSet(new HashSet<>());
    private final Deque<Sample> recent = new ArrayDeque<>();
    private final ScheduledExecutorService retry = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "horizon-connect");
        t.setDaemon(true);
        return t;
    });
    private volatile KubernetesClient client;
    private SharedIndexInformer<EndpointSlice> informer;
    private volatile String status = "not started";

    public HorizonTracker(@Value("${scaler.target.namespace}") String namespace,
                          @Value("${scaler.target.service}") String service,
                          @Value("${scaler.horizon.samples}") int samples) {
        this.namespace = namespace;
        this.service = service;
        this.window = new HorizonWindow(samples);
    }

    @PostConstruct
    void start() {
        retry.execute(this::connect);
    }

    private void connect() {
        try {
            client = new KubernetesClientBuilder().build();
            informer = client.discovery().v1().endpointSlices().inNamespace(namespace)
                    .withLabel("kubernetes.io/service-name", service)
                    .inform(new ResourceEventHandler<>() {
                        @Override
                        public void onAdd(EndpointSlice s) {
                            check(s);
                        }

                        @Override
                        public void onUpdate(EndpointSlice oldSlice, EndpointSlice newSlice) {
                            check(newSlice);
                        }

                        @Override
                        public void onDelete(EndpointSlice s, boolean finalStateUnknown) {
                        }
                    }, 0);
            status = "watching " + namespace + "/" + service;
            log.info("Horizon tracker {}", status);
        } catch (Exception e) {
            if (client != null) client.close();
            client = null;
            status = "kubernetes unavailable, retrying every 30 s: " + e.getMessage();
            log.warn("Horizon tracker: {}", status);
            retry.schedule(this::connect, 30, TimeUnit.SECONDS);
        }
    }

    private void check(EndpointSlice slice) {
        Instant routedAt = Instant.now();
        if (slice.getEndpoints() == null) return;
        for (Endpoint ep : slice.getEndpoints()) {
            if (ep.getTargetRef() == null || !"Pod".equals(ep.getTargetRef().getKind())) continue;
            if (ep.getConditions() == null || !Boolean.TRUE.equals(ep.getConditions().getReady())) continue;
            if (!seen.add(ep.getTargetRef().getUid())) continue;
            String name = ep.getTargetRef().getName();
            Pod pod = client.pods().inNamespace(namespace).withName(name).get();
            if (pod == null) continue;
            Instant created = Instant.parse(pod.getMetadata().getCreationTimestamp());
            if (created.isBefore(startedAt)) continue;
            Double ready = readyTime(pod).map(t -> Duration.between(created, t).toMillis() / 1000.0).orElse(null);
            double routed = Duration.between(created, routedAt).toMillis() / 1000.0;
            window.add(routed);
            synchronized (recent) {
                recent.addFirst(new Sample(name, created.toString(), ready, routed));
                while (recent.size() > window.capacity()) recent.removeLast();
            }
            log.info("pod {} routed after {} s (Ready after {} s), samples {}/{}", name, routed, ready, window.size(), window.capacity());
        }
    }

    private static Optional<Instant> readyTime(Pod pod) {
        if (pod.getStatus() == null || pod.getStatus().getConditions() == null) return Optional.empty();
        return pod.getStatus().getConditions().stream()
                .filter(c -> "Ready".equals(c.getType()) && "True".equals(c.getStatus()) && c.getLastTransitionTime() != null)
                .map(c -> Instant.parse(c.getLastTransitionTime()))
                .findFirst();
    }

    public OptionalDouble medianSeconds() {
        return window.median();
    }

    public boolean enoughSamples() {
        return window.full();
    }

    public Map<String, Object> summary() {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("samples", window.size());
        m.put("required", window.capacity());
        OptionalDouble med = window.median();
        m.put("medianSeconds", med.isPresent() ? med.getAsDouble() : null);
        m.put("enoughSamples", window.full());
        m.put("status", status);
        m.put("trackingSince", startedAt.toString());
        synchronized (recent) {
            m.put("recent", new ArrayList<>(recent));
        }
        return m;
    }

    @PreDestroy
    void stop() {
        retry.shutdownNow();
        if (informer != null) informer.close();
        if (client != null) client.close();
    }
}
