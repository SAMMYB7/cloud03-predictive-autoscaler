package edu.klu.cloud03.scaler;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

@JsonIgnoreProperties(ignoreUnknown = true)
public record ModelMeta(
        @JsonProperty("look_back_min") int lookBackMin,
        @JsonProperty("hidden") int hidden,
        @JsonProperty("horizons_min") List<Integer> horizonsMin,
        @JsonProperty("log1p_mean") double log1pMean,
        @JsonProperty("log1p_std") double log1pStd,
        @JsonProperty("seed") int seed) {}
