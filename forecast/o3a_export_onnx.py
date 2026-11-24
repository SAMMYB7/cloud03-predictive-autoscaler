import json, sys
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn, onnxruntime as ort

SRC = sys.argv[1] if len(sys.argv) > 1 else 'data/processed/nasa_per_minute.csv'
M = json.loads(Path('models/lstm_meta.json').read_text())
LOOK, HID, H = M['look_back_min'], M['hidden'], M['horizons_min']

class Net(nn.Module):
    def __init__(s):
        super().__init__(); s.lstm = nn.LSTM(3, HID, batch_first=True); s.out = nn.Linear(HID, len(H))
    def forward(s, x):
        return s.out(s.lstm(x)[0][:, -1])

net = Net(); net.load_state_dict(torch.load('models/lstm_final.pt')); net.eval()
torch.onnx.export(net, torch.zeros(1, LOOK, 3), 'models/lstm_final.onnx', input_names=['window'],
                  output_names=['pred'], opset_version=17, dynamo=False)

y = pd.read_csv(SRC, index_col='timestamp', parse_dates=True)['requests'].astype(float)
T = y.index
xn = (np.log1p(y.to_numpy()) - M['log1p_mean']) / M['log1p_std']
tod = 2 * np.pi * (T.hour * 60 + T.minute) / 1440
feat = np.stack([xn, np.sin(tod), np.cos(tod)], 1).astype(np.float32)
win = np.lib.stride_tricks.sliding_window_view(feat, LOOK, axis=0).transpose(0, 2, 1)
ok = np.where(~np.isnan(win[:, :, 0]).any(1))[0]
pick = np.random.default_rng(0).choice(ok, 500, replace=False)

sess = ort.InferenceSession('models/lstm_final.onnx')
diff = 0.0
with torch.no_grad():
    for i in pick:
        x = win[i:i + 1]
        diff = max(diff, float(np.abs(net(torch.tensor(x)).numpy() - sess.run(None, {'window': x})[0]).max()))
print(f'ONNX vs PyTorch, 500 random windows: max abs difference {diff:.2e} (normalised units)')

i = pick[0]
x = win[i:i + 1]
raw = y.iloc[i:i + LOOK]
golden = {'window_end': str(T[i + LOOK - 1]), 'requests_per_min': raw.tolist(),
          'expected_forecast_req_per_min': dict(zip(map(str, H), np.clip(np.expm1(sess.run(None, {'window': x})[0][0] * M['log1p_std'] + M['log1p_mean']), 0, None).round(4).tolist()))}
Path('models/golden_example.json').write_text(json.dumps(golden, indent=1))
print(f'saved models/lstm_final.onnx ({Path("models/lstm_final.onnx").stat().st_size/1024:.0f} KB) and models/golden_example.json')
print('golden forecast:', golden['expected_forecast_req_per_min'])
